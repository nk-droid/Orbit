@preconcurrency import AVFoundation
import Foundation

/// Audio resources are started/stopped on the main actor. The input tap only yields
/// immutable PCM data into a bounded stream; it never starts a task per audio frame.
final class LiveAudioIO: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private var tapInstalled = false
    private var continuation: AsyncStream<Data>.Continuation?
    private var started = false
    private let playbackLock = NSLock()
    private var queuedBuffers = 0
    private var playbackGeneration = 0
    var isPlaying: Bool { playbackLock.withLock { queuedBuffers > 0 } }
    var capturesMicrophone: Bool { tapInstalled }
    var isRunning: Bool { started && engine.isRunning }
    var muted = false
    private let bufferSeconds: TimeInterval
    private let echoGuardSeconds: TimeInterval
    private var replyProtectionEnabled = true
    private var resumeMicAt: TimeInterval = 0
    var protectReplies: Bool {
        get { playbackLock.withLock { replyProtectionEnabled } }
        set { playbackLock.withLock { replyProtectionEnabled = newValue } }
    }
    var replyProtected: Bool {
        let now = ProcessInfo.processInfo.systemUptime
        return playbackLock.withLock {
            guard replyProtectionEnabled else { return false }
            if queuedBuffers > 0 { resumeMicAt = max(resumeMicAt, now + echoGuardSeconds) }
            return now < resumeMicAt
        }
    }
    /// Called (off the main thread) when an interruption ended without permission to resume, so the conversation can't continue. iOS only.
    var onInterrupted: (@Sendable () -> Void)?
    #if os(iOS)
    private let audioSession = OrbitAudioSession()
    private var interrupted = false
    #endif
    init(bufferMilliseconds: Int = 160, replyEchoGuardMilliseconds: Int = 200) {
        bufferSeconds = Double(min(500, max(80, bufferMilliseconds))) / 1000
        echoGuardSeconds = Double(min(500, max(0, replyEchoGuardMilliseconds))) / 1000
        #if os(iOS)
        audioSession.onEvent = { [weak self] event in self?.handle(event) }
        #endif
    }
    #if os(iOS)
    /// iOS: the audio session must be configured and active before the engine starts, and released after it stops.
    private func activateSession() throws {
        do { try audioSession.activate() } catch { throw AudioError.initialization((error as NSError).code) }
    }
    private func handle(_ event: OrbitAudioSession.Event) {
        let pending = { self.playbackLock.withLock { self.queuedBuffers > 0 } }
        switch event {
        case .interruptionBegan:
            // A call, Siri or an alarm took the audio. Pause cleanly; no frames flow and queued speech holds.
            interrupted = true
            if started { player.pause(); engine.pause() }
        case .interruptionEnded(let shouldResume):
            guard interrupted else { return }
            interrupted = false
            guard started else { return }
            if shouldResume, (try? audioSession.reactivate()) != nil, (try? engine.start()) != nil {
                if pending() { player.play() }
            } else { DispatchQueue.main.async { [weak self] in self?.onInterrupted?() } }
        case .routeChanged:
            // Headphones or Bluetooth came or went: the engine's I/O format changed, so restart it on the new route.
            guard started, !interrupted else { return }
            engine.stop(); engine.prepare()
            if (try? engine.start()) != nil { if pending() { player.play() } }
            else { DispatchQueue.main.async { [weak self] in self?.onInterrupted?() } }
        }
    }
    #endif

    /// Speaker-only graph: never touches the input node or requests a microphone.
    func startPlayback() throws {
        guard let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 24_000, channels: 1, interleaved: false) else { throw AudioError.unavailable }
        #if os(iOS)
        try activateSession()
        #endif
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: format)
        if muted { engine.mainMixerNode.outputVolume = 0 }
        engine.prepare()
        do { try engine.start() } catch { stop(); throw AudioError.initialization((error as NSError).code) }
        started = true
    }

    func start() throws -> AsyncStream<Data> {
        #if os(iOS)
        try activateSession()
        #endif
        let input = engine.inputNode
        try input.setVoiceProcessingEnabled(true)
        let deviceFormat = input.outputFormat(forBus: 0)
        guard deviceFormat.sampleRate > 0, deviceFormat.channelCount > 0,
              // macOS VoiceProcessingIO can initially expose an aggregate format
              // containing microphone and reference channels. Negotiate a mono
              // client format instead of downmixing that aggregate into silence.
              let sourceFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: deviceFormat.sampleRate, channels: 1, interleaved: false),
              let inputFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true),
              let outputFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 24_000, channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: sourceFormat, to: inputFormat) else {
            throw AudioError.unavailable
        }
        let pair = AsyncStream<Data>.makeStream(bufferingPolicy: .bufferingNewest(8))
        continuation = pair.continuation
        let sink = pair.continuation
        engine.attach(player)
        let mixer = engine.mainMixerNode
        engine.connect(player, to: mixer, format: outputFormat)
        // VoiceProcessingIO requires identical client formats on both I/O nodes.
        // The mixer converts Gemini's 24 kHz playback into the microphone format;
        // the capture converter separately produces Gemini's 16 kHz input.
        engine.connect(mixer, to: engine.outputNode, format: sourceFormat)
        input.installTap(onBus: 0, bufferSize: 1024, format: sourceFormat) { [weak self] buffer, _ in
            guard let self else { return }
            let capacity = AVAudioFrameCount(Double(buffer.frameLength) * 16_000 / sourceFormat.sampleRate) + 32
            guard let converted = AVAudioPCMBuffer(pcmFormat: inputFormat, frameCapacity: capacity) else { return }
            var supplied = false
            var conversionError: NSError?
            converter.convert(to: converted, error: &conversionError) { _, status in
                if supplied { status.pointee = .noDataNow; return nil }
                supplied = true
                status.pointee = .haveData
                return buffer
            }
            guard conversionError == nil, converted.frameLength > 0,
                  let samples = converted.int16ChannelData?[0] else { return }
            let count = Int(converted.frameLength) * 2
            sink.yield(self.replyProtected ? Data(count: count) : Data(bytes: samples, count: count))
        }
        tapInstalled = true
        do {
            engine.prepare()
            try engine.start()
        } catch {
            stop()
            throw AudioError.initialization((error as NSError).code)
        }
        started = true
        return pair.stream
    }

    func play(_ data: Data) {
        guard started, data.count >= 2,
              let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 24_000, channels: 1, interleaved: false),
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(data.count / 2)),
              let output = buffer.floatChannelData?[0] else { return }
        buffer.frameLength = AVAudioFrameCount(data.count / 2)
        data.withUnsafeBytes { raw in
            let bytes = raw.bindMemory(to: UInt8.self)
            for i in 0..<Int(buffer.frameLength) {
                let sample = Int16(bitPattern: UInt16(bytes[2 * i]) | UInt16(bytes[2 * i + 1]) << 8)
                output[i] = Float(sample) / 32768
            }
        }
        let generation = playbackLock.withLock { queuedBuffers += 1; return playbackGeneration }
        player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { [weak self] _ in
            guard let self else { return }
            self.playbackLock.withLock { if generation == self.playbackGeneration { self.queuedBuffers = max(0, self.queuedBuffers - 1); if self.queuedBuffers == 0 { self.resumeMicAt = max(self.resumeMicAt, ProcessInfo.processInfo.systemUptime + self.echoGuardSeconds) } } }
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                let drained = self.playbackLock.withLock { generation == self.playbackGeneration && self.queuedBuffers == 0 }
                if drained { self.player.pause() }
            }
        }
        if !player.isPlaying {
            player.play(at: AVAudioTime(hostTime: mach_absolute_time() + AVAudioTime.hostTime(forSeconds: bufferSeconds)))
        }
    }

    func interruptPlayback() {
        guard started else { return }
        playbackLock.withLock { playbackGeneration += 1; queuedBuffers = 0; resumeMicAt = max(resumeMicAt, ProcessInfo.processInfo.systemUptime + echoGuardSeconds) }
        player.stop()
    }

    func stop() {
        playbackLock.withLock { playbackGeneration += 1; queuedBuffers = 0 }
        continuation?.finish()
        continuation = nil
        if tapInstalled { engine.inputNode.removeTap(onBus: 0); tapInstalled = false }
        player.stop()
        engine.stop()
        started = false
        #if os(iOS)
        audioSession.deactivate()
        #endif
    }

    enum AudioError: LocalizedError {
        case unavailable
        case initialization(Int)
        var errorDescription: String? {
            switch self {
            case .unavailable:
                return "The microphone or audio output is unavailable. Check the selected audio device."
            case .initialization(let code):
                return "Orbit could not start the microphone and speakers (audio error \(code)). Check the input and output devices in \(Platform.audioSettingsName), then try again."
            }
        }
    }

    #if DEBUG
    struct CaptureReport {
        var frames = 0
        var bytes = 0
        var peak = 0
    }

    @MainActor static func checkHardware() async throws -> CaptureReport {
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            throw AudioError.unavailable
        }
        let io = LiveAudioIO()
        defer { io.stop() }
        let frames = try io.start()
        var report = CaptureReport()
        for await frame in frames {
            // Exercise capture and conversion only. No audio is saved or sent.
            guard !frame.isEmpty else { continue }
            report.frames += 1
            report.bytes += frame.count
            report.peak = max(report.peak, frame.withUnsafeBytes { raw in
                raw.bindMemory(to: Int16.self).reduce(0) { max($0, abs(Int($1))) }
            })
            if report.frames >= 32 { return report }
        }
        throw AudioError.unavailable
    }
    #endif
}

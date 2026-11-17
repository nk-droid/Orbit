import AppKit
import Foundation

// Generated fixture only: this executable has no screen-capture API.
@main enum LocalVisionCheck {
    @MainActor static func main() async throws {
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 900, pixelsHigh: 600, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        NSColor.white.setFill(); NSRect(x: 0, y: 0, width: 900, height: 600).fill()
        let style: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 48), .foregroundColor: NSColor.black]
        ("ORBIT LOCAL TEST\nStatus: READY\nTotal: 42" as NSString).draw(in: NSRect(x: 50, y: 100, width: 800, height: 400), withAttributes: style)
        NSGraphicsContext.restoreGraphicsState()
        let local = LocalVision()
        defer { local.cancel() }
        let answer = try await local.analyze(bitmap.representation(using: .jpeg, properties: [.compressionFactor: 0.9])!, question: "Read the Status and Total in this synthetic test image.")
        guard answer.contains("42"), answer.localizedCaseInsensitiveContains("ready") else { throw ScreenPolicy.failure("The local model did not read the synthetic fixture correctly.") }
        print("ORBIT_LOCAL_VISION_CHECK success: the actual Swift adapter read a generated image using the local-only model; no screen capture or cloud model was used.")
    }
}

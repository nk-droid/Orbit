import PDFKit
import SwiftUI
/// A Drive or Gmail file previewed on a card (spec: file-preview-spec.md). The bytes, text and doc are fetched with the user's
/// ID token only when the view appears, rendered here and dropped when it goes away: no logs, storage, model, memory or sync.
@MainActor final class FilePreviewState: ObservableObject {
    enum Phase { case idle, loading, image(Data), pdf(Data), doc(RichDoc, truncated: Bool), other, failed(String) }
    @Published var phase: Phase = .idle
    private var task: Task<Void, Never>?
    func load(_ preview: GoogleModel.FilePreview) {
        guard case .idle = phase, preview.kind != "other" else { if case .idle = phase { phase = .other }; return }
        phase = .loading
        task = Task { [weak self] in
            guard let store = WorkspaceStore.active else { self?.phase = .failed("Sign in to Orbit to preview files."); return }
            do {
                let content = try await store.previewContent(preview.previewId)
                if Task.isCancelled { return }
                switch (preview.kind, content) {
                case ("image", .bytes(let data, let type)) where type.hasPrefix("image/") && Platform.image(fromPNG: data) != nil: self?.phase = .image(data)
                case ("pdf", .bytes(let data, let type)) where type == "application/pdf" && PDFDocument(data: data) != nil: self?.phase = .pdf(data)
                case ("doc", .doc(let value)):
                    guard let doc = RichTree.decode(value["doc"]) else { self?.phase = .failed("Orbit couldn't show this file."); return }
                    self?.phase = .doc(doc, truncated: value["truncated"] as? Bool == true)
                default: self?.phase = .failed("Orbit couldn't show this file.")
                }
            } catch { if !Task.isCancelled { self?.phase = .failed(error.localizedDescription) } }
        }
    }
    func release() { task?.cancel(); task = nil; if case .idle = phase {} else { phase = .idle } }
    deinit { task?.cancel() }
}
struct FilePreviewView: View {
    let preview: GoogleModel.FilePreview
    var close: (() -> Void)? = nil
    @StateObject private var state = FilePreviewState()
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: GoogleModel.fileSymbol(mimeType: preview.mimeType, name: preview.name)).foregroundStyle(OrbitGlassDesign.color("muted")).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(preview.name).font(OrbitTypography.body(12)).fontWeight(.medium).lineLimit(2)
                    Text(GoogleModel.fileDetail(preview)).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                }
                Spacer(minLength: 0)
                if let close { Button { close() } label: { Image(systemName: "xmark") }.buttonStyle(.plain).accessibilityLabel("Close preview").help("Close preview") }
            }
            content
            if let url = preview.openUrl {
                let label = GoogleModel.fileOpenLabel(preview.source)
                Button(label + " ↗") { Platform.open(url) }.controlSize(.small).accessibilityLabel(label)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onAppear { state.load(preview) }
        .onDisappear { state.release() }
    }
    @ViewBuilder private var content: some View {
        switch state.phase {
        case .idle, .loading: ProgressView().controlSize(.small).accessibilityLabel("Loading preview")
        case .image(let data): if let image = Platform.image(fromPNG: data) { image.resizable().aspectRatio(contentMode: .fit).frame(maxWidth: .infinity).accessibilityLabel(preview.name) }
        case .pdf(let data): PDFPreview(data: data).frame(maxWidth: .infinity).frame(height: 340).clipShape(RoundedRectangle(cornerRadius: 6))
        case .doc(let doc, let truncated):
            VStack(alignment: .leading, spacing: 6) {
                Text("Untrusted file content, shown as text.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                RichTextView(doc: doc)
                if truncated { Text("Showing the start of the file.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            }
        case .other: Text("Orbit can't show this type of file here.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        case .failed(let message): Text(message).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")).fixedSize(horizontal: false, vertical: true)
        }
    }
}
#if os(macOS)
private struct PDFPreview: NSViewRepresentable {
    let data: Data
    func makeNSView(context: Context) -> PDFView { let view = PDFView(); view.autoScales = true; view.displayMode = .singlePageContinuous; view.document = PDFDocument(data: data); return view }
    func updateNSView(_ view: PDFView, context: Context) {}
}
#else
private struct PDFPreview: UIViewRepresentable {
    let data: Data
    func makeUIView(context: Context) -> PDFView { let view = PDFView(); view.autoScales = true; view.displayMode = .singlePageContinuous; view.document = PDFDocument(data: data); return view }
    func updateUIView(_ view: PDFView, context: Context) {}
}
#endif
/// The attachment chips under a Gmail message. A chip's Preview button is the only thing that asks the backend for a preview.
@MainActor final class MailFilePreviewState: ObservableObject {
    @Published var openKey: String?
    @Published var preview: GoogleModel.FilePreview?
    @Published var loading = false
    @Published var error = ""
    private var task: Task<Void, Never>?
    func toggle(_ file: GoogleModel.MailFile, connectionId: String) {
        let key = file.messageId + "/" + file.attachmentId
        if openKey == key { close(); return }
        close(); openKey = key; loading = true
        task = Task { [weak self] in
            guard let store = WorkspaceStore.active else { self?.finish(key, error: "Sign in to Orbit to preview files."); return }
            do {
                let result = try await store.previewFile(["source": "gmail", "connectionId": connectionId, "messageId": file.messageId, "attachmentId": file.attachmentId])
                if !Task.isCancelled, self?.openKey == key { self?.preview = result; self?.loading = false }
            } catch { if !Task.isCancelled { self?.finish(key, error: error.localizedDescription) } }
        }
    }
    private func finish(_ key: String, error: String) { if openKey == key { loading = false; self.error = error } }
    func close() { task?.cancel(); task = nil; openKey = nil; preview = nil; loading = false; error = "" }
    deinit { task?.cancel() }
}
struct MailFileChips: View {
    let files: [GoogleModel.MailFile]
    let connectionId: String
    @StateObject private var state = MailFilePreviewState()
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(files.enumerated()), id: \.offset) { _, file in
                HStack(spacing: 6) {
                    Image(systemName: GoogleModel.fileSymbol(mimeType: file.mimeType, name: file.name)).foregroundStyle(OrbitGlassDesign.color("muted")).accessibilityHidden(true)
                    Text(file.name).font(OrbitTypography.body(12)).lineLimit(1).truncationMode(.middle)
                    if let size = GoogleModel.fileSizeLabel(file.size) { Text(size).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
                    Spacer(minLength: 0)
                    Button("Preview") { state.toggle(file, connectionId: connectionId) }.controlSize(.small).accessibilityLabel("Preview \(file.name)")
                }
                if state.openKey == file.messageId + "/" + file.attachmentId {
                    if let preview = state.preview { FilePreviewView(preview: preview, close: { state.close() }) }
                    else if state.loading { ProgressView().controlSize(.small).accessibilityLabel("Loading preview") }
                    else if !state.error.isEmpty { Text(state.error).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")).fixedSize(horizontal: false, vertical: true) }
                }
            }
        }
    }
}

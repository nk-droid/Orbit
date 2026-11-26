import SwiftUI
/// A Google read result as a card body (backend workspace/views.py): mail and chat reuse their curated cards; rows, text
/// and table are generic. Everything is Google content, shown as plain text; links open only through GoogleModel.viewLink.
struct GoogleReadView: View {
    let view: [String: Any]
    var body: some View {
        switch view["kind"] as? String {
        case "mail_list": MailListCardView(data: view)
        case "mail_thread": MailThreadCardView(data: view)
        case "chat_messages": ChatMessagesCardView(data: view)
        case "rows": rows
        case "text": text
        case "table": table
        case "file": if let preview = GoogleModel.filePreview(view["preview"] as? [String: Any] ?? [:]) { FilePreviewView(preview: preview) }
        default: EmptyView()
        }
    }
    private func muted(_ value: String) -> some View { Text(value).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
    private var rows: some View {
        let items = view["rows"] as? [[String: Any]] ?? []
        return VStack(alignment: .leading, spacing: 6) {
            if items.isEmpty { muted(GoogleModel.emptyText(view, "Nothing to show.")) }
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                let title = item["title"] as? String ?? ""
                let link = GoogleModel.viewLink(item["url"])
                let detail = [item["detail"] as? String, item["meta"] as? String].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
                // The row itself opens the link (same URL check); there is no separate open button.
                OrbitListRow(title: title, detail: detail, open: link.map { url in { Platform.open(url) } })
            }
            if view["truncated"] as? Bool == true { muted("Showing the first 50.") }
            if let url = GoogleModel.viewLink(view["url"]) { OrbitButton("Open in Google ↗") { Platform.open(url) }.controlSize(.small) }
        }
    }
    private var text: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(view["text"] as? String ?? "").font(OrbitTypography.body(13)).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            if view["truncated"] as? Bool == true { muted("Showing the start of the document.") }
            if let url = GoogleModel.viewLink(view["url"]) { let label = (view["linkLabel"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "Open in Google Docs"; OrbitButton(label + " ↗") { Platform.open(url) }.controlSize(.small).accessibilityLabel(label) }
        }
    }
    private var table: some View {
        let cells = (view["rows"] as? [[Any]] ?? []).map { $0.map { "\($0)" } }
        let columns = cells.map(\.count).max() ?? 0
        return VStack(alignment: .leading, spacing: 6) {
            // Wide tables scroll inside the card; the card itself never grows past its slot.
            ScrollView(.horizontal) {
                Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 6) {
                    ForEach(Array(cells.enumerated()), id: \.offset) { index, row in
                        GridRow {
                            ForEach(0..<columns, id: \.self) { column in
                                Text(column < row.count ? row[column] : "").font(OrbitTypography.body(12)).fontWeight(index == 0 ? .semibold : .regular)
                                    .foregroundStyle(OrbitGlassDesign.color(index == 0 ? "ink" : "ink")).lineLimit(2).frame(maxWidth: 160, alignment: .leading)
                            }
                        }
                        if index == 0 { Divider().gridCellColumns(max(columns, 1)) }
                    }
                }.textSelection(.enabled).padding(.vertical, 2)
            }.scrollIndicators(.never)
            if cells.isEmpty { muted("No values in this range.") }
            if view["truncated"] as? Bool == true { muted("Showing the first 50 rows and 12 columns.") }
        }
    }
}

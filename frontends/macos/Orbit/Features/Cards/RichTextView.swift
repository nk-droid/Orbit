import AppKit
import Combine
import SwiftUI
/// Renders the rich text plan (spec: .kiro/specs/rich-text §6, plan and parser in RichText.swift). Only the plan is drawn: no HTML,
/// no web view, no styles or attributes from content, nothing loaded from the network. Links open through `open`, which each
/// card wires to its integration's safe-URL check; the default opens only what passes `RichURL.safe`.
enum RichOpen {
    static func standard(_ url: String) { if let safe = RichURL.safe(url), let target = URL(string: safe) { NSWorkspace.shared.open(target) } }
}
/// A tiny observable flag (`@State` isn't available in the command-line build).
@MainActor final class RichFlag: ObservableObject { @Published var on = false }
private enum RichColor {
    static var ink: Color { OrbitGlassDesign.color("ink") }
    static var muted: Color { OrbitGlassDesign.color("muted") }
    static var accent: Color { OrbitGlassDesign.color("accent") }
    static var warm: Color { OrbitGlassDesign.color("warm") }
    static var alert: Color { OrbitGlassDesign.color("alert") }
    static var ok: Color { OrbitGlassDesign.color("ok") }
    static func tone(_ name: String) -> Color { name == "warn" ? warm.opacity(0.85) : name == "alert" ? alert : name == "ok" ? ok : accent }
}

// MARK: - Inline runs

enum RichInlineStyle {
    /// Runs as one `AttributedString`: marks become font, strike and underline; links carry their URL (already safe).
    static func attributed(_ runs: [RichRun], size: CGFloat = 13, bold: Bool = false, title: Bool = false) -> AttributedString {
        var out = AttributedString()
        for run in runs {
            var piece = AttributedString(run.text)
            var font = title ? OrbitTypography.title(size) : OrbitTypography.body(size)
            if bold || run.marks.contains(.bold) { font = font.weight(.semibold) }
            if run.marks.contains(.italic) { font = font.italic() }
            if run.marks.contains(.code) {
                font = OrbitTypography.mono(size - 1)
                piece.backgroundColor = Color.white.opacity(0.08)
            }
            if run.note { font = OrbitTypography.body(11); piece.foregroundColor = RichColor.muted }
            if run.mention != nil {
                font = OrbitTypography.body(size - 1)
                piece.backgroundColor = Color.white.opacity(0.09)
                if run.mention == "date" { piece.foregroundColor = RichColor.muted }
            }
            piece.font = font
            if run.marks.contains(.strike) { piece.strikethroughStyle = .single; piece.foregroundColor = RichColor.muted }
            if run.marks.contains(.underline) { piece.underlineStyle = .single }
            if let link = run.link, let url = URL(string: link) {
                piece.link = url
                piece.foregroundColor = RichColor.accent
                piece.underlineStyle = .single
            }
            out.append(piece)
        }
        return out
    }
}
private struct RunsText: View {
    let runs: [RichRun]
    var size: CGFloat = 13
    var bold = false
    var title = false
    var body: some View {
        Text(RichInlineStyle.attributed(runs, size: size, bold: bold, title: title)).lineSpacing(2.5)
            .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
    }
}

// MARK: - Blocks

/// A rich text document (a backend `doc` tree).
struct RichTextView: View {
    let plan: RichPlan
    var open: (String) -> Void = RichOpen.standard
    init(doc: RichDoc, open: @escaping (String) -> Void = RichOpen.standard, moreHint: String? = nil) {
        plan = RichPlan.build(doc, moreHint: moreHint); self.open = open
    }
    var body: some View {
        PlanBlocksView(blocks: plan.blocks, open: open, spacing: 8)
            .font(OrbitTypography.body(13)).foregroundStyle(RichColor.ink).frame(maxWidth: .infinity, alignment: .leading)
            .environment(\.openURL, OpenURLAction { url in open(url.absoluteString); return .handled })
    }
}
/// Model-written text (notes, replies) with the light markdown subset.
struct LightTextView: View {
    let text: String
    var open: (String) -> Void = RichOpen.standard
    var body: some View { RichTextView(doc: RichText.parseLight(text), open: open) }
}
/// Renders `doc` when the backend sent one, otherwise the raw text as before (older backends, plain content).
struct DocOrText: View {
    let doc: Any?
    let text: String?
    var open: (String) -> Void = RichOpen.standard
    var moreHint: String? = nil
    var fallback: Font = OrbitTypography.mono(10)
    var body: some View {
        if let tree = RichTree.decode(doc) { RichTextView(doc: tree, open: open, moreHint: moreHint) }
        else if let text, !text.isEmpty { Text(text).font(fallback).textSelection(.enabled) }
    }
}
/// JSON shown in the review cards ("Exact fields", "Result").
struct JSONCodeView: View {
    let text: String
    var body: some View { CodeBlockView(text: text, language: "json") }
}
/// Code, diffs, logs and JSON: mono in an inset, sideways scroll inside the block only, Copy, optional line numbers.
struct CodeBlockView: View {
    let plan: CodePlan
    init(text: String, language: String? = nil, lines: Bool = false, more: Int? = nil) { plan = CodePlanner.plan(text: text, language: language, lines: lines, more: more) }
    var body: some View { CodePlanView(plan: plan) }
}

private struct PlanBlocksView: View {
    let blocks: [PlanBlock]
    let open: (String) -> Void
    var spacing: CGFloat = 8
    var body: some View {
        VStack(alignment: .leading, spacing: spacing) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in PlanBlockView(block: block, open: open) }
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}
private struct PlanBlockView: View {
    let block: PlanBlock
    let open: (String) -> Void
    var body: some View {
        switch block {
        case let .heading(level, runs):
            RunsText(runs: runs, size: level == 1 ? 16 : level == 2 ? 14.5 : 13, bold: true, title: true).padding(.top, 4)
        case let .paragraph(runs): RunsText(runs: runs)
        case let .list(ordered, start, items): ListView(ordered: ordered, start: start, items: items, open: open)
        case let .quote(blocks):
            HStack(alignment: .top, spacing: 10) {
                RoundedRectangle(cornerRadius: 1).fill(RichColor.accent.opacity(0.4)).frame(width: 2)
                PlanBlocksView(blocks: blocks, open: open, spacing: 4).foregroundStyle(RichColor.muted)
            }.fixedSize(horizontal: false, vertical: true)
        case let .callout(tone, icon, blocks):
            let color = RichColor.tone(tone)
            HStack(alignment: .top, spacing: 10) {
                Text(icon).font(OrbitTypography.mono(10).weight(.semibold)).foregroundStyle(color).frame(width: 18, height: 18)
                    .background(Circle().fill(color.opacity(0.18))).padding(.top, 1).accessibilityHidden(true)
                PlanBlocksView(blocks: blocks, open: open, spacing: 6)
            }
            .padding(.horizontal, 12).padding(.vertical, 10).frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: OrbitCardMetrics.insetRadius, style: .continuous).fill(color.opacity(0.08)))
            .overlay(RoundedRectangle(cornerRadius: OrbitCardMetrics.insetRadius, style: .continuous).strokeBorder(color.opacity(0.24), lineWidth: 1))
            .accessibilityElement(children: .contain).accessibilityLabel(tone == "info" ? "Note" : tone == "warn" ? "Warning" : tone == "alert" ? "Alert" : "Success")
        case let .details(summary, collapsed, blocks): DetailsView(summary: summary, collapsed: collapsed, blocks: blocks, open: open)
        case let .code(plan): CodePlanView(plan: plan)
        case let .table(table): TableView(table: table)
        case .rule:
            LinearGradient(colors: [.white.opacity(0.02), .white.opacity(0.12), .white.opacity(0.02)], startPoint: .leading, endPoint: .trailing).frame(height: 1).padding(.vertical, 4)
        case let .columns(columns):
            RichColumns { ForEach(Array(columns.enumerated()), id: \.offset) { _, column in PlanBlocksView(blocks: column, open: open, spacing: 6) } }
        case let .ref(ref): RefChip(ref: ref, open: open)
        case let .more(text): Text(text).font(OrbitTypography.body(11)).foregroundStyle(RichColor.muted).padding(.top, 2)
        }
    }
}
private struct ListView: View {
    let ordered: Bool
    let start: Int
    let items: [RichPlanItem]
    let open: (String) -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            ForEach(Array(items.enumerated()), id: \.offset) { index, item in
                HStack(alignment: .firstTextBaseline, spacing: item.checked == nil ? 6 : 9) {
                    if let checked = item.checked { ReadOnlyBox(checked: checked) }
                    else { Text(ordered ? "\(start + index)." : "•").font(OrbitTypography.body(13)).foregroundStyle(RichColor.muted).frame(minWidth: ordered ? 20 : 12, alignment: .trailing) }
                    PlanBlocksView(blocks: item.blocks, open: open, spacing: 2)
                }
            }
        }.padding(.leading, 2)
    }
}
/// A task-list box. It's a drawing, not a control: content can't be toggled from a card.
private struct ReadOnlyBox: View {
    let checked: Bool
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 4, style: .continuous).fill(checked ? RichColor.accent : Color.white.opacity(0.05))
            RoundedRectangle(cornerRadius: 4, style: .continuous).strokeBorder(Color.white.opacity(checked ? 0.3 : 0.22), lineWidth: 1)
            if checked { Image(systemName: "checkmark").font(.system(size: 8, weight: .bold)).foregroundStyle(OrbitGlassDesign.color("canvas")) }
        }.frame(width: 14, height: 14).alignmentGuide(.firstTextBaseline) { $0[.bottom] - 2 }
            .accessibilityElement().accessibilityLabel(checked ? "Done" : "Not done")
    }
}
private struct DetailsView: View {
    let summary: [RichRun]
    let collapsed: Bool
    let blocks: [PlanBlock]
    let open: (String) -> Void
    @StateObject private var flag = RichFlag()
    var body: some View {
        let shape = RoundedRectangle(cornerRadius: OrbitCardMetrics.insetRadius, style: .continuous)
        VStack(alignment: .leading, spacing: 0) {
            Button { flag.on.toggle() } label: {
                HStack(spacing: 8) {
                    Text("›").rotationEffect(.degrees(flag.on ? 90 : 0)).animation(.easeOut(duration: 0.15), value: flag.on)
                    Text(RichInlineStyle.attributed(summary, size: 12)).lineLimit(2)
                    Spacer(minLength: 0)
                }.font(OrbitTypography.body(12)).foregroundStyle(RichColor.muted).padding(.horizontal, 12).padding(.vertical, 8).contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityLabel(flag.on ? "Hide" : "Show").accessibilityValue(flag.on ? "Expanded" : "Collapsed")
            if flag.on || (!collapsed && !OrbitRender.flat) { PlanBlocksView(blocks: blocks, open: open, spacing: 6).padding(.horizontal, 12).padding(.bottom, 10) }
        }
        .background(shape.fill(Color.white.opacity(0.03))).overlay(shape.strokeBorder(Color.white.opacity(0.07), lineWidth: 1))
    }
}

// MARK: - Code

@MainActor final class CodeCopyState: ObservableObject {
    @Published var copied = false
    func copy(_ text: String) {
        NSPasteboard.general.clearContents(); NSPasteboard.general.setString(text, forType: .string)
        copied = true
        Task { try? await Task.sleep(nanoseconds: 1_500_000_000); copied = false }
    }
}
private struct CodePlanView: View {
    let plan: CodePlan
    @StateObject private var copy = CodeCopyState()
    private func color(_ token: CodeToken, _ style: CodeLineStyle) -> Color {
        switch token {
        case .key: return RichColor.ink
        case .string: return RichColor.accent
        case .number: return RichColor.warm
        case .literal: return RichColor.muted
        case .plain: return style == .add ? RichColor.ok.opacity(0.9) : style == .del ? RichColor.alert.opacity(0.9) : style == .hunk ? RichColor.muted : RichColor.ink
        }
    }
    private func attributed(_ row: CodeRow) -> AttributedString {
        var out = AttributedString()
        for span in row.spans {
            var piece = AttributedString(span.text)
            piece.font = OrbitTypography.mono(11.5); piece.foregroundColor = color(span.token, row.style)
            out.append(piece)
        }
        return out.characters.isEmpty ? AttributedString(" ") : out
    }
    private var lines: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(plan.rows.enumerated()), id: \.offset) { _, row in
                HStack(alignment: .top, spacing: 12) {
                    if let number = row.number { Text(String(number)).font(OrbitTypography.mono(11)).foregroundStyle(RichColor.muted.opacity(0.5)).frame(minWidth: 26, alignment: .trailing).accessibilityHidden(true) }
                    Text(attributed(row)).fixedSize(horizontal: !OrbitRender.flat, vertical: true)
                }
                .padding(.horizontal, 12).frame(maxWidth: OrbitRender.flat ? .infinity : nil, alignment: .leading)
                .background(row.style == .add ? RichColor.ok.opacity(0.12) : row.style == .del ? RichColor.alert.opacity(0.12) : Color.clear)
            }
        }.padding(.vertical, 8).textSelection(.enabled)
    }
    var body: some View {
        let shape = RoundedRectangle(cornerRadius: OrbitCardMetrics.controlRadius, style: .continuous)
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(plan.language.uppercased()).font(OrbitTypography.mono(9)).tracking(1).foregroundStyle(RichColor.muted)
                Spacer()
                Button(copy.copied ? plan.copiedLabel : plan.copyLabel) { copy.copy(plan.text) }.orbitQuiet().controlSize(.small)
            }.padding(.leading, 12).padding(.trailing, 4).padding(.vertical, 2)
            Rectangle().fill(Color.white.opacity(0.05)).frame(height: 1)
            if OrbitRender.flat { lines } else { ScrollView(.horizontal) { lines }.scrollIndicators(.never) }
            if let more = plan.more { Text(more).font(OrbitTypography.body(11)).foregroundStyle(RichColor.muted).padding(.horizontal, 12).padding(.bottom, 8) }
        }
        .background(shape.fill(Color.black.opacity(0.28))).overlay(shape.strokeBorder(Color.white.opacity(0.08), lineWidth: 1)).clipShape(shape)
    }
}

// MARK: - Tables, columns, chips

private struct TableView: View {
    let table: RichPlanTable
    private func alignment(_ column: Int) -> (Alignment, TextAlignment) {
        let value = column < table.align.count ? table.align[column] : nil
        return value == "right" ? (.trailing, .trailing) : value == "center" ? (.center, .center) : (.leading, .leading)
    }
    private func cell(_ runs: [RichRun], _ column: Int, header: Bool) -> some View {
        let (frame, text) = alignment(column)
        return Text(RichInlineStyle.attributed(runs, size: 12, bold: header)).multilineTextAlignment(text).lineSpacing(2)
            .frame(maxWidth: 240, alignment: frame).fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 10).padding(.vertical, 6).textSelection(.enabled)
    }
    private var grid: some View {
        Grid(alignment: .topLeading, horizontalSpacing: 0, verticalSpacing: 0) {
            if !table.header.isEmpty {
                GridRow { ForEach(Array(table.header.enumerated()), id: \.offset) { column, runs in cell(runs, column, header: true) } }
                    .background(Color.white.opacity(0.04))
                Divider().overlay(Color.white.opacity(0.06))
            }
            ForEach(Array(table.rows.enumerated()), id: \.offset) { index, row in
                GridRow { ForEach(Array(row.enumerated()), id: \.offset) { column, runs in cell(runs, column, header: false) } }
                if index < table.rows.count - 1 { Divider().overlay(Color.white.opacity(0.05)) }
            }
        }
    }
    var body: some View {
        let shape = RoundedRectangle(cornerRadius: OrbitCardMetrics.controlRadius, style: .continuous)
        Group {
            if OrbitRender.flat { grid.frame(maxWidth: .infinity, alignment: .leading) } else { ScrollView(.horizontal) { grid }.scrollIndicators(.never) }
        }.clipShape(shape).overlay(shape.strokeBorder(Color.white.opacity(0.08), lineWidth: 1))
    }
}
/// Columns side by side when the card is wide enough for them (160 pt each), stacked otherwise.
private struct RichColumns: Layout {
    var minimum: CGFloat = 160
    var gap: CGFloat = 12
    private func perRow(_ width: CGFloat, _ count: Int) -> Int { max(1, min(count, Int(((width + gap) / (minimum + gap)).rounded(.down)))) }
    private func measure(width: CGFloat, subviews: Subviews) -> (columns: Int, cell: CGFloat, rows: [CGFloat]) {
        let columns = perRow(width, subviews.count)
        let cell = (width - gap * CGFloat(columns - 1)) / CGFloat(columns)
        var rows: [CGFloat] = []
        var index = 0
        while index < subviews.count {
            let slice = subviews[index..<min(index + columns, subviews.count)]
            rows.append(slice.map { $0.sizeThatFits(ProposedViewSize(width: cell, height: nil)).height }.max() ?? 0)
            index += columns
        }
        return (columns, cell, rows)
    }
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard !subviews.isEmpty else { return .zero }
        let width = proposal.width ?? CGFloat(subviews.count) * (minimum + gap)
        let layout = measure(width: width, subviews: subviews)
        return CGSize(width: width, height: layout.rows.reduce(0, +) + gap * CGFloat(max(layout.rows.count - 1, 0)))
    }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard !subviews.isEmpty else { return }
        let layout = measure(width: bounds.width, subviews: subviews)
        var y = bounds.minY
        for (row, height) in layout.rows.enumerated() {
            for column in 0..<layout.columns {
                let index = row * layout.columns + column
                guard index < subviews.count else { break }
                subviews[index].place(at: CGPoint(x: bounds.minX + CGFloat(column) * (layout.cell + gap), y: y), anchor: .topLeading, proposal: ProposedViewSize(width: layout.cell, height: height))
            }
            y += height + gap
        }
    }
}
private struct RefChip: View {
    let ref: RichPlanRef
    let open: (String) -> Void
    var body: some View {
        let chip = HStack(spacing: 7) {
            Text(ref.icon).foregroundStyle(RichColor.muted).accessibilityHidden(true)
            Text(ref.kindLabel.uppercased()).font(OrbitTypography.mono(8.5)).tracking(1).foregroundStyle(RichColor.muted)
            Text(ref.title).font(OrbitTypography.body(12)).lineLimit(1).truncationMode(.tail)
            if let host = ref.host { Text(host).font(OrbitTypography.body(11)).foregroundStyle(RichColor.muted).lineLimit(1) }
        }
        .padding(.horizontal, 10).padding(.vertical, 5)
        .background(Capsule(style: .continuous).fill(Color.white.opacity(0.05))).overlay(Capsule(style: .continuous).strokeBorder(Color.white.opacity(0.09), lineWidth: 1))
        if let link = ref.link { Button { open(link) } label: { chip }.buttonStyle(.plain) } else { chip }
    }
}

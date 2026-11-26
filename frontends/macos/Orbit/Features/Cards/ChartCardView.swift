import SwiftUI
import Charts
import Combine

private let graphColors: [Color] = [Color(red: 0.39, green: 0.85, blue: 0.96), Color(red: 0.72, green: 0.65, blue: 1), .orange, .mint, .pink, .blue, .yellow, .brown, .teal, .purple, .red, .cyan]
@MainActor private final class GraphViewState: ObservableObject { @Published var showData = false }
private struct GraphPoint: Identifiable {
    let id: String; let label: String; let name: String; let value: Double; let colorKey: String; let color: Color
}
struct ChartCardView: View {
    let graph: OrbitChart
    @StateObject private var state = GraphViewState()
    private var pie: Bool { ["pie", "donut"].contains(graph.type) }
    private var points: [GraphPoint] {
        graph.series.enumerated().flatMap { seriesIndex, series -> [GraphPoint] in
            var segment = 0
            return series.values.enumerated().compactMap { index, value -> GraphPoint? in
                guard let value else { segment += 1; return nil }
                return GraphPoint(id: "\(seriesIndex):\(index)", label: graph.labels[index], name: series.name, value: value, colorKey: graph.type == "bar" ? series.name : "\(seriesIndex):\(segment)", color: graphColors[seriesIndex])
            }
        }
    }
    private func number(_ value: Double?) -> String { value.map { $0.formatted(.number.precision(.fractionLength(0...6))) } ?? "—" }
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(graph.origin).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("accent"))
            if let source = graph.source { Text(source).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")).textSelection(.enabled) }
            if pie { pieChart.frame(height: 250) } else { cartesianChart.frame(height: 260) }
            if !pie { Text([graph.xLabel.map { "X: \($0)" }, (graph.yLabel != nil || graph.unit != nil) ? "Y: \(graph.yLabel ?? "Value")\(graph.unit.map { " (\($0))" } ?? "")" : nil].compactMap { $0 }.joined(separator: " · ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            let labels = pie ? graph.labels : graph.series.map(\.name)
            VStack(alignment: .leading, spacing: 5) { ForEach(labels.indices, id: \.self) { index in HStack(spacing: 7) { Circle().fill(graphColors[index % graphColors.count]).frame(width: 8, height: 8); Text(labels[index]).font(OrbitTypography.body(11)) } } }
            OrbitButton(state.showData ? "Hide data" : "Show data") { state.showData.toggle() }.controlSize(.small)
            if state.showData {
                ScrollView([.horizontal, .vertical]) {
                    VStack(alignment: .leading, spacing: 9) {
                        HStack { Text(graph.xLabel ?? "Category").frame(width: 130, alignment: .leading); ForEach(graph.series.indices, id: \.self) { series in Text(graph.series[series].name + (graph.unit.map { " (\($0))" } ?? "")).frame(width: 100, alignment: .trailing) } }.fontWeight(.semibold)
                        ForEach(graph.labels.indices, id: \.self) { index in HStack { Text(graph.labels[index]).frame(width: 130, alignment: .leading); ForEach(graph.series.indices, id: \.self) { series in Text(number(graph.series[series].values[index])).frame(width: 100, alignment: .trailing).monospacedDigit() } } }
                    }.font(OrbitTypography.body(11)).padding(.vertical, 8).textSelection(.enabled)
                }.frame(maxHeight: 220).accessibilityLabel("Chart data table")
            }
        }
    }
    private var pieChart: some View {
        Chart(graph.labels.indices, id: \.self) { index in
            if let value = graph.series[0].values[index], value > 0 {
                SectorMark(angle: .value("Value", value), innerRadius: .ratio(graph.type == "donut" ? 0.55 : 0), angularInset: 1.5)
                    .foregroundStyle(by: .value("Category", graph.labels[index]))
                    .accessibilityLabel(graph.labels[index]).accessibilityValue(number(value) + (graph.unit.map { " \($0)" } ?? ""))
            }
        }.chartForegroundStyleScale(domain: graph.labels, range: graph.labels.indices.map { graphColors[$0 % graphColors.count] }).chartLegend(.hidden)
    }
    private var cartesianChart: some View {
        let values = points
        let keys = values.reduce(into: [String]()) { if !$0.contains($1.colorKey) { $0.append($1.colorKey) } }
        let colors = keys.map { key in values.first { $0.colorKey == key }!.color }
        return Chart(values) { point in
            if graph.type == "bar" {
                BarMark(x: .value("Category", point.label), y: .value("Value", point.value)).position(by: .value("Series", point.name)).foregroundStyle(by: .value("Color", point.colorKey)).accessibilityLabel("\(point.label), \(point.name)").accessibilityValue(number(point.value))
            } else {
                if graph.type == "area" { AreaMark(x: .value("Category", point.label), y: .value("Value", point.value), stacking: .unstacked).foregroundStyle(by: .value("Color", point.colorKey)).opacity(0.18) }
                LineMark(x: .value("Category", point.label), y: .value("Value", point.value)).foregroundStyle(by: .value("Color", point.colorKey)).lineStyle(StrokeStyle(lineWidth: 2))
                PointMark(x: .value("Category", point.label), y: .value("Value", point.value)).foregroundStyle(by: .value("Color", point.colorKey)).symbolSize(18).accessibilityLabel("\(point.label), \(point.name)").accessibilityValue(number(point.value))
            }
        }.chartForegroundStyleScale(domain: keys, range: colors).chartXScale(domain: graph.labels).chartYScale(domain: graph.domain).chartLegend(.hidden)
        .chartXAxis { AxisMarks { value in AxisGridLine().foregroundStyle(.secondary.opacity(0.12)); AxisTick(); AxisValueLabel { if let label = value.as(String.self) { Text(label.count > 10 ? String(label.prefix(10)) + "…" : label).font(.system(size: 9)) } } } }
    }
}

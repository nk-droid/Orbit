import AppKit
import SwiftUI

// Render generated fixture views directly; never capture a screen or user window.
@main enum ChartPreview {
    @MainActor static func main() throws {
        _ = NSApplication.shared
        let fixtures = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/charts.json"))) as! [String: [[String: Any]]]
        let graphs = try Array(fixtures["valid"]!.prefix(5)).map { try OrbitChart.parse($0["chart"]) }
        let content = VStack(alignment: .leading, spacing: 18) {
            ForEach(0..<3) { row in
                HStack(alignment: .top, spacing: 18) {
                    ForEach(0..<2) { col in
                        let index = row * 2 + col
                        if index < graphs.count {
                            VStack(alignment: .leading, spacing: 12) { Text(graphs[index].type.capitalized + " chart").font(.headline); ChartCardView(graph: graphs[index]) }.padding(22).frame(width: 500, height: 490, alignment: .topLeading).background(Color(red: 0.045, green: 0.07, blue: 0.11), in: RoundedRectangle(cornerRadius: 12))
                        }
                    }
                }
            }
        }.padding(20).background(Color.black).foregroundStyle(Color.white).environment(\.colorScheme, .dark)
        let renderer = ImageRenderer(content: content); renderer.scale = 1
        guard let image = renderer.cgImage, let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else { throw NSError(domain: "ChartPreview", code: 1) }
        try png.write(to: URL(fileURLWithPath: ".cache/chart-preview.png"))
        print("Rendered all five native chart types from synthetic data; no screen capture used.")
    }
}

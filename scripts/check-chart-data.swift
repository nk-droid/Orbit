import Foundation
@main enum ChartDataCheck {
    static func main() throws {
        let fixtures = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/charts.json"))) as! [String: [[String: Any]]]
        for row in fixtures["valid"]! { _ = try OrbitChart.parse(row["chart"]) }
        for row in fixtures["invalid"]! {
            do { _ = try OrbitChart.parse(row["chart"]) } catch { continue }
            fatalError("Invalid chart was accepted.")
        }
        for value in [Double.nan, Double.infinity, -Double.infinity] {
            var raw = fixtures["valid"]![0]["chart"] as! [String: Any]
            raw["series"] = [["name": "Invalid", "values": [value, 1, 2]]]
            do { _ = try OrbitChart.parse(raw) } catch { continue }
            fatalError("Non-finite chart data was accepted.")
        }
        print("CHART_DATA_CHECK success: chart types, number types, limits, missing values, provenance, and malformed payload rejection passed.")
    }
}

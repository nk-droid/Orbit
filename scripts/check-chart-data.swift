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
        // W2: an explicit null optional field is the same as an omitted one; other wrong types still fail; labels count code points like web and Android.
        for key in ["unit", "xLabel", "yLabel", "source"] {
            var raw = fixtures["valid"]![0]["chart"] as! [String: Any]
            raw[key] = NSNull()
            let chart = try OrbitChart.parse(raw)
            guard chart.unit == nil || key != "unit", chart.xLabel == nil || key != "xLabel", chart.yLabel == nil || key != "yLabel", chart.source == nil || key != "source" else { fatalError("null \(key) was kept") }
            raw[key] = 5
            do { _ = try OrbitChart.parse(raw); fatalError("A numeric \(key) was accepted") } catch {}
        }
        do {
            var raw = fixtures["valid"]![0]["chart"] as! [String: Any]
            raw["unit"] = String(repeating: "x", count: 33)
            do { _ = try OrbitChart.parse(raw); fatalError("A 33-character unit was accepted") } catch {}
            let family = "👨‍👩‍👧‍👦"   // 7 code points, 1 grapheme
            var labels = (raw["labels"] as! [String]); labels[0] = String(repeating: family, count: 12)
            raw["unit"] = nil; raw["labels"] = labels
            do { _ = try OrbitChart.parse(raw); fatalError("A label of 84 code points (12 graphemes) was accepted; limits count code points like web and Android") } catch {}
        }
        print("CHART_DATA_CHECK success: chart types, number types, limits, missing values, provenance, and malformed payload rejection passed.")
    }
}

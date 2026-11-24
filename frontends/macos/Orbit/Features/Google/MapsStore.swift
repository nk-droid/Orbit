import OSLog
import Combine
import Foundation
import FirebaseAILogic
struct MapsTool {
    let model: GoogleModel
    static func load() throws -> MapsTool { MapsTool(model: try .bundled()) }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: model.mapsName, description: model.mapsDescription, parameters: [
            "operation": .enumeration(values: model.mapsOperations), "query": .string(), "origin": .string(), "destination": .string(), "stops": .array(items: .string()),
            "mode": .enumeration(values: model.mapsModes), "departAt": .string(), "arriveAt": .string(), "traffic": .boolean(), "details": .boolean(), "pageSize": .integer(),
            "nearMe": .boolean(), "kinds": .array(items: .enumeration(values: model.weatherKinds)), "place": .string(), "placeUrl": .string(),
        ], optionalParameters: Array(GoogleModel.mapsFields.dropFirst()))
    }
}
private final class MapsNetworkDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
}
/// The google_maps tool: Maps Experience agent tools through the Orbit backend. The API key never reaches the app.
@MainActor final class MapsStore: ObservableObject {
    let model: GoogleModel?
    private weak var account: AccountStore?
    private weak var cards: TaskCardStore?
    private var owner = ""
    private var disclosed = false
    private var links: Set<String> = []
    private let location = LocationHelper()
    private let network = URLSession(configuration: .ephemeral, delegate: MapsNetworkDelegate(), delegateQueue: nil)
    init() { model = try? .bundled() }
    func activate(_ account: AccountStore, cards: TaskCardStore) { self.account = account; self.cards = cards; owner = account.user?.id ?? ""; endSession() }
    /// A new voice session starts over: the spoken disclosure is due again and old links are forgotten.
    func endSession() { disclosed = false; links = []; location.forget() }
    func allowed(_ url: String) -> Bool { links.contains(url) }
    func locate() async -> LocationHelper.Result { await location.coarse() }
    private func request(_ body: [String: Any], retry: Bool = true) async throws -> (Int, [String: Any]) {
        guard let account, account.user?.id == owner, !owner.isEmpty, let config = Bundle.main.url(forResource: "Service", withExtension: "json"),
              let urls = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String], let base = urls[Platform.serviceKey], let url = URL(string: base + "/maps/tool") else { throw GoogleModel.failure("The Orbit account changed. Ask again after signing in.") }
        let token = try await account.validIDToken(forceRefresh: !retry)
        var request = URLRequest(url: url); request.httpMethod = "POST"; request.timeoutInterval = 45; request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization"); request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await network.data(for: request)
        guard let http = response as? HTTPURLResponse, data.count <= 600_000 else { throw GoogleModel.failure("Orbit returned an unreadable Maps response.") }
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        if http.statusCode == 401, retry, (json["detail"] as? [String: Any])?["code"] == nil { return try await self.request(body, retry: false) }
        return (http.statusCode, json)
    }
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            guard let model else { throw GoogleModel.failure("The Google settings are missing. Rebuild Orbit.") }
            try model.checkMapsArgs(args)
            let operation = args["operation"] as? String ?? ""
            if operation == "open" {
                guard let url = args["placeUrl"] as? String, model.mapsUrl(url) != nil, links.contains(url) else { return ["status": "error", "error": "That link did not come from a Maps result. Use the Open in Google Maps link on the card."] }
                return ["status": "requires_tap", "note": "The card has an Open in Google Maps link. The user taps it."]
            }
            let near = args["nearMe"] as? Bool == true
            var place: (Double, Double)?
            if near {
                switch await location.coarse() {
                case .ok(let lat, let lng): place = (lat, lng)
                case .unavailable(let message): return ["status": "needs_area", "error": message]
                }
            }
            var params = args.filter { !["operation", "nearMe", "placeUrl"].contains($0.key) }
            if near { params["near"] = true }
            var body: [String: Any] = ["operation": operation, "operationId": UUID().uuidString.lowercased(), "params": params]
            if let place { body["nearMe"] = ["lat": place.0, "lng": place.1] }
            let (status, json) = try await request(body)
            guard status == 200, let card = json["card"] as? [String: Any] else {
                let detail = json["detail"] as? [String: Any], code = detail?["code"] as? String
                // Status and error code only: no query, place or location reaches the log.
                Logger(subsystem: "com.orbit", category: "maps").error("Maps \(operation, privacy: .public) failed: HTTP \(status) \(code ?? "no code", privacy: .public)")
                return ["status": code == "needs_area" ? "needs_area" : "error", "code": code ?? "", "error": detail?["message"] as? String ?? (json["detail"] as? String) ?? "Google Maps could not answer that."]
            }
            for place in card["places"] as? [[String: Any]] ?? [] { for key in ["placeUrl", "directionsUrl", "reviewsUrl"] { if let link = place[key] as? String, model.mapsUrl(link) != nil { links.insert(link) } } }
            if let link = card["openUrl"] as? String, model.mapsUrl(link) != nil { links.insert(link) }
            let kind = card["kind"] as? String ?? "places"
            cards?.recordGoogle(kind: kind, title: kind == "route" ? "Route · \(card["duration"] as? String ?? "Google Maps")" : kind == "weather" ? "Weather" : "Places", data: card)
            let first = !disclosed; disclosed = true
            return model.mapsModelView(card, summary: json["summary"] as? String, first: first)
        } catch { return ["status": "error", "error": error.localizedDescription] }
    }
}

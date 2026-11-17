import Foundation

/// Shared by the Live tool and the narrowly scoped website-to-native handoff.
struct ChromeRequest {
    let action: String
    let mode: String
    let profile: String?
    let destination: String?
    static let actions = ["capabilities", "profiles", "open", "search", "new_tab", "new_window"]
    static let modes = ["current", "default", "profile", "guest"]
    static func failure(_ message: String) -> NSError { NSError(domain: "OrbitBrowser", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }

    init(_ args: [String: Any]) throws {
        guard Set(args.keys).isSubset(of: ["action", "mode", "profile", "url", "query"]), args.values.allSatisfy({ $0 is String }),
              let action = args["action"] as? String, Self.actions.contains(action) else { throw Self.failure("Unsupported Chrome arguments.") }
        self.action = action
        let profile = (args["profile"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
        self.profile = profile
        mode = args["mode"] as? String ?? (profile == nil ? "current" : "profile")
        guard Self.modes.contains(mode), mode == "profile" ? (profile?.isEmpty == false && profile!.count <= 120) : profile == nil else { throw Self.failure("Choose a profile name with mode=profile, or use current, default, or guest without a profile.") }
        let url = args["url"] as? String, query = args["query"] as? String
        if ["capabilities", "profiles"].contains(action) {
            guard url == nil, query == nil, profile == nil, mode == "current" else { throw Self.failure("Capability/profile queries take only action.") }
            destination = nil
        } else if action == "search" {
            let text = query?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            guard url == nil, !text.isEmpty, text.count <= 512 else { throw Self.failure("Use a search query of 1–512 characters without a URL.") }
            var components = URLComponents(string: "https://www.google.com/search")!
            components.queryItems = [URLQueryItem(name: "q", value: text)]
            destination = components.url!.absoluteString
        } else {
            guard query == nil else { throw Self.failure("Use action=search for a search query.") }
            if let url {
                guard !url.isEmpty, url.count <= 2048, !url.unicodeScalars.contains(where: { CharacterSet.whitespacesAndNewlines.contains($0) || CharacterSet.controlCharacters.contains($0) }), !url.contains("\\") else { throw Self.failure("Use a valid HTTP/HTTPS address.") }
                let candidate = url.contains("://") ? url : "https://" + url
                guard let parsed = URLComponents(string: candidate), ["http", "https"].contains(parsed.scheme?.lowercased() ?? ""),
                      let host = parsed.host, !host.isEmpty, parsed.user == nil, parsed.password == nil,
                      parsed.port == nil || (1...65535).contains(parsed.port!), let value = parsed.url else { throw Self.failure("Use an HTTP/HTTPS address without embedded credentials.") }
                destination = value.absoluteString
            } else { destination = ["new_tab", "new_window"].contains(action) ? "chrome://newtab/" : nil }
        }
    }
    static func fromHandoff(_ url: URL) throws -> ChromeRequest {
        guard url.absoluteString.count <= 12000, let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.scheme == "orbit-browser", parts.host == "chrome", parts.path.isEmpty || parts.path == "/", parts.user == nil, parts.password == nil, parts.port == nil, parts.fragment == nil,
              let items = parts.queryItems, items.count == 1, items[0].name == "request", let json = items[0].value,
              let data = json.data(using: .utf8), let args = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw failure("Invalid Orbit browser link.") }
        let request = try ChromeRequest(args)
        guard request.action != "capabilities" else { throw failure("Ask the Mac app to list local Chrome profiles.") }
        return request
    }
}

struct ChromeProfile: Equatable {
    let id: String
    let name: String
    static func read(_ data: Data) throws -> [ChromeProfile] {
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any], let profile = root["profile"] as? [String: Any], let cache = profile["info_cache"] as? [String: Any] else { return [] }
        return cache.compactMap { id, value in
            guard id == "Default" || id.range(of: #"^Profile [0-9]+$"#, options: .regularExpression) != nil, let item = value as? [String: Any], let name = item["name"] as? String else { return nil }
            return ChromeProfile(id: id, name: String(name.prefix(120)))
        }.sorted { $0.id < $1.id }
    }
    static func select(_ value: String, from profiles: [ChromeProfile]) throws -> ChromeProfile {
        if let exact = profiles.first(where: { $0.id == value }) { return exact }
        let matches = profiles.filter { $0.name.compare(value, options: [.caseInsensitive, .diacriticInsensitive]) == .orderedSame }
        guard matches.count == 1 else { throw ChromeRequest.failure(matches.isEmpty ? "That Chrome profile was not found. Ask to list Chrome profiles." : "Several Chrome profiles have that name. Choose an exact profile ID.") }
        return matches[0]
    }
}

struct ChromeTarget: Equatable { let mode: String; let profile: String? }
struct ChromeLaunchPlan {
    let target: ChromeTarget
    let arguments: [String]
    let label: String
    let requiresExistingProfile: Bool
    static func resolve(_ request: ChromeRequest, previous: ChromeTarget?, profiles: () throws -> [ChromeProfile]) throws -> ChromeLaunchPlan {
        let mode = request.mode == "current" ? previous?.mode ?? "default" : request.mode
        // Normal/Guest browsing must work when macOS denies access to Chrome's files.
        return try ChromeLaunchPlan(request, profiles: mode == "profile" ? profiles() : [], previous: previous)
    }
    init(_ request: ChromeRequest, profiles: [ChromeProfile], previous: ChromeTarget?) throws {
        var mode = request.mode, profile = request.profile
        if mode == "current", let previous { mode = previous.mode; profile = previous.profile }
        if mode == "current" { mode = "default" }
        requiresExistingProfile = mode == "profile"
        var args: [String] = []
        if mode == "guest" { target = ChromeTarget(mode: "guest", profile: nil); label = "Guest"; args.append("--guest") }
        else if mode == "profile" {
            let selected = try ChromeProfile.select(profile ?? "", from: profiles)
            target = ChromeTarget(mode: "profile", profile: selected.id)
            label = selected.name + " (" + selected.id + ")"
            args.append("--profile-directory=" + selected.id)
        } else {
            // Let Chrome select its normal profile; do not inspect protected Local State
            // or create a Default profile merely to open the browser.
            target = ChromeTarget(mode: "default", profile: nil); label = "normal Chrome profile (selected by Chrome)"
        }
        if request.action == "new_window" { args.append("--new-window") }
        if let destination = request.destination { args.append(destination) }
        arguments = args
    }
}

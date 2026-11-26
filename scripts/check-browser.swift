import Foundation

@main enum BrowserCheck {
    static func main() throws {
        let data = try Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/browser-requests.json"))
        let fixtures = try JSONSerialization.jsonObject(with: data) as! [String: [[String: Any]]]
        for args in fixtures["valid"]! + fixtures["desktopOnly"]! { _ = try ChromeRequest(args) }
        for args in fixtures["invalid"]! {
            do { _ = try ChromeRequest(args) } catch { continue }
            throw ChromeRequest.failure("Invalid browser request accepted.")
        }
        // R7: the shared web-address rules.
        for url in ["https:evil.com", "https:/evil.com", "https://.", "https://a..b", "https://%00.com", "https://exa mple.com", "https://example.com:0", "https://example.com:99999", "https://example.com:", "https://example.com/\u{202E}gpj", "https://exa\u{200B}mple.com", "https://example.com/a\nb", "ftp://example.com", "//example.com", "https://" + String(repeating: "a", count: 2100)] {
            do { _ = try ChromeRequest(["action": "open", "url": url]) } catch { continue }
            throw ChromeRequest.failure("shared URL rule accepted \(url)")
        }
        for url in ["HTTPS://EXAMPLE.COM", "https://exa_mple.com/x", "http://example.com:8080/a?b#c", "https://example.com:65535"] + ["example.com", "example.com:8080/x"] { _ = try ChromeRequest(["action": "open", "url": url]) }
        guard try ChromeRequest(["action": "open", "url": "example.com"]).destination == "https://example.com" else { throw ChromeRequest.failure("A bare host must get https://") }
        let profiles = [ChromeProfile(id: "Default", name: "Personal"), ChromeProfile(id: "Profile 1", name: "Work"), ChromeProfile(id: "Profile 2", name: "Work")]
        let metadata = Data(#"{"profile":{"info_cache":{"Default":{"name":"Personal","user_name":"must-not-be-returned@example.com"},"Profile 1":{"name":"Work"},"../escape":{"name":"Unsafe"}}}}"#.utf8)
        guard try ChromeProfile.read(metadata).count == 2 else { throw ChromeRequest.failure("Unsafe profile directory included.") }
        do { _ = try ChromeProfile.select("Work", from: profiles); throw ChromeRequest.failure("Ambiguous profile selected.") } catch let error as NSError where error.localizedDescription.contains("Several") {}
        do { _ = try ChromeProfile.select("missing", from: profiles); throw ChromeRequest.failure("Missing profile selected.") } catch let error as NSError where error.localizedDescription.contains("not found") {}
        let explicit = try ChromeLaunchPlan(ChromeRequest(["action": "new_tab", "profile": "Profile 1", "url": "https://example.com"]), profiles: profiles, previous: nil)
        guard explicit.arguments == ["--profile-directory=Profile 1", "https://example.com"] else { throw ChromeRequest.failure("Wrong explicit profile launch.") }
        let next = try ChromeLaunchPlan(ChromeRequest(["action": "new_tab"]), profiles: profiles, previous: explicit.target)
        guard next.target == explicit.target, !next.arguments.contains("--new-window") else { throw ChromeRequest.failure("A follow-up tab lost its selected profile.") }
        do { _ = try ChromeLaunchPlan(ChromeRequest(["action": "new_tab"]), profiles: [], previous: explicit.target); throw ChromeRequest.failure("Deleted selected profile silently fell back.") } catch let error as NSError where error.localizedDescription.contains("not found") {}
        let guest = try ChromeLaunchPlan(ChromeRequest(["action": "new_window", "mode": "guest"]), profiles: profiles, previous: explicit.target)
        let guestTab = try ChromeLaunchPlan(ChromeRequest(["action": "new_tab"]), profiles: profiles, previous: guest.target)
        guard guest.arguments.contains("--guest"), guest.arguments.contains("--new-window"), guestTab.arguments == ["--guest", "chrome://newtab/"] else { throw ChromeRequest.failure("Guest/new-window routing failed.") }
        let normal = try ChromeLaunchPlan(ChromeRequest(["action": "new_tab", "mode": "default"]), profiles: profiles, previous: guest.target)
        guard normal.arguments == ["chrome://newtab/"] && normal.target.mode == "default" else { throw ChromeRequest.failure("Normal tab inherited Guest mode.") }
        var reads = 0
        func deniedMetadata() throws -> [ChromeProfile] { reads += 1; throw CocoaError(.fileReadNoPermission) }
        for args in [["action": "open"], ["action": "new_tab", "mode": "default"], ["action": "new_tab", "mode": "guest"], ["action": "new_window", "mode": "guest"]] {
            _ = try ChromeLaunchPlan.resolve(ChromeRequest(args), previous: nil, profiles: deniedMetadata)
        }
        _ = try ChromeLaunchPlan.resolve(ChromeRequest(["action": "new_tab"]), previous: guest.target, profiles: deniedMetadata)
        guard reads == 0 else { throw ChromeRequest.failure("Normal or Guest browsing accessed protected Chrome metadata.") }
        do { _ = try ChromeLaunchPlan.resolve(ChromeRequest(["action": "new_tab"]), previous: explicit.target, profiles: deniedMetadata); throw ChromeRequest.failure("An inaccessible named profile silently fell back.") } catch is CocoaError {}
        guard reads == 1 else { throw ChromeRequest.failure("Named profile validation skipped its metadata permission.") }
        let encoded = String(data: try JSONSerialization.data(withJSONObject: ["action": "new_tab", "mode": "guest", "url": "https://example.com/?a=1&b=2"]), encoding: .utf8)!
        var link = URLComponents(string: "orbit-browser://chrome")!; link.queryItems = [URLQueryItem(name: "request", value: encoded)]
        guard try ChromeRequest.fromHandoff(link.url!).mode == "guest" else { throw ChromeRequest.failure("Handoff lost Guest mode.") }
        for raw in ["orbit-browser://other?request=x", "orbit-browser://chrome?request=x&request=y", "orbit-browser://chrome?request=x&extra=y", "orbit-browser://chrome/private?request=x"] {
            do { _ = try ChromeRequest.fromHandoff(URL(string: raw)!) } catch { continue }
            throw ChromeRequest.failure("Malformed handoff accepted.")
        }
        // navigate: Apple Events for the normal profile, the launch path for profile/Guest, and safe script text.
        for args in [["action": "navigate", "url": "https://www.amazon.in/s?k=iphone+18"], ["action": "navigate", "url": "example.com", "mode": "default"]] {
            let plan = try ChromeLaunchPlan.resolve(ChromeRequest(args), previous: nil, profiles: deniedMetadata)
            guard plan.navigatesCurrentTab, plan.arguments.last?.hasPrefix("https://") == true else { throw ChromeRequest.failure("navigate did not choose the current-tab path.") }
        }
        let guestNav = try ChromeLaunchPlan.resolve(ChromeRequest(["action": "navigate", "url": "https://example.com", "mode": "guest"]), previous: nil, profiles: deniedMetadata)
        let profileNav = try ChromeLaunchPlan(ChromeRequest(["action": "navigate", "url": "https://example.com", "profile": "Profile 1"]), profiles: profiles, previous: nil)
        let inheritedNav = try ChromeLaunchPlan(ChromeRequest(["action": "navigate", "url": "https://example.com"]), profiles: profiles, previous: explicit.target)
        let plainOpen = try ChromeLaunchPlan(ChromeRequest(["action": "open", "url": "https://example.com"]), profiles: profiles, previous: nil)
        guard !guestNav.navigatesCurrentTab, !profileNav.navigatesCurrentTab, !inheritedNav.navigatesCurrentTab, !plainOpen.navigatesCurrentTab,
              guestNav.arguments == ["--guest", "https://example.com"], profileNav.arguments == ["--profile-directory=Profile 1", "https://example.com"]
        else { throw ChromeRequest.failure("navigate chose Apple Events for a profile/Guest target, or open did.") }
        guard let source = ChromeNavigation.script(for: "https://example.com/a?b=1"), source.contains("set URL of active tab of front window to \"https://example.com/a?b=1\"") else { throw ChromeRequest.failure("navigate script wrong.") }
        guard ChromeNavigation.escape("a\"b\\c") == "a\\\"b\\\\c" else { throw ChromeRequest.failure("AppleScript escaping wrong.") }
        let hostile = "https://example.com/\" & (do shell script \"x\") & \"\\"
        guard let escaped = ChromeNavigation.script(for: hostile), escaped.contains(ChromeNavigation.escape(hostile)), !escaped.contains("/\" & (do shell") else { throw ChromeRequest.failure("A quote or backslash could break out of the script literal.") }
        for bad in ["javascript:alert(1)", "https://example.com/\nx", "file:///etc/passwd"] where ChromeNavigation.script(for: bad) != nil { throw ChromeRequest.failure("Script built for \(bad).") }
        // Validation may accept a quote or backslash (URLs can contain them); then the script literal must stay closed.
        for url in [hostile, "https://example.com/a\\b", "https://example.com/a\"b"] {
            guard let destination = try? ChromeRequest(["action": "navigate", "url": url]).destination else { continue }
            guard let text = ChromeNavigation.script(for: destination), text.contains("to \"" + ChromeNavigation.escape(destination) + "\"\n"), !destination.contains("\"") || !text.contains("to \"" + destination + "\"\n") else { throw ChromeRequest.failure("Unsafe script for \(url)") }
        }
        guard (try? ChromeRequest(["action": "navigate", "url": hostile])) == nil else { throw ChromeRequest.failure("Validation accepted a spaced injection URL.") }
        print("ORBIT_BROWSER_CHECK success: shared safety vectors, exact/ambiguous profile selection, tab/window routing, Guest retention, explicit normal reset, and handoff validation passed.")
    }
}

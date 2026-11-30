import Combine
import SwiftUI

/// GitHub cards (spec §9). Labels come from shared/config/github-intents.json so web, Android and macOS show the same words in the same order.
private let githubModel = try? GitHubModel.bundled()
private func L(_ key: String) -> String { githubModel?.label(key) ?? key }
private func githubBadge(_ text: String) -> some View {
    OrbitBadge(text: text, tone: OrbitGlassDesign.color("muted"))
}
/// Open in GitHub: only for URLs that pass `safeGitHubURL`.
private struct OpenInGitHubButton: View {
    let url: Any?
    let stopVoice: () -> Void
    var title: String? = nil
    var body: some View {
        if let safe = githubModel?.safeGitHubURL(url) {
            OrbitButton((title ?? L("openInGithub")) + " ↗") { stopVoice(); Platform.open(safe) }.orbitQuiet().controlSize(.small)
        }
    }
}
@MainActor private final class GitHubAccountsFormState: ObservableObject {
    @Published var labels: [String: String] = [:]
    @Published var readOnly = false
}
struct GitHubAccountsCardView: View {
    @ObservedObject var store: GitHubStore
    let stopVoice: () -> Void
    @StateObject private var form = GitHubAccountsFormState()
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(store.status["message"] as? String ?? "Loading GitHub connection status…").font(OrbitTypography.body(13))
            if let notice = store.disclosure, notice["accepted"] as? Bool != true, store.configured {
                VStack(alignment: .leading, spacing: 8) {
                    Text(notice["title"] as? String ?? "").font(OrbitTypography.body(13)).fontWeight(.medium)
                    Text(notice["text"] as? String ?? "").font(OrbitTypography.body(12))
                    OrbitButton(notice["accept"] as? String ?? "I understand") { store.acceptDisclosure() }.orbitPrimary().controlSize(.small).disabled(store.busy)
                }.orbitInset(tone: OrbitGlassDesign.color("accent"))
            }
            Text(L("intro")).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
            ForEach(store.connections.compactMap { $0["id"] as? String }, id: \.self) { id in
                if let row = store.connections.first(where: { $0["id"] as? String == id }) { account(row, id) }
            }
            VStack(alignment: .leading, spacing: 12) {
            OrbitToggle(L("readOnly"), isOn: $form.readOnly)
            OrbitFlow {
                OrbitButton(L("connect")) { store.connect(readOnly: form.readOnly) }.orbitPrimary().disabled(!store.configured || store.busy || store.disclosure?["accepted"] as? Bool == false)
            }.controlSize(.small)
            }.orbitInset()
            if let url = store.authorizationURL {
                OrbitButton(L("continue")) { stopVoice(); Platform.open(url) }.orbitPrimary()
                Text(L("continueHint")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
        }
        // Status refreshes when the card appears and when the app returns to the foreground; there is no Refresh button.
        .task { await store.refresh(show: false) }
    }
    private func installationsLine(_ items: [[String: Any]]) -> String {
        if items.isEmpty { return L("noInstallations") }
        return L("installations") + ": " + items.map { "\($0["account"] as? String ?? "") (\($0["repositorySelection"] as? String == "all" ? "all repositories" : "selected repositories"))" }.joined(separator: ", ")
    }
    private func account(_ row: [String: Any], _ id: String) -> some View {
        let connected = row["status"] as? String == "connected"
        let current = form.labels[id] ?? row["label"] as? String ?? ""
        return VStack(alignment: .leading, spacing: 11) {
            Toggle(isOn: Binding(get: { store.selected == id }, set: { if $0 { store.select(id) } })) { Text(row["label"] as? String ?? "GitHub").font(OrbitTypography.title(14)) }.disabled(!connected)
            Text("@" + (row["login"] as? String ?? "")).font(OrbitTypography.body(12)).textSelection(.enabled)
            if row["status"] as? String == "reconnect_required" { Text(L("reconnectNote")).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            if let items = row["installations"] as? [[String: Any]] { Text(installationsLine(items)).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            DisclosureGroup("Manage") {
                VStack(alignment: .leading, spacing: 11) {
                    OrbitToggle(L("readOnly"), isOn: Binding(get: { row["readOnly"] as? Bool == true }, set: { store.setReadOnly(id, $0) })).disabled(store.busy)
                    HStack {
                        TextField(L("labelPlaceholder"), text: Binding(get: { current }, set: { form.labels[id] = String($0.prefix(80)) }))
                        OrbitButton(L("saveLabel")) { store.rename(id, label: current) }.disabled(store.busy || current.trimmingCharacters(in: .whitespaces).isEmpty)
                    }.controlSize(.small)
                    OrbitFlow {
                        OrbitButton(L("reconnect")) { store.connect(connectionId: id) }.disabled(store.busy)
                        OpenInGitHubButton(url: store.status["installUrl"], stopVoice: stopVoice, title: L("installMore"))
                        Spacer(minLength: 0)
                        OrbitButton(L("disconnect")) { store.disconnect(id) }.orbitDestructive().disabled(store.busy)
                    }.controlSize(.small)
                }.padding(.top, 8)
            }.font(OrbitTypography.body(12))
        }.orbitInset(tone: store.selected == id ? OrbitGlassDesign.color("accent") : nil)
    }
}
@MainActor private final class GitHubTypedState: ObservableObject { @Published var typed = "" }
struct GitHubReviewCardView: View {
    let row: [String: Any]
    @ObservedObject var store: GitHubStore
    let stopVoice: () -> Void
    @StateObject private var form = GitHubTypedState()
    var body: some View {
        let preview = row["preview"] as? [String: Any] ?? [:]
        let status = row["status"] as? String ?? ""
        let tier = row["tier"] as? String ?? ""
        let confirmation = row["confirmationText"] as? String ?? ""
        let typedRequired = row["requiresTypedConfirmation"] as? Bool == true
        let ready = GitHubModel.typedConfirmationMatches(row, typed: form.typed)
        let repo = (preview["repo"] as? String) ?? (row["repo"] as? String) ?? "GitHub"
        VStack(alignment: .leading, spacing: 10) {
            Text(GitHubModel.reviewSource(row)).font(OrbitTypography.mono(9)).foregroundStyle(OrbitGlassDesign.color("muted"))
            HStack(spacing: 6) { Text(repo).font(OrbitTypography.body(13)).fontWeight(.semibold); githubBadge(githubModel?.visibilityLabel(preview["visibility"] as? String) ?? "") }
            HStack(spacing: 6) {
                Text(preview["summary"] as? String ?? "").font(OrbitTypography.body(13)).fontWeight(.semibold)
                githubBadge(githubModel?.tierLabel(tier) ?? tier); githubBadge(githubModel?.statusLabel(status) ?? status)
            }
            if let target = preview["target"] as? [String: Any] {
                VStack(alignment: .leading, spacing: 2) {
                    Text("#\((target["number"] as? NSNumber)?.intValue ?? 0) \(target["title"] as? String ?? ""), \(target["state"] as? String ?? "")").font(OrbitTypography.body(12))
                    OpenInGitHubButton(url: target["url"], stopVoice: stopVoice)
                }
            }
            if let pull = preview["pull"] as? [String: Any] {
                VStack(alignment: .leading, spacing: 2) {
                    Text("#\((pull["number"] as? NSNumber)?.intValue ?? 0) \(pull["title"] as? String ?? ""), \(GitHubModel.pullLine(pull))").font(OrbitTypography.body(12))
                    Text(githubModel?.checksLine(pull["checks"] as? [String: Any]) ?? "").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                    OpenInGitHubButton(url: pull["url"], stopVoice: stopVoice)
                }
            }
            ForEach(preview["warnings"] as? [String] ?? [], id: \.self) { Text($0).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            if let body = preview["body"] as? String, !body.isEmpty { DocOrText(doc: preview["bodyDoc"], text: body, open: { stopVoice(); RichOpen.standard($0) }) }
            if let diff = preview["diff"] as? String, !diff.isEmpty {
                DisclosureGroup(L("diff"), isExpanded: .constant(true)) { CodeBlockView(text: diff, language: "diff") }.font(OrbitTypography.body(12))
            }
            if status == "pending" {
                Text(L("pendingNote") + expiry).font(OrbitTypography.body(12))
                if !typedRequired { VoiceHint() }
                if typedRequired {
                    Text(githubModel?.typedPrompt(confirmation) ?? confirmation).font(OrbitTypography.body(12))
                    VoiceHint(text: "Or type the name in the message box. A no still works by voice.")
                    TextField(githubModel?.typedPrompt(confirmation) ?? "", text: $form.typed).autocorrectionDisabled()
                }
                OrbitFlow {
                    OrbitButton(L("approve")) { store.approve(row, typed: form.typed) }.orbitPrimary().disabled(store.busy || !ready)
                    OrbitButton(L("reject")) { store.cancel(row) }.disabled(store.busy)
                }.controlSize(.small)
            }
            if status == "unknown" {
                Text(L("unknownNote")).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert"))
                OrbitButton(L("checkGithub")) { store.check(row) }.controlSize(.small).disabled(store.busy)
            }
            if let result = row["result"] as? [String: Any] { OpenInGitHubButton(url: result["url"], stopVoice: stopVoice) }
            // The raw arguments and the raw result share one collapsed disclosure; the approve controls stay visible.
            DisclosureGroup("Details") {
                VStack(alignment: .leading, spacing: 8) {
                    Text(L("exactArguments")).font(OrbitTypography.body(12)).fontWeight(.medium)
                    JSONCodeView(text: workspaceJSON(row["arguments"] as? [String: Any] ?? [:]))
                    if let result = row["result"], !(result is NSNull) {
                        Text(L("result")).font(OrbitTypography.body(12)).fontWeight(.medium)
                        JSONCodeView(text: workspaceJSON(result))
                    }
                }.padding(.top, 8)
            }.font(OrbitTypography.body(12))
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
    }
    private var expiry: String {
        guard let seconds = (row["expiresAt"] as? NSNumber)?.doubleValue else { return "" }
        return " Review expires " + Date(timeIntervalSince1970: seconds).formatted(date: .omitted, time: .standard) + "."
    }
}
struct GitHubListCardView: View {
    let data: [String: Any]
    let stopVoice: () -> Void
    var body: some View {
        let items = data["items"] as? [[String: Any]] ?? []
        VStack(alignment: .leading, spacing: 6) {
            if items.isEmpty { Text("Nothing found.").font(OrbitTypography.body(13)) }
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                OrbitListRow(title: item["title"] as? String ?? "Untitled", detail: meta(item), open: githubModel?.safeGitHubURL(item["url"]).map { url in { stopVoice(); Platform.open(url) } })
            }
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
    }
    private func meta(_ item: [String: Any]) -> String {
        var parts: [String] = []
        if let repo = item["repo"] as? String, !repo.isEmpty, repo != item["title"] as? String { parts.append(repo) }  // a repository result's title is already its name
        if let number = (item["number"] as? NSNumber)?.intValue, number != 0 { parts.append("#\(number)") }
        if let state = item["state"] as? String, !state.isEmpty { parts.append(state) }
        if let author = item["author"] as? String, !author.isEmpty { parts.append("@" + author) }
        return parts.joined(separator: ", ")
    }
}
struct GitHubItemCardView: View {
    let data: [String: Any]
    let stopVoice: () -> Void
    var body: some View {
        let comments = data["comments"] as? [[String: Any]] ?? []
        let labels = data["labels"] as? [String] ?? []
        let reviews = data["reviews"] as? [[String: Any]] ?? []
        let runs = data["runs"] as? [[String: Any]]
        let head = [data["repo"] as? String, data["state"] as? String, (data["author"] as? String).flatMap { $0.isEmpty ? nil : "@" + $0 }, data["visibility"] is String ? githubModel?.visibilityLabel(data["visibility"] as? String) : nil]
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ")
        VStack(alignment: .leading, spacing: 10) {
            if !head.isEmpty { Text(head).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if data["itemKind"] as? String == "pr" {
                Text("\(data["head"] as? String ?? "") → \(data["base"] as? String ?? ""), \((data["mergeableState"] as? String).map { $0 + ", " } ?? "")" + (githubModel?.checksLine(data["checks"] as? [String: Any]) ?? "")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            }
            if !labels.isEmpty { Text(labels.joined(separator: ", ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if let body = data["body"] as? String, !body.isEmpty { DocOrText(doc: data["bodyDoc"], text: body, open: { stopVoice(); RichOpen.standard($0) }) }
            if !reviews.isEmpty { Text("Reviews: " + reviews.map { "@\($0["author"] as? String ?? "") \(($0["state"] as? String ?? "").lowercased())" }.joined(separator: ", ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if let runs {
                ForEach(Array(runs.enumerated()), id: \.offset) { _, run in
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(run["name"] as? String ?? ""), \((run["conclusion"] as? String) ?? (run["status"] as? String) ?? ""), \(run["branch"] as? String ?? "")").font(OrbitTypography.body(12))
                        OpenInGitHubButton(url: run["url"], stopVoice: stopVoice)
                    }
                }
            }
            ForEach(Array(comments.enumerated()), id: \.offset) { _, comment in
                VStack(alignment: .leading, spacing: 3) {
                    Text("@\(comment["author"] as? String ?? "")").font(OrbitTypography.body(11).weight(.semibold)).foregroundStyle(OrbitGlassDesign.color("muted"))
                    DocOrText(doc: comment["doc"], text: comment["body"] as? String, open: { stopVoice(); RichOpen.standard($0) }, fallback: OrbitTypography.body(12))
                }
            }
            if let extra = data["extra"] as? String, !extra.isEmpty { CodeBlockView(text: extra, language: data["extraLanguage"] as? String ?? "diff") }
            OpenInGitHubButton(url: data["url"], stopVoice: stopVoice)
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
    }
}
struct GitHubCodeCardView: View {
    let data: [String: Any]
    let stopVoice: () -> Void
    var body: some View {
        let head = ([data["repo"], data["path"], data["ref"]] as [Any?]).compactMap { $0 as? String }.filter { !$0.isEmpty }.joined(separator: ", ") + (data["truncated"] as? Bool == true ? ", clipped" : "")
        VStack(alignment: .leading, spacing: 10) {
            Text(head).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            if data["doc"] is [String: Any] { DocOrText(doc: data["doc"], text: nil, open: { stopVoice(); RichOpen.standard($0) }, moreHint: L("openInGithub")) }
            else { CodeBlockView(text: data["text"] as? String ?? "", language: data["language"] as? String, lines: data["codeKind"] as? String == "file") }
            OpenInGitHubButton(url: data["url"], stopVoice: stopVoice)
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
    }
}

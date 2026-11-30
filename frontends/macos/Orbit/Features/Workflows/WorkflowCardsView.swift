import Combine
import SwiftUI

/// Local form state (this toolchain builds without the SwiftUI @State macro plugin).
@MainActor private final class WorkflowFormState: ObservableObject { @Published var values: [String: String] = [:]; @Published var picked: Set<Int> = [] }

/// Review a draft: every capability, site and approval mark is listed before Save. Only this card can save.
struct WorkflowDraftCardView: View {
    @ObservedObject var store: WorkflowStore
    let draftId: String
    @StateObject private var form = WorkflowFormState()
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let draft = store.drafts[draftId], let definition = draft["definition"] as? [String: Any] { content(draft, definition) }
            else if let name = store.saved[draftId] { Text("Saved. Say “run \(name)” to use it.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            else { Text("This draft is no longer open.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
        }
    }
    @ViewBuilder private func content(_ draft: [String: Any], _ definition: [String: Any]) -> some View {
        let scope = definition["scope"] as? [String: Any] ?? [:]
        let capabilities = scope["capabilities"] as? [String] ?? [], sites = scope["sites"] as? [String] ?? [], connections = scope["connections"] as? [String] ?? []
        let effects = Dictionary((draft["effects"] as? [[String: Any]] ?? []).compactMap { row in (row["id"] as? String).map { ($0, row["effect"] as? String ?? "") } }, uniquingKeysWith: { a, _ in a })
        let privateSet = Dictionary((draft["private"] as? [[String: Any]] ?? []).compactMap { row in (row["name"] as? String).map { ($0, row["set"] as? Bool == true) } }, uniquingKeysWith: { a, _ in a })
        let errors = draft["errors"] as? [String] ?? []
        Text("Uses \(capabilities.isEmpty ? "nothing yet" : capabilities.joined(separator: ", "))" + (sites.isEmpty ? "" : ", sites: \(sites.joined(separator: ", "))") + (connections.isEmpty ? "" : ", Google accounts: \(connections.count)")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        let steps = WorkflowModel.steps(definition["steps"])
        WorkflowNameSuggestionView(steps: steps.map { WorkflowModel.describeStep($0) }, busy: store.busy) { name, description in store.editDraft(draftId, [["op": "set_meta", "name": name, "description": description]]) }
        ForEach(steps.indices, id: \.self) { index in
            let step = steps[index], id = step["id"] as? String ?? "", effect = effects[id]
            HStack {
                Text(WorkflowModel.describeStep(step) + (effect.map { ", " + (store.model?.effectLabels[$0] ?? $0) } ?? "")).font(OrbitTypography.body(12)).foregroundStyle(effect == "consequential" ? OrbitGlassDesign.color("warm") : .primary).textSelection(.enabled)
                Spacer()
                if effect == "consequential", step["kind"] as? String == "step" { OrbitButton("Don’t ask each time") { store.editDraft(draftId, [["op": "unmark_consequential", "stepId": id]]) }.controlSize(.small).disabled(store.busy) }
            }
        }
        let parameters = definition["parameters"] as? [[String: Any]] ?? []
        ForEach(parameters.indices, id: \.self) { index in
            let param = parameters[index], name = param["name"] as? String ?? "", label = param["label"] as? String ?? name, isPrivate = param["kind"] as? String == "private"
            Text("\(label), " + (isPrivate ? (privateSet[name] == true ? "private, saved encrypted" : "private, asked each run") : param["type"] as? String == "document" ? (param["default"] != nil ? "stored file chosen" : "choose a file on the web app") : (param["default"] as? String).flatMap { $0.isEmpty ? nil : "default “\($0)”" } ?? "asked each run")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            if isPrivate {
                HStack {
                    SecureField("Private value for \(label)", text: Binding(get: { form.values[name] ?? "" }, set: { form.values[name] = $0 }))
                    OrbitButton("Keep") { store.editDraft(draftId, [["op": "set_private_value", "param": name, "value": form.values[name] ?? ""]]); form.values[name] = nil }.disabled(store.busy || (form.values[name] ?? "").isEmpty)
                }
            }
        }
        if draft["privateStorage"] as? Bool == false, !privateSet.isEmpty { Text("This Orbit server has no data key, so private values are asked for on every run and never stored.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
        ForEach(errors.indices, id: \.self) { Text(errors[$0]).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
        if errors.isEmpty { VoiceHint() }
        OrbitFlow {
            OrbitButton("Save workflow") { store.saveDraft(draftId) }.orbitPrimary().disabled(store.busy || !errors.isEmpty)
            OrbitButton("Discard") { store.discardDraft(draftId) }.disabled(store.busy)
        }.controlSize(.small)
    }
}

struct WorkflowRunCardView: View {
    @ObservedObject var store: WorkflowStore
    let runId: String
    @StateObject private var form = WorkflowFormState()
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let run = store.runs[runId] { content(run) } else { Text("This run isn’t loaded.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
        }
    }
    @ViewBuilder private func content(_ run: [String: Any]) -> some View {
        let status = run["status"] as? String ?? "", waiting = run["waiting"] as? [String: Any]
        Text("\(store.model?.label(status) ?? status), version \(run["version"] ?? "")" + ((run["reason"] as? String).map { ", " + $0 } ?? "")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        if let rows = run["private"] as? [[String: Any]], !rows.isEmpty { Text("Private values: " + rows.map { "\($0["label"] ?? "") \($0["set"] as? Bool == true ? "✓" : "—")" }.joined(separator: ", ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
        if status == "paused" { OrbitButton("Continue") { store.resume(runId) }.orbitPrimary().controlSize(.small).disabled(store.busy) }
        else if let waiting { waitingView(waiting) }
        if let steps = run["steps"] as? [[String: Any]], !steps.isEmpty { Text("Steps: " + steps.map { "\($0["path"] ?? "") \($0["status"] ?? "")" }.joined(separator: ", ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
        if !["completed", "failed", "cancelled"].contains(status) {
            OrbitFlow {
                if (waiting?["path"] as? String ?? "").contains("[") { OrbitButton("Skip this item") { store.skipItem(runId) } }
                OrbitButton("Cancel run") { store.cancel(runId) }
            }.controlSize(.small).disabled(store.busy)
        }
    }
    @ViewBuilder private func waitingView(_ waiting: [String: Any]) -> some View {
        let status = waiting["status"] as? String, reason = waiting["reason"] as? String
        if status == "waiting_assistant" { Text("Orbit is working on: \(waiting["instruction"] as? String ?? "")").font(OrbitTypography.body(12)) }
        else if status == "waiting_device" { Text("Waiting for this \(Platform.deviceNoun) to open Chrome.").font(OrbitTypography.body(12)) }
        else if status == "waiting_approval" {
            if let review = store.reviews[runId] {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(review.actions.indices, id: \.self) { index in
                        let action = review.actions[index]
                        Text(BrowserSessionModel.describe(action) + ", on \(action["origin"] as? String ?? action["url"] as? String ?? "")").font(OrbitTypography.title(12)).textSelection(.enabled)
                    }
                    OrbitFlow {
                        OrbitButton(review.batch != nil ? "Approve all" : "Approve") { store.approve(runId) }.orbitPrimary().tint(OrbitGlassDesign.color("warm"))
                        OrbitButton("Reject") { store.reject(runId) }
                    }.controlSize(.small).disabled(store.busy)
                }.padding(10).overlay(RoundedRectangle(cornerRadius: 4).stroke(OrbitGlassDesign.color("warm").opacity(0.55), lineWidth: 1)).accessibilityElement(children: .contain).accessibilityLabel("Workflow step awaiting approval")
            } else { Text("Loading what needs your approval…").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
        } else if reason == "values" || reason == "ask" {
            let fields: [[String: Any]] = reason == "values" ? waiting["missing"] as? [[String: Any]] ?? [] : [["name": waiting["param"] ?? "", "label": waiting["label"] ?? "", "kind": waiting["paramKind"] ?? "", "type": waiting["paramType"] ?? ""]]
            ForEach(fields.indices, id: \.self) { index in
                let field = fields[index], name = field["name"] as? String ?? "", label = field["label"] as? String ?? name
                if field["kind"] as? String == "private" { SecureField("\(label) (private)", text: Binding(get: { form.values[name] ?? "" }, set: { form.values[name] = $0 })) }
                else { TextField(label, text: Binding(get: { form.values[name] ?? "" }, set: { form.values[name] = $0 })) }
            }
            OrbitButton("Continue") { store.values(runId, form.values); form.values = [:] }.controlSize(.small).disabled(store.busy || fields.contains { (form.values[$0["name"] as? String ?? ""] ?? "").isEmpty })
        } else if reason == "choose" {
            let items = waiting["items"] as? [[String: Any]] ?? [], handled = waiting["handled"] as? [String: Any] ?? [:]
            Text(waiting["title"] as? String ?? "Choose").font(OrbitTypography.title(12))
            ForEach(items.indices, id: \.self) { index in
                let item = items[index], label = item["title"] as? String ?? item["name"] as? String ?? item["url"] as? String ?? "\(item.values.first ?? "")"
                Toggle(isOn: Binding(get: { form.picked.contains(index) }, set: { if $0 { form.picked.insert(index) } else { form.picked.remove(index) } })) {
                    Text(label + (handled["\(index)"] != nil ? ", already handled" : "")).font(OrbitTypography.body(12))
                }.disabled(handled["\(index)"] != nil)
            }
            let min = waiting["min"] as? Int ?? 0, max = waiting["max"] as? Int ?? items.count
            OrbitButton("Continue with \(form.picked.count)") { store.choose(runId, waiting["path"] as? String ?? "", form.picked.sorted()); form.picked = [] }.controlSize(.small).disabled(store.busy || form.picked.count < min || form.picked.count > max)
        } else if reason == "needs_guidance" {
            Text(verbatim: "Orbit couldn’t find exactly one \(waiting["role"] as? String ?? "") named “\(waiting["name"] as? String ?? "")” (\((waiting["candidates"] as? NSNumber)?.intValue ?? 0) found). Tell Orbit which one to use, or skip.").font(OrbitTypography.body(12))
        }
    }
}

struct WorkflowListCardView: View {
    @ObservedObject var store: WorkflowStore
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if store.workflows.isEmpty { Text("No saved workflows yet. Do a task once, then ask Orbit to save it as a workflow.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            ForEach(store.workflows.indices, id: \.self) { index in
                let row = store.workflows[index]
                HStack {
                    Text("\(row["name"] as? String ?? ""), v\(row["version"] ?? "")" + ((row["lastRun"] as? [String: Any]).map { ", last run " + (store.model?.label($0["status"] as? String) ?? "") } ?? "")).font(OrbitTypography.body(12))
                    Spacer()
                    OrbitButton("Run") { if let id = row["id"] as? String { store.run(id) } }.orbitPrimary().controlSize(.small).disabled(store.busy)
                }
            }
            if !store.documents.isEmpty { Text("Stored files: " + store.documents.compactMap { $0["name"] as? String }.joined(separator: ", ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
        }
    }
}

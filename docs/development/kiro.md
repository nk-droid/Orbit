# Develop Orbit with Kiro

1. [Documentation index](../README.md)
2. [Application setup](../getting-started/running.md)
3. [Kiro and Firebase overview](../implementation.md)

Kiro is Orbit's development environment. Its repository configuration gives the coding agent product/architecture context, feature requirements, implementation tasks, tool access and automatic check commands. The installed Orbit apps do not depend on Kiro or the developer's CLI login.

## 1. Prepare the workspace

1. Install and sign in to [Kiro](https://kiro.dev/downloads/), then open the **repository's `orbit` folder** as the workspace. The visible root should contain `.kiro`, `backend`, `frontends`, `shared` and `scripts`.
2. Install the [application prerequisites](../getting-started/running.md#before-you-start). At minimum, the development agent needs Git, Python, Node/npm, the web dependencies and the backend virtual environment.
3. From the workspace terminal, install dependencies if needed:

   ```sh
   cd backend
   uv sync --extra dev
   cd ../frontends/web
   npm ci
   cd ../..
   ```

4. For Firebase inspection, sign the Firebase CLI into your own developer account with `npx -y firebase-tools@latest login`, and complete the [project mapping](../getting-started/firebase.md). The Firebase MCP server uses this CLI login.
5. Start backend/web only when working on application flows that need them. They are not required just to read specifications or edit documentation.

Kiro must see the same `python3`, `npx`, `uv`, Swift and Android tools as your terminal. If you install tools or change PATH after opening the editor, reopen the integrated terminal or editor before diagnosing missing commands.

## 2. Understand the repository artifacts

| Directory | Contents | How it is used |
| --- | --- | --- |
| [`.kiro/steering/`](../../.kiro/steering/) | Five persistent context documents | Product scope, stack, structure, cross-platform contracts and inference/privacy rules |
| [`.kiro/specs/`](../../.kiro/specs/) | Thirteen feature directories, each with requirements/design/tasks | Acceptance criteria, implementation decisions, dependencies and outstanding work |
| [`.kiro/hooks/`](../../.kiro/hooks/) | Four JSON event hooks | Invoke targeted checks, full affected-suite checks, privacy checks and schema parity |
| [`.kiro/settings/mcp.json`](../../.kiro/settings/mcp.json) | Workspace MCP definitions | Firebase, Orbit diagnostics and developer Playwright tools |
| [`.kiro/skills/`](../../.kiro/skills/) | Firebase AI Logic, Auth and basic setup skills | Platform/API guidance available to the agent when relevant |
| [`shared/`](../../shared/) | Configuration, schemas and fixtures | Concrete product contracts consumed by backend/client implementations |

Official references: [Kiro specs](https://kiro.dev/docs/specs/), [steering](https://kiro.dev/docs/steering/), [hooks](https://kiro.dev/docs/hooks/), [MCP](https://kiro.dev/docs/mcp/).

## 3. Load and use steering

The steering files use `inclusion: always`, so they provide persistent context in this workspace. Inspect them before a feature change:

| File | Decisions it constrains |
| --- | --- |
| [`product.md`](../../.kiro/steering/product.md) | Implemented features, platform gaps, remaining work and truthful action results |
| [`tech.md`](../../.kiro/steering/tech.md) | Dependencies, launch/test commands, Firebase usage and fixture regeneration |
| [`structure.md`](../../.kiro/steering/structure.md) | Code locations, platform sharing and documentation layout |
| [`cross-platform-contracts.md`](../../.kiro/steering/cross-platform-contracts.md) | Matching declarations, reviewed actions, idempotency, retries and shared replays |
| [`hybrid-inference.md`](../../.kiro/steering/hybrid-inference.md) | Local-only/cloud-allowed data, model failure behavior and source checks |

For example, changing a memory-learning prompt affects the shared task/configuration and three frontend implementations. Changing a screen adapter must preserve local-only inference. Implementing a model tool does not authorize adding an approval operation. Steering makes those constraints available alongside the task, rather than relying on the agent to infer them from one client.

Ask Kiro to identify the applicable steering/spec and source files before implementation. A useful request is:

> Read the hybrid-inference requirements, design and tasks, plus the inference and cross-platform steering. Explain which task covers the requested behavior and which client implementations and fixtures it affects. Then make the scoped change and report the checks and remaining device acceptance.

## 4. Work from a specification

Every feature directory has:

- **`requirements.md`:** numbered user-facing criteria and boundary cases.
- **`design.md`:** architecture, models, runtime decisions and constraints.
- **`tasks.md`:** implementation/acceptance checklist with dependencies and requirement references.

The specification sets cover browser automation, card controls, card layout, memory, task continuation, GitHub, Google Workspace/Maps, hybrid inference, Notion, parallel tools, rich text, saved workflows and planned Slack. A specification directory is not proof that its feature is implemented; read status and task checkboxes. Slack has no runtime integration, and several implemented features still have unchecked hardware/provider acceptance.

For a scoped task:

1. Read the requirements and design referenced by its checklist item.
2. Identify shared configuration/schema/fixture changes before touching a client.
3. Implement backend rules where applicable, then matching TypeScript, Kotlin and shared Swift behavior. iOS/macOS share source; platform adapters still need their own build/runtime checks.
4. Update meaningful contract/behavior checks and regenerate fixtures only when the intended contract changes. Do not edit expected values merely to silence a failure.
5. Update the feature/setup documentation with the supported behavior and any explicit platform gap.
6. Run the applicable checks and inspect evidence. Mark implementation complete only when code/checks support it; keep physical-device or real-provider acceptance open until performed.

For the hybrid runner, the task must preserve fallback-off refusal, task budgets, source labels and the screen boundary. Unit tests can establish routing with controlled inputs; real Nano/hardware acceptance needs a separate recorded run.

## 5. Connect the MCP servers

Kiro loads workspace definitions from `.kiro/settings/mcp.json`. Use Kiro's MCP server/status view to check startup and inspect the available tool lists. If it does not load the servers, reload/reconnect them after confirming the workspace root and executable PATH.

| Server | Configured process | Prerequisites and purpose |
| --- | --- | --- |
| `firebase` | `npx -y firebase-tools@15.37.0 mcp --only auth,developerknowledge` | Node/npm, network for first package load, Firebase CLI login/project access. Inspect project/apps/config and search official developer knowledge |
| `orbit-diagnostics` | `python3 scripts/orbit_diagnostics_mcp.py` | Repository-root working directory and backend dependencies. Read local readiness/capability checks and regression evidence |
| `playwright` | `npx -y @playwright/mcp@latest` | Node/npm and the browser/runtime prerequisites reported by that server. Test web application behavior through developer browser tools |

The Firebase MCP pin is part of the repository's development setup. The setup guide uses `firebase-tools@latest` for ordinary CLI configuration; changing the MCP pin is a deliberate repository change.

Only the listed Firebase read/documentation tools are auto-approved in this workspace. Write tools still require the applicable user request/approval. An `autoApprove` entry is permission configuration, not evidence that the tool ran. Never copy an Orbit user's provider tokens into the agent configuration.

The developer Playwright server is separate from the runtime Orbit browser. The runtime backend starts pinned `@playwright/mcp@0.0.86` sessions for users. Developer browser credentials and sessions do not become the user's application browser session. See [MCP roles](../architecture/mcp.md).

### Read-only diagnostics

The diagnostics server exposes:

| Tool | Parameters | Result |
| --- | --- | --- |
| `check_demo_readiness` | `client: web, android, macos, all` | Local prerequisites, blockers and check-specific fixes |
| `get_client_capabilities` | Same client values | Declared tools, feature requirements and observed readiness |
| `get_verification_report` | `kind: full, privacy` | Last report, check kinds/skips and staleness information |

The server's client enum does not include iOS. Use the `ios` regression suite and [iOS guide](../platforms/ios/README.md) for that target. Capability checks cannot observe every OS grant, real model download or remote token's validity; an unknown/unverified result requires the stated manual check. Compare feature summaries against current source and feature documentation rather than treating a prerequisite probe as end-to-end acceptance.

The same information is accessible without an MCP client:

```sh
python3 scripts/orbit_diagnostics_mcp.py --check web
python3 scripts/orbit_diagnostics_mcp.py --capabilities android
python3 scripts/orbit_diagnostics_mcp.py --report full
```

A readiness call runs local checks at request time. `--report` reads recorded evidence; it does not run the entire test suite. Running the script with no flags starts its stdio MCP server and waits for a client, so it is not an interactive terminal prompt.

## 6. Understand the hooks

Each file declares `version: v1`, a trigger, an optional filename matcher and a command action. `PostFileSave` applies when the agent saves a matching file; `Stop` applies when the agent run finishes. The scripts receive event context on standard input and resolve work relative to this repository.

| Hook | Trigger/matching scope | Command | Timeout |
| --- | --- | --- | --- |
| [`regression-on-save`](../../.kiro/hooks/regression-on-save.json) | Backend Python/manifests, web source/checks and shared JSON | `python3 scripts/regression.py --hook-save` | 300 s |
| [`privacy-on-save`](../../.kiro/hooks/privacy-on-save.json) | Its configured screen-related and data-carrier patterns | `python3 scripts/regression.py --privacy` | 900 s |
| [`tool-contract-parity`](../../.kiro/hooks/tool-contract-parity.json) | Shared config and matched declaration/model files | `python3 scripts/check-tool-parity.py` | 60 s |
| [`regression-on-stop`](../../.kiro/hooks/regression-on-stop.json) | End of agent run | `python3 scripts/regression.py` | 1,800 s |

The save hook runs targeted checks. The Stop hook selects affected suites and can skip a suite whose relevant content fingerprint already passed. Native compilation can take longer than the save hook budget. Inspect the report for completed/skipped commands; completion of an agent response is not itself a passing test result.

Filename matchers are explicit. When adding or moving a source file, check whether its path matches the relevant hooks and whether the regression runner selects its suite. Run privacy manually for a screen-related change outside the existing matcher, including any newly introduced Nano adapter path. A local user edit outside the agent save event may also need a manual run.

### Check that hooks are active

Open Kiro's hook view and confirm these workspace hooks are recognized/enabled. During an intended source edit, inspect the hook execution result and the matching evidence file. If a hook does not execute, check its trigger, matcher, working directory, executable PATH and timeout; run its command manually to obtain an actionable failure.

For read-only inspection of all hook JSON and MCP configuration:

```sh
python3 - <<'PY'
import json
from pathlib import Path
for path in sorted(Path('.kiro/hooks').glob('*.json')):
    data = json.loads(path.read_text())
    for hook in data['hooks']:
        print(path.name, hook['trigger'], hook['action']['command'])
json.loads(Path('.kiro/settings/mcp.json').read_text())
print('MCP configuration parses')
PY
```

Parsing confirms configuration structure, not that Kiro invoked a hook or a remote MCP server authenticated. Preserve a real hook result or session log when you need invocation evidence.

## 7. Run checks and interpret evidence

From the repository root:

```sh
python3 scripts/check-tool-parity.py
python3 scripts/check-screen-boundary.py
python3 scripts/regression.py
python3 scripts/regression.py --suite web
python3 scripts/regression.py --suite ios
python3 scripts/regression.py --privacy
```

Use `--all` for all suites and `--real` for optional browser/real-backend integration checks. Real model/provider/device behavior still needs its documented acceptance; `--real` does not mean every cloud service is tested. Prerequisites include the installed web/backend dependencies and the appropriate native toolchains.

Reports are written under `.cache/regression-evidence/`. Full runs write `latest.md`/`latest.json`; other modes keep their timestamped reports. Evidence includes the checkout fingerprint, commands, result/duration, counts when available, skip reasons and check kind:

| Kind | What it establishes |
| --- | --- |
| `static` | Source/schema/boundary analysis |
| `mocked` | Product logic exercised with controlled external boundaries |
| `build` | Compilation/linking/bundling for that target |
| `real` | The named real component was exercised on that machine |

Read the note for each real check. A real local Apple-model run is not a Firebase Live test. A fake Google transport is not OAuth acceptance. A Simulator build is not physical iPhone audio/App Attest acceptance. Include skips and staleness when reporting what was verified. [Regression reference](../getting-started/running.md#regression-checks)

## 8. Use the Firebase skills

The workspace includes `firebase-ai-logic-basics`, `firebase-auth-basics` and `firebase-basics` with reference material. Use AI Logic guidance for inference/App Check, Auth guidance for account flows and the basics skill for CLI/project/config tasks. These are development instructions; they are not application dependencies or a runtime model router.

A Firebase feature change should also read Orbit's own inference/contract steering, inspect the installed SDK calls and consult official documentation for current API/model availability. The [AI Logic architecture guide](../architecture/firebase-ai-logic.md) links the actual wrappers and six hybrid task contracts.

## Troubleshooting

| Problem | Resolution |
| --- | --- |
| `.kiro` files appear missing | Open the `orbit` directory itself and enable hidden-file display as needed |
| MCP server cannot find `npx` or `python3` | Check Kiro's PATH, reopen the editor/terminal after tool installation |
| Diagnostics cannot import `mcp` | Run `cd backend` then `uv sync --extra dev`; the server can re-exec the backend venv |
| Firebase MCP has no accessible project | Check CLI login, `.firebaserc`, app mapping and developer account permissions |
| A hook did not run | Check enablement, event type, matcher and working directory; run the command manually |
| Stop hook reports skipped suites | Read the reason/fingerprint; use the appropriate suite/flags when a fresh check is needed |
| Native check skipped or failed | Install the required toolchain/Firebase files and distinguish a build failure from unsupported hardware |
| Report is stale | Run the affected checks on the actual working tree, then read the resulting report |
| Readiness is unknown | Perform the named manual OS/device/model check; do not translate unknown into ready |

An Orbit feature change is reviewable when its spec, implementation, shared contracts, tests, platform limitations and user-facing docs agree. Kiro supplies the development workflow; the code and recorded checks establish the behavior.

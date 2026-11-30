# Saved workflows

1. [Documentation index](../README.md)

Do a task once with Orbit, save it as a workflow, then run it again with one command ("run my weekly applications", "check the prices"). Workflows are generic: any mix of browser steps, reminders, cards, device steps and (when configured) Google calls.

Spec: `.kiro/specs/saved-workflows/` (design and implementation tasks).

## Concepts

| Term | Meaning |
| --- | --- |
| Trace | Metadata of what you just did (last burst of activity within 24 h). No page text, screenshots or screen-awareness content. Typed text is referenced through the browser action record. Google calls keep their arguments, which can include message text. They are encrypted in the trace, but a workflow draft or saved workflow made from them stores those arguments unencrypted in the backend database. |
| Draft | A workflow built from the trace. The assistant can improve it; only you can save it through the reviewed draft card or your own supported confirmation. Drafts last one day. |
| Step | One adapter operation (`browser.open`, `reminders.create`, …) or a control step: `collect`, `assist`, `choose`, `ask`, `foreach`, `if`. |
| Parameter | A value that changes between runs. Public values have defaults and can be given by voice. Private values (names, emails, phone numbers and similar) are entered only on cards. Document parameters point to a stored file. |
| Run | One execution, pinned to the workflow version it started with. Checkpointed per step, so it resumes after restarts and never repeats a step. |
| Ledger | Items a loop already handled (keyed by its `dedupe` template), so the next run skips them. |

## Saving

1. Do the task once: browse with the Orbit browser, create reminders, show cards, open Chrome.
2. Say "save that as a workflow called …". The assistant calls `draft_from_session`, then `update_draft` to name parameters and add `collect`/`choose`/`foreach` steps. You can ask for this in the same sentence: "and ask me for the client each time" makes the client an input with no default, and "leave out the first step" removes one.
3. Review the **draft card**: every capability, site, Google account, input and **Needs approval** mark is listed. Enter private values if you want them stored, choose files for attach steps, then use **Save workflow** or answer its prepared save question with your own spoken/typed yes. Private values and choices still require the card.

Rules the backend enforces on assistant edits:

- It may add only read, display and attach steps (`model_insertable`) and control steps. Every write or consequential step must match something you did in the recorded session.
- It can't remove approval marks, set private values, widen the site list or save.
- Private values can't flow into cards, device steps or assistant steps.
- A URL template keeps its scheme and host. Only a placeholder at the very start of the URL can supply a site, and it must be one of the workflow's sites. All other values are percent-encoded.

The draft card also offers **Suggest a name**: a name and one-line description written from the step descriptions, on the device when it can and otherwise in the cloud. You edit them before **Use this name**, which applies them as a card edit. See [prefer-on-device features](hybrid-inference.md).

## Running

Say "run <name>", with values if it has inputs: "run client call for Cedar". Orbit asks for any that are missing. The run card shows what it is waiting for:

| Waiting for | What happens |
| --- | --- |
| Values | Missing public or private values; enter them on the card |
| Orbit (assistant) | A `collect` or `assist` step: the assistant browses within the step's operations and sites only, then reports typed output. URLs must come from links on pages it read; text is screened for injected instructions |
| You | Choose items, answer an `ask`, or guide a step whose target wasn't found exactly once |
| Approval | Browser typing (one batch review per form), Submit-like clicks, attachments and Google changes |
| Device | `open_chrome` runs on your device; web shows the tap-to-open card |

During a run Orbit grants clicks, selects and key presses on the workflow's sites (not Enter, typing, uploads or anything marked for approval). Values a run types are masked as «private» in everything the assistant reads afterwards.

Runs pause after waiting too long (assistant or device 10 min, you 24 h) or when Orbit restarts. **Continue** resumes from any device. **Skip this item** rejects the current loop item; the loop continues. **Cancel run** rejects pending approvals.

A step whose outcome is unknown (for example the browser timed out mid-click) fails the run with *needs check*; it's never retried automatically.

## Adapters

| Capability | Operations | Notes |
| --- | --- | --- |
| `browser` | open, find, act (click/select/press), fill, attach | Targets are matched by role and accessible name; ambiguous or missing targets ask for guidance. Sign-in walls and CAPTCHAs stop the step (`blocked_by_site`) |
| `reminders` | create, complete, list | Through the reminder operations with deterministic operation IDs |
| `cards` | note, checklist, chart | From templates or collected item lists |
| `device` | open_chrome | Delegated to the user's device |
| `google` | call | Through the Google Workspace gateway and its reviews; only when configured (`not_configured` otherwise) |

Add a capability by implementing `orbit.workflows.adapters.base.Adapter`, registering it in `adapters/__init__.py`, and adding a sample to `backend/tests/adapter_contract.py`. It must pass `check_adapter`.

## Private values and files

Private values are sealed with `ORBIT_DATA_KEY` (Fernet), falling back to `ORBIT_GOOGLE_TOKEN_KEY`. Without a key they are asked for on every run and never stored. During a run, a private value stays in the backend's memory until its step finishes, and the browser action record shows only «private». Two places can still hold one: the browser session you recorded keeps what was typed until a day after it closes, and a step that puts a private value in a page address leaves it in that address. Files for attach steps are uploaded on the web Workflows card (PDF, DOCX, PNG, JPEG, up to 5 MB) and stored under `ORBIT_DOCUMENTS_DIR` (default `backend/.data/documents`, mode 700/600). Uploading and choosing files is available on web; Android and both Apple clients list stored files.

iOS shares the Swift workflow store, run cards, draft-save review and device-step adapter. Chrome steps use the iOS URL handoff; screen capture is excluded from every workflow. See [iOS limits](../platforms/ios/README.md).

## Limits

From `shared/config/workflows.json`: 40 steps, 20 parameters, 10 sites, 3 Google connections, 25 items per list, 100 executed steps per run, 4000 characters per assistant output. No scheduling (D7) and no built-in site blocklist (D8): automate only sites whose terms allow it.

## Tests

- `backend/tests/test_workflows.py`: form, search → choose → loop, price check with chart and reminder, reminder batch and device workflows, each saved from a manual session and replayed with one command; W1–W17; isolation and card-only controls; opt-in real Chrome form workflow with an attachment (`ORBIT_TEST_PLAYWRIGHT=1`).
- `backend/tests/test_workflows_properties.py`: adapter contract, URL template and matcher properties, assistant-edit safety, crash-and-resume idempotency, and an engine state machine.
- `backend/tests/test_workflow_contract.py` writes `shared/fixtures/workflow-contract.json`, replayed by `npm run test:workflows`, `WorkflowContractTest.kt` and `scripts/check-workflows.swift`. Regenerate with `ORBIT_UPDATE_FIXTURES=1` after an intended API change.

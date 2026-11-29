# Requirements: saved workflows

Status: Implemented on backend and all clients; optional real-browser and wider workflow acceptance remains open. See [feature guide](../../../docs/features/workflows.md).

Derived from `design.md`. Workflows are generic: they combine any Orbit capability that implements a step adapter. Slice 1 adapters are browser, reminders, cards and device, with Google added when it is configured.

## Requirement 1: Capabilities plug in through step adapters

**User story:** As a developer, I want every Orbit capability to join workflows the same way, so that new integrations work without engine changes.

1.1 THE system SHALL define one step-adapter interface covering recordable operations, where each runs (backend, assistant or device), its argument schema, its side-effect class (read, local, write, consequential), trace conversion, validation and execution.

1.2 THE system SHALL provide browser, reminders, cards and device adapters in slice 1, and a Google adapter that is active only when Google Workspace is configured.

1.3 THE system SHALL exclude screen awareness, setup and account operations from recording, drafts and runs.

1.4 Each adapter SHALL pass the shared adapter contract test suite before it can be used in workflows.

## Requirement 2: Save any task as a workflow

**User story:** As a user, after doing something with Orbit, I want to save it so I can repeat it with one command.

2.1 THE system SHALL keep a metadata-only action trace of each session's adapter operations, with capability, operation, argument shape, references to literal values held in the capability's own records, side-effect class and outcome, and SHALL NOT store page text, message bodies, screenshots or screen-awareness content in it.

2.2 WHEN the user asks to save the recent task, THE system SHALL build a draft from the trace of the current or most recent session within 24 hours, using each adapter's trace conversion, and SHALL offer literal values as candidate parameters, proposing values typed into personal-looking fields as private.

2.3 WHEN the trace contains repeated sequences that differ in one value, THE system SHALL offer them as a loop over those values.

2.4 WHEN the assistant refines a draft, THE system SHALL accept only changes whose capabilities, sites, connections and adapter steps are traceable to the session or explicitly added by the user, whose parameter defaults equal the literals they replace, and which don't remove a consequential mark.

2.5 THE draft card SHALL show the workflow's capabilities, sites, connections, every step with its effect and consequential mark, every parameter (private values masked) and the approval policy, and THE system SHALL save only when the user taps Save with the matching digest.

2.6 THE `workflows` model tool SHALL NOT offer save, approve, choose, delete, rename, edit-saved or ledger operations.

2.7 THE system SHALL version workflows, and WHEN a workflow is edited and saved, SHALL create a new version without affecting runs in progress.

## Requirement 3: Run a workflow with one command

**User story:** As a user, I want to say "run my price check" and have Orbit do it.

3.1 WHEN the user asks to run a workflow, THE system SHALL resolve it by slug, alias or unique name, and IF it is ambiguous or unknown, THEN THE system SHALL return the candidates without starting.

3.2 IF a required parameter has no value, THEN THE system SHALL ask for public values through the assistant and for private values only on the run card.

3.3 THE system SHALL allow at most one active run per workflow per account.

3.4 WHEN a run starts, THE system SHALL pin the version and execute backend steps through their adapters, assistant steps through the Live model, device steps through the executor device, and user steps through the run card.

3.5 WHEN a run executes a loop, THE system SHALL run its inner steps once per item or value, with a separate checkpoint for each.

3.6 WHEN an `if` step's condition on a previous output is false, THE system SHALL skip its inner steps.

## Requirement 4: Bounded assistant and device steps

**User story:** As a user, I want the AI parts of a workflow to stay within what I saved.

4.1 WHEN a run reaches an assistant step, THE system SHALL set an active scope of allowed capabilities, operations and sites, and THE system and clients SHALL refuse tool calls outside it with `outside_workflow_scope`.

4.2 WHEN the assistant returns a step output, THE system SHALL accept it only if it matches the declared fields and limits, its URL fields are on workflow sites and appeared in content served during the step, its number and date fields parse, and screening passes.

4.3 WHEN a run reaches a device step, THE system SHALL wait for a signed-in device with the needed capability to execute it with the existing handler and report the result, and SHALL pause the run after 10 minutes without one.

4.4 THE system SHALL reject workflow definitions in which device or assistant steps use private parameters.

## Requirement 5: Approvals

**User story:** As a user, I want routine steps to flow and important ones to wait for me.

5.1 THE system SHALL apply each capability's own approval rules to its steps inside workflows.

5.2 THE system SHALL require an individual approval, through the capability's own review, for every consequential step.

5.3 WHERE the policy enables a run grant, THE system SHALL let browser click, select and press on workflow sites run without a prompt only while the run is active, for at most 30 minutes at a time, and SHALL NOT let it cover typing, the Enter key, uploads, consequential steps or other capabilities.

5.4 WHERE the policy enables batch form review, THE system SHALL show all fields of one browser fill step with their exact values on one review, and execute them only after the user approves that batch digest.

5.5 THE system SHALL mark browser clicks as consequential when their element name matches the shared consequential pattern or they preceded a navigation to a new page, and SHALL always mark typing with submit and uploads as consequential.

5.6 THE assistant SHALL NOT be able to approve, choose, provide private values or remove a consequential mark.

## Requirement 6: Private values

6.1 THE system SHALL store private parameter values only on the backend, encrypted with the data key, and substitute them only inside backend adapters at execution time.

6.2 THE system SHALL show private values only on the owner's cards and SHALL represent them to the assistant as masked labels.

6.3 IF no data key is configured, THEN THE system SHALL ask for private values on the run card each run and keep them only for that run.

## Requirement 7: Element and target matching

7.1 WHEN a browser step needs an element, THE system SHALL choose the single element in a fresh snapshot matching the saved role and name rules, and IF none or several match, THEN THE system SHALL pause as `needs_guidance` without guessing.

7.2 WHEN the assistant gives guidance, THE system SHALL accept only a ref of the same role in the current snapshot, still subject to approval.

7.3 Non-browser adapters SHALL target stable identifiers (reminder IDs, connection IDs, tool names) fixed at save or produced by earlier steps.

## Requirement 8: Checkpoints, resume and the ledger

8.1 THE system SHALL save a checkpoint after every step, with status, outputs and linked capability records.

8.2 WHEN a run is continued from any of the user's devices or recovered after a restart, THE system SHALL resume at the first step that isn't done, SHALL NOT re-run completed steps, and MAY repeat the adapter's declared safe re-entry step.

8.3 IF a step's outcome is unknown, THEN THE system SHALL mark its item `needs_check` and SHALL NOT retry it.

8.4 WHEN a loop declares a dedupe key, THE system SHALL record each item's outcome in the ledger, SHALL leave out items recorded as done or needs-check in later runs, and SHALL allow the user to clear entries on the card.

8.5 WHEN an assistant or device step waits 10 minutes, or a user step waits 24 hours, THE system SHALL pause the run.

## Requirement 9: Consistent cross-platform behaviour

9.1 THE web, Android, macOS and iOS clients SHALL each implement the `workflows` tool, the trace reporter, the device step runner, the draft and run cards and the Workflows menu with the same fields and controls.

9.2 A run SHALL be visible and continuable from any of the user's signed-in devices.

9.3 Each client's tests SHALL replay `shared/fixtures/workflow-contract.json` and produce the same parsed cards.

## Requirement 10 (if decision D3): Attach a stored file

10.1 THE system SHALL let the user store PDF, DOCX, PNG or JPEG files of up to 5 MB for workflows, and choose on the card which file a step attaches.

10.2 WHEN an attach step runs, THE system SHALL require an individual approval showing the file name and site, and SHALL upload only that file from the browser session's own folder.

## Requirement 11: iPhone and iPad

11.1 Saved workflows SHALL record, save and replay on iOS with the same draft card and contract replay.
11.2 Device and Chrome steps SHALL use the iOS Chrome hand-off and refuse what it refuses, and waiting text SHALL name the device ("this iPhone").

## Edge cases

W1–W17 in `design.md` §11 are required behaviour, each covered by an integration test.

## Non-requirements for slice 1

Scheduling, sites that require signing in, Slack, Calendar and Maps adapters (they plug in later), sharing workflows, nested loops, and runs with no user present at choose or approval steps.

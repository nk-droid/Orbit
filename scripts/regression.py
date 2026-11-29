#!/usr/bin/env python3
"""Run the Orbit regression suites affected by a change, and record evidence of what ran.

  python3 scripts/regression.py                # suites with uncommitted changes since their last passing run
  python3 scripts/regression.py --all          # every suite, including native builds
  python3 scripts/regression.py --suite web    # one suite (backend, contracts, web, android, macos)
  python3 scripts/regression.py --hook-save    # fast, targeted run for one saved file (reads hook JSON on stdin)
  python3 scripts/regression.py --privacy      # screen privacy checks for a saved file (stdin or --file), or all clients
  python3 scripts/regression.py --real         # also run the opt-in real Playwright and real-backend checks

A suite is skipped when none of its files changed since the last passing run
(state in .cache/regression-state.json). Exit status is non-zero if any suite fails.

Every run except --hook-save writes an evidence report to .cache/regression-evidence/: the commit and working-tree
fingerprint, each command with its result, duration and test counts, every skipped check with the reason, and whether
each check used mocks, a real integration, a build or static analysis. latest.md and latest.json point at the last
full run (the Stop hook).
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".cache/regression-state.json"
EVIDENCE_DIR = ROOT / ".cache/regression-evidence"
SHARED = ["shared/"]
SUITES = {
    "backend": ["backend/src/", "backend/tests/", "backend/pyproject.toml"] + SHARED,
    # Fast static checks: tool declaration parity and the screen privacy boundary, across all three clients.
    "contracts": ["frontends/web/src/", "frontends/android/app/src/main/", "frontends/macos/Orbit/", "scripts/check-tool-parity.py", "scripts/check-screen-boundary.py", "scripts/check-logo.py", "frontends/web/public/", "docs/diagrams/artwork.mjs"] + SHARED,
    "web": ["frontends/web/src/", "frontends/web/scripts/", "frontends/web/public/", "frontends/web/package.json", "frontends/web/vite.config.ts"] + SHARED,
    "android": ["frontends/android/app/src/", "frontends/android/app/build.gradle.kts", "frontends/android/build.gradle.kts"] + SHARED,
    "macos": ["frontends/macos/Orbit/", "frontends/macos/Package.swift", "frontends/macos/Support/Info.plist", "scripts/check-", "scripts/run-macos.sh"] + SHARED,
    # iOS reuses the macOS sources (spec: hybrid-inference, Requirement 9), so any shared Apple change runs it too.
    "ios": ["frontends/macos/Orbit/", "frontends/macos/Package.swift", "frontends/ios/", "scripts/run-ios.sh", "scripts/check-ios-compile.sh", "scripts/apple-resources.sh"] + SHARED,
}
BROWSER_FILES = ("backend/src/orbit/browser/", "shared/config/browser-automation.json", "shared/fixtures/playwright-mcp-tools.json")
# Web checks run for a saved file whose name contains the key; otherwise every web check runs.
WEB_CHECKS = {
    "SettingsPanel": ["voice-first"], "CardMenu": ["voice-first", "google"], "end-phrase": ["voice-first", "assistant"], "HybridActions": ["voice-first", "google"], "useAutoRefresh": ["voice-first", "workspace"],
    "browser-session": ["browser-session", "workflows"], "BrowserSession": ["browser-session"], "browser-automation": ["browser-session"],
    "browser-actions": ["browser", "workflows"], "local-chrome": ["browser"], "reminders": ["reminders", "cards"], "task-cards": ["cards", "card-controls", "assistant", "browser-session", "workflows"], "TaskCards": ["cards", "card-controls", "card-layout", "charts", "browser-session", "workflows"],
    "notion": ["notion", "cards"], "Notion": ["notion"],
    "github": ["github", "cards"], "GitHub": ["github"],
    "tool-scheduler": ["tool-scheduler", "assistant"], "approval-group": ["tool-scheduler", "notion", "github"], "PendingChanges": ["tool-scheduler", "cards"], "parallel": ["tool-scheduler", "notion", "github", "google"], "voice-approval": ["tool-scheduler", "notion"], "voice-controls": ["voice-controls", "assistant"], "control-router": ["voice-controls", "assistant"], "orbit-settings": ["voice-controls", "assistant"], "settings": ["voice-controls"],
    "workspace": ["workspace", "google"], "google": ["google", "workspace", "cards"], "maps": ["google"], "location": ["google"], "workspace-intents": ["google", "workspace"], "google-contract": ["google"], "WorkspaceCard": ["workspace", "google"], "live-voice": ["assistant", "screen-canary"], "live-audio": ["audio"], "firebase": ["assistant", "nano", "screen-canary"],
    "setup": ["setup", "onboarding"], "Onboarding": ["onboarding"], "AccountGate": ["account-journey"], "account": ["account-journey"],
    "device-time": ["time"], "chart": ["charts", "cards"], "screen": ["screen", "screen-canary"], "nano": ["nano", "screen-canary"], "local-speaker": ["screen", "screen-canary"], "App.tsx": ["onboarding", "account-journey", "workflows", "card-layout", "card-controls"],
    "hybrid": ["hybrid", "memory"], "HybridActions": ["hybrid"], "offline-capture": ["hybrid"], "memory-extract": ["hybrid", "memory"], "GoogleCards": ["hybrid", "google"],
    "workflow": ["workflows"], "Workflow": ["workflows"], "card-deck": ["cards", "card-controls"], "card-layout": ["card-layout", "card-controls"], "tasks": ["tasks", "tasks-properties", "cards", "card-controls"], "device": ["tasks", "device-commands"], "device-commands": ["device-commands"], "memory": ["memory", "screen-canary"], "memory-tool": ["memory"], "memory-contract": ["memory"], "conversation": ["google", "memory", "screen-canary"], "MemoryCards": ["memory"], "MemorySettings": ["memory"], "device-tool": ["device-commands"], "task-tool": ["tasks", "cards"], "task-contract": ["tasks"], "task-transitions": ["tasks"], "stage-harness": ["card-layout"], "ChartCard": ["charts", "card-controls"],
}
SWIFT_CHECKS = [
    ("setup", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Account/SetupStore.swift", "scripts/check-setup.swift"]),
    ("device-time", ["frontends/macos/Orbit/Features/Reminders/DeviceTime.swift", "scripts/check-device-time.swift"]),
    ("chart-data", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Cards/ChartData.swift", "scripts/check-chart-data.swift"]),
    ("browser", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Browser/ChromeRequest.swift", "scripts/check-browser.swift"]),
    ("screen-policy", ["frontends/macos/Orbit/Features/Screen/ScreenPolicy.swift", "scripts/check-screen-policy.swift"]),
    ("browser-session", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift", "scripts/check-browser-session.swift"]),
    ("account-prompts", ["frontends/macos/Orbit/Features/Account/AccountJourney.swift", "scripts/check-account-prompts.swift"]),
    ("card-layout", ["frontends/macos/Orbit/Features/Cards/CardLayout.swift", "scripts/check-card-layout.swift"]),
    ("orb-motion", ["frontends/macos/Orbit/Design/OrbitMotion.swift", "scripts/check-orb-motion.swift"]),
    ("card-deck", ["frontends/macos/Orbit/Features/Cards/CardDeck.swift", "scripts/check-card-deck.swift"]),
    ("rich-text", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Cards/RichText.swift", "scripts/check-rich-text.swift"]),
    ("keychain", ["frontends/macos/Orbit/Features/Account/OrbitKeychain.swift", "scripts/check-keychain.swift"]),
    ("tasks", ["frontends/macos/Orbit/Features/Tasks/TaskModel.swift", "frontends/macos/Orbit/Features/Reminders/DeviceTime.swift", "scripts/check-tasks.swift"]),
    ("workflows", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Workflows/WorkflowModel.swift", "frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift", "scripts/check-workflows.swift"]),
    ("google", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Google/GoogleModel.swift", "scripts/check-google.swift"]),
    ("notion", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Notion/NotionModel.swift", "frontends/macos/Orbit/Features/Cards/CardDeck.swift", "frontends/macos/Orbit/Features/Voice/ToolScheduler.swift", "frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift", "frontends/macos/Orbit/Features/Cards/RichText.swift", "scripts/check-notion.swift"]),
    ("github", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/GitHub/GitHubModel.swift", "frontends/macos/Orbit/Features/Cards/CardDeck.swift", "frontends/macos/Orbit/Features/Voice/ToolScheduler.swift", "frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift", "frontends/macos/Orbit/Features/Notion/NotionModel.swift", "frontends/macos/Orbit/Features/Cards/RichText.swift", "scripts/check-github.swift"]),
    ("voice-controls", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Voice/ToolScheduler.swift", "frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift", "frontends/macos/Orbit/Features/Notion/NotionModel.swift", "frontends/macos/Orbit/Features/Voice/VoiceControls.swift", "frontends/macos/Orbit/Features/Voice/OrbitSettingsTool.swift", "scripts/check-voice-controls.swift"]),
    ("tool-scheduler", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Voice/ToolScheduler.swift", "frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift", "frontends/macos/Orbit/Features/Notion/NotionModel.swift", "scripts/check-tool-scheduler.swift"]),
    ("device-commands", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Devices/DeviceCommandModel.swift", "scripts/check-device-commands.swift"]),
    ("memory", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Memory/MemoryModel.swift", "frontends/macos/Orbit/Features/Google/GoogleModel.swift", "scripts/check-memory.swift"]),
    ("orbit-safety", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "scripts/check-orbit-safety.swift"]),
    ("hybrid", ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Hybrid/HybridTaskModel.swift", "frontends/macos/Orbit/Features/Reminders/DeviceTime.swift", "frontends/macos/Orbit/Features/Google/GoogleModel.swift", "scripts/check-hybrid.swift"]),
]
# Real Apple Foundation Models runs of hybrid tasks (memory learning JSON, card summary); skipped when Apple Intelligence isn't ready.
HYBRID_LOCAL_CHECK = ["frontends/macos/Orbit/Features/Core/OrbitSafety.swift", "frontends/macos/Orbit/Features/Hybrid/HybridTaskModel.swift", "frontends/macos/Orbit/Features/Hybrid/HybridLocalSchema.swift", "frontends/macos/Orbit/Features/Reminders/DeviceTime.swift", "scripts/check-hybrid-local.swift"]
# Real Apple Foundation Models run on a generated image; needs macOS 26 with Apple Intelligence, so it runs only in --privacy.
LOCAL_VISION_CHECK = ["frontends/macos/Orbit/Features/Screen/ScreenPolicy.swift", "frontends/macos/Orbit/Features/Screen/LocalVision.swift", "scripts/check-local-vision.swift"]
LOCAL_MODEL_UNAVAILABLE = re.compile(r"requires macOS 26|Apple Intelligence|does not support Apple|still preparing|on-device model is unavailable", re.I)
# Screen code per client: a saved file here triggers the privacy hook's checks for that client.
PRIVACY_PATHS = {
    "web": re.compile(r"frontends/web/(src/lib/(screen-|nano-vision|local-speaker|live-voice|conversation|memory)|src/app/ScreenAwareness|scripts/check-(screen|nano))"),
    "android": re.compile(r"frontends/android/app/src/(main/kotlin/com/orbit/app/(Screen|LocalScreenModel|LocalSpeaker)|test/kotlin/com/orbit/app/ScreenPolicyTest)"),
    "macos": re.compile(r"frontends/macos/Orbit/Features/Screen/|scripts/check-(screen-policy|local-vision)\.swift"),
    "shared": re.compile(r"shared/(config/screen-awareness\.json|fixtures/screen-consent\.json)|scripts/check-screen-boundary\.py"),
}

# What each kind of check does and doesn't exercise. Shown in every evidence report.
KINDS = {
    "static": "Source analysis. No code executed.",
    "mocked": "Runs product code with fakes at the edges (fake Firebase, fake Live session, fake MCP or backend responses, shared fixtures). Proves logic and contracts, not integration with real services.",
    "real": "Runs against a real external component on this machine (named in the check's note). Still no production service unless the note says so.",
    "build": "Compiles the client. Proves it builds, not that it behaves.",
}
NOT_COVERED = [
    "Real Gemini Live sessions (voice, tool calls, browser screenshots sent as content)",
    "Real Firebase Auth and App Check (tests use fake tokens or the Auth emulator)",
    "Real Google Workspace and Maps APIs (no OAuth client or Maps key on this machine)",
    "Real Gemini Nano in Chrome (the web adapter is checked with a fake Prompt API)",
    "Android on a device or emulator: FastVLM inference, MediaProjection, Hey Orbit, background voice",
    "The packaged macOS app UI, ScreenCaptureKit capture and TCC permissions",
    "Several physical devices signed in to one account",
]


# ---------------------------------------------------------------------------------------------------------------------
# Evidence
class Evidence:
    def __init__(self, mode, args):
        self.started = time.time()
        self.mode, self.args = mode, args
        self.checks, self.skipped = [], []
        self.git = git_state()

    def add(self, record):
        self.checks.append(record)

    def skip(self, check, reason, kind="mocked", suite=None):
        self.skipped.append({"check": check, "suite": suite, "kind": kind, "reason": reason})
        print(f"- {check}: skipped ({reason})", flush=True)

    def report(self, failures, latest):
        finished = time.time()
        data = {
            "mode": self.mode, "arguments": self.args,
            "startedAt": iso(self.started), "finishedAt": iso(finished), "durationSeconds": round(finished - self.started, 1),
            "result": "failed" if failures else ("passed" if self.checks else "nothing ran"), "failedSuites": failures,
            "git": self.git, "host": {"platform": platform.platform(), "python": platform.python_version(), "node": tool_version(["node", "--version"])},
            "summary": {kind: {"passed": sum(1 for c in self.checks if c["kind"] == kind and c["ok"]), "failed": sum(1 for c in self.checks if c["kind"] == kind and not c["ok"])} for kind in KINDS},
            "checks": self.checks, "skipped": self.skipped, "kinds": KINDS, "notCoveredByAnyAutomatedRun": NOT_COVERED,
        }
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.fromtimestamp(self.started, timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')}-{self.mode}-{self.git['commit'][:7]}"
        (EVIDENCE_DIR / f"{name}.json").write_text(json.dumps(data, indent=1))
        if latest:
            (EVIDENCE_DIR / "latest.json").write_text(json.dumps(data, indent=1))
            (EVIDENCE_DIR / "latest.md").write_text(markdown(data))
        for old in sorted(EVIDENCE_DIR.glob("2*.json"))[:-50]:
            old.unlink()
        print_summary(data, EVIDENCE_DIR / f"{name}.json")


def iso(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec="seconds")


def tool_version(command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def git_state():
    changed = changed_files()
    return {
        "commit": git("rev-parse", "HEAD") or "unknown", "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "commitSubject": git("log", "-1", "--format=%s"),
        "uncommittedFiles": len(changed), "changedFiles": changed[:60],
        # Ties the evidence to the exact working tree, uncommitted edits included.
        "workingTreeFingerprint": fingerprint(changed) if changed else None,
        "note": "Results apply to the commit plus the uncommitted changes listed." if changed else "Results apply to the commit exactly.",
    }


def counts(label, output):
    """Test counts from a runner's output, where the runner reports them."""
    text = "\n".join(output)
    found = {}
    for key in ("passed", "failed", "skipped", "deselected", "errors?"):
        match = re.findall(rf"(\d+) {key}\b", text)
        if match and ("pytest" in label):
            found[key.rstrip("s?")] = int(match[-1])
    # Gradle can reuse an earlier test result instead of running the tests again; say so instead of implying a fresh run.
    reused = re.search(r":app:testDebugUnitTest (UP-TO-DATE|FROM-CACHE)", text)
    if reused:
        found["testsReused"] = f"Gradle reported {reused.group(1)}: tests were not re-run because their inputs are unchanged"
    skips = re.findall(r"SKIPPED \[(\d+)\] ([^:]+:\d+): (.+)", text)
    if skips:
        found["skipReasons"] = [{"tests": int(n), "where": where, "reason": reason.strip()} for n, where, reason in skips]
    return found


def junit_counts(directory, since):
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for report in Path(directory).glob("*.xml"):
        if report.stat().st_mtime < since:
            continue
        head = report.read_text(errors="replace")[:600]
        for key in totals:
            match = re.search(rf'\b{key}="(\d+)"', head)
            totals[key] += int(match.group(1)) if match else 0
    return totals if totals["tests"] else {}


def markdown(data):
    git_info = data["git"]
    lines = [f"# Regression evidence: {data['result'].upper()}", "",
             f"- **Commit:** `{git_info['commit'][:12]}` on `{git_info['branch']}`: {git_info['commitSubject']}",
             f"- **Working tree:** {git_info['uncommittedFiles']} uncommitted file(s)" + (f", fingerprint `{git_info['workingTreeFingerprint'][:12]}`" if git_info["workingTreeFingerprint"] else "") + f". {git_info['note']}",
             f"- **Run:** `{data['mode']}` {' '.join(data['arguments'])}, {data['startedAt']} → {data['finishedAt']} ({data['durationSeconds']} s)",
             f"- **Host:** {data['host']['platform']}, Python {data['host']['python']}, Node {data['host']['node']}", "",
             "| Kind | Passed | Failed |", "| --- | --- | --- |"]
    lines += [f"| {kind} | {value['passed']} | {value['failed']} |" for kind, value in data["summary"].items()]
    lines += ["", "## Checks", "", "| Result | Kind | Check | Duration | Counts | Command |", "| --- | --- | --- | --- | --- | --- |"]
    for check in data["checks"]:
        shown = ", ".join(f"{k} {v}" for k, v in check.get("counts", {}).items() if not isinstance(v, list))
        lines.append(f"| {'pass' if check['ok'] else '**FAIL**'} | {check['kind']} | {check['label']}{' — ' + check['note'] if check.get('note') else ''} | {check['durationSeconds']} s | {shown} | `{check['command']}` |")
    lines += ["", "## Skipped", ""]
    lines += [f"- **{item['check']}** ({item['kind']}): {item['reason']}" for item in data["skipped"]] or ["- Nothing was skipped."]
    reasons = [reason for check in data["checks"] for reason in check.get("counts", {}).get("skipReasons", [])]
    lines += [f"- {reason['tests']} test(s) at {reason['where']}: {reason['reason']}" for reason in reasons]
    lines += ["", "## What the kinds mean", ""] + [f"- **{kind}:** {text}" for kind, text in data["kinds"].items()]
    lines += ["", "## Not covered by any automated run", ""] + [f"- {item}" for item in data["notCoveredByAnyAutomatedRun"]]
    return "\n".join(lines) + "\n"


def print_summary(data, path):
    print("\n── Evidence ──")
    print(f"commit {data['git']['commit'][:12]} ({data['git']['uncommittedFiles']} uncommitted file(s)) · {data['durationSeconds']} s · result: {data['result']}")
    for kind, value in data["summary"].items():
        if value["passed"] or value["failed"]:
            print(f"  {kind:<7} {value['passed']} passed, {value['failed']} failed")
    real = [c["label"] for c in data["checks"] if c["kind"] == "real"]
    print(f"  real integration runs: {', '.join(real) if real else 'none (everything above used mocks, builds or static analysis)'}")
    if data["skipped"]:
        print(f"  skipped: {len(data['skipped'])} — " + "; ".join(f"{s['check']} ({s['reason']})" for s in data["skipped"][:6]) + (" …" if len(data["skipped"]) > 6 else ""))
    print(f"  report: {path.relative_to(ROOT)}" + (" (also latest.md)" if data["mode"] == "full" else ""))


EVIDENCE = None


# ---------------------------------------------------------------------------------------------------------------------
def changed_files():
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT, capture_output=True, text=True).stdout
    files = []
    for line in out.splitlines():
        path = line[3:].split(" -> ")[-1].strip().strip('"')
        files.append(path)
    return files


def in_suite(path, suite):
    return any(path.startswith(root) for root in SUITES[suite])


def fingerprint(paths):
    digest = hashlib.sha256()
    for path in sorted(paths):
        full = ROOT / path
        digest.update(path.encode())
        if full.is_file():
            digest.update(hashlib.sha256(full.read_bytes()).digest())
        else:
            digest.update(b"<deleted>")
    return digest.hexdigest()


def load_state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True))


def run(label, command, cwd, env=None, timeout=1500, kind="mocked", note="", suite=None, junit=None, skip_if=None):
    """Run one check. skip_if: a regex; a failing run whose output matches it is recorded as skipped, not failed."""
    started = time.time()
    print(f"\n▶ {label}\n  $ {' '.join(command)}", flush=True)
    record = {"label": label, "suite": suite, "kind": kind, "note": note, "command": " ".join(command).replace(str(ROOT) + "/", "").replace(sys.executable, "python3"), "cwd": str(Path(cwd).relative_to(ROOT)) if Path(cwd) != ROOT else ".",
              "env": {key: value for key, value in (env or {}).items() if key.startswith("ORBIT_")}, "startedAt": iso(started)}
    try:
        result = subprocess.run(command, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"✗ {label}: timed out after {timeout}s")
        if EVIDENCE: EVIDENCE.add({**record, "ok": False, "exitCode": None, "timedOut": True, "durationSeconds": round(time.time() - started, 1)})
        return False
    output = (result.stdout + result.stderr).strip().splitlines()
    ok = result.returncode == 0
    if not ok and skip_if and any(skip_if.search(line) for line in output):
        reason = next(line for line in output if skip_if.search(line)).strip()[:200]
        if EVIDENCE: EVIDENCE.skip(label, f"environment: {reason}", kind, suite)
        else: print(f"- {label}: skipped ({reason})")
        return True
    tail = output[-25:] if not ok else [line for line in output if "success" in line.lower() or "passed" in line.lower() or "BUILD" in line or "Build complete" in line][-3:]
    for line in tail:
        print("  " + line[:300])
    duration = time.time() - started
    print(f"{'✓' if ok else '✗'} {label} ({duration:.0f}s)", flush=True)
    if EVIDENCE:
        found = counts(label, output)
        if junit: found.update(junit_counts(junit, started))
        EVIDENCE.add({**record, "ok": ok, "exitCode": result.returncode, "timedOut": False, "durationSeconds": round(duration, 1), "counts": found,
                      "evidence": [line[:300] for line in tail], **({"failureOutput": [line[:300] for line in output[-40:]]} if not ok else {})})
    return ok


def skip(check, reason, kind="mocked", suite=None):
    if EVIDENCE: EVIDENCE.skip(check, reason, kind, suite)
    else: print(f"- {check}: skipped ({reason})")


def backend_suite(real=False, changed=()):
    python = ROOT / "backend/.venv/bin/python"
    if not python.exists():
        print("✗ backend: backend/.venv is missing. Run `cd backend && uv sync --extra dev`."); return False
    pytest = [str(python), "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider"]
    ok = run("backend · pytest (fakes)", pytest + ["-m", "not playwright"], ROOT / "backend", kind="mocked", suite="backend",
             note="fake Firebase tokens, fake Google and Maps MCP servers, fake Playwright MCP server, temporary SQLite")
    wanted = real or any(p.startswith(BROWSER_FILES) for p in changed)
    if wanted and shutil.which("npx"):
        ok = run("backend · pytest real Playwright", pytest + ["-m", "playwright"], ROOT / "backend", {"ORBIT_TEST_PLAYWRIGHT": "1"}, kind="real", suite="backend",
                 note="real @playwright/mcp and Chrome against a local fixture site, through Orbit's egress proxy") and ok
    else:
        skip("backend · pytest real Playwright", "npx is not installed" if wanted else "not requested; pass --real or change browser automation files", "real", "backend")
    return ok


def contracts_suite():
    ok = run("contracts · tool declaration parity", [sys.executable, "scripts/check-tool-parity.py"], ROOT, kind="static", suite="contracts",
             note="web, Kotlin and Swift declarations parsed and compared, enums resolved from shared/config")
    ok = run("contracts · logo", [sys.executable, "scripts/check-logo.py"], ROOT, kind="static", suite="contracts",
             note="every drawing of the logo has the numbers in favicon.svg; the Mac and iPhone icons are compared by pixel") and ok
    ok = run("contracts · orb motion fixture", [sys.executable, "scripts/generate-orb-motion-fixture.py", "--check"], ROOT, kind="static", suite="contracts",
             note="the fixture every client replays matches its reference model") and ok
    return run("contracts · screen privacy boundary", [sys.executable, "scripts/check-screen-boundary.py"], ROOT, kind="static", suite="contracts",
               note="no network, logging, cloud or memory client, or private storage in screen code on any client") and ok


WEB_NOTE = "Node + Vite SSR with fake Firebase, Live session and backend responses"
WEB_NOTES = {
    "nano": "real Firebase AI browser SDK on its on-device path with a fake Chrome Prompt API; network blocked",
    "screen-canary": "canary tokens from a synthetic screen through LiveVoice, Nano, ConversationLog and MemoryStore with a fake Live socket, Prompt API and backend; every cloud, log, storage and memory sink scanned",
    "screen": "consent and late-result rules with fake capture and a fake local model",
    "hybrid": "real Firebase AI browser SDK with a fake Chrome Prompt API and a fake cloud endpoint: routing, fallback, source labels, offline capture, rewrites",
    "auth": "Firebase Auth emulator",
}
WEB_REAL = [
    ("web · card layout in real Chrome", "scripts/check-card-layout-browser.mjs", "real Chrome through Playwright; no backend"),
    ("web · tasks on two devices against the real backend", "scripts/check-tasks-live.mjs", "real FastAPI backend and HTTP; Firebase sign-in replaced by backend/tests/task_server.py"),
    ("web · device commands across devices against the real backend", "scripts/check-device-commands-live.mjs", "real FastAPI backend and HTTP; Firebase sign-in replaced by backend/tests/task_server.py"),
    ("web · memory across devices against the real backend", "scripts/check-memory-live.mjs", "real FastAPI backend and HTTP; Firebase sign-in replaced by backend/tests/task_server.py"),
]


def web_suite(checks=None, real=False):
    web = ROOT / "frontends/web"
    if not (web / "node_modules").exists():
        print("✗ web: node_modules missing. Run `cd frontends/web && npm ci`."); return False
    ok = run("web · TypeScript", ["npx", "tsc", "-b"], web, kind="build", suite="web", note="tsc -b type check")
    scripts = json.loads((web / "package.json").read_text())["scripts"]
    names = sorted(name[5:] for name in scripts if name.startswith("test:"))
    if not os.getenv("VITE_FIREBASE_AUTH_EMULATOR_URL"):
        names = [name for name in names if name != "auth"]
        if checks is None or "auth" in (checks or []):
            skip("web · test:auth", "needs the Firebase Auth emulator (set VITE_FIREBASE_AUTH_EMULATOR_URL)", "mocked", "web")
    for name in (checks or names):
        if name in names:
            ok = run(f"web · test:{name}", ["npm", "run", "-s", f"test:{name}"], web, timeout=180, kind="mocked", suite="web", note=WEB_NOTES.get(name, WEB_NOTE)) and ok
    for label, script, note in WEB_REAL:
        if real and shutil.which("node"):
            ok = run(label, ["node", script], web, timeout=300, kind="real", suite="web", note=note) and ok
        elif checks is None:
            skip(label, "not requested; pass --real", "real", "web")
    return ok


def android_suite():
    android = ROOT / "frontends/android"
    env = {"ANDROID_HOME": os.getenv("ANDROID_HOME", str(Path.home() / "Library/Android/sdk"))}
    return run("android · unit tests + compile", ["./gradlew", "--console=plain", "testDebugUnitTest", "compileDebugKotlin"], android, env, timeout=1800, kind="mocked", suite="android",
               note="JVM unit tests with shared fixtures plus the debug Kotlin compile; no device or emulator", junit=android / "app/build/test-results/testDebugUnitTest")


def swift_check(name, sources, kind="mocked", note="standalone Swift logic check against shared fixtures; no capture, network or UI", skip_if=None):
    out = ROOT / ".cache/kiro-checks"; out.mkdir(parents=True, exist_ok=True)
    binary = out / f"check-{name}"
    built = run(f"macos · compile check-{name}", ["swiftc", "-module-cache-path", str(out / "mod"), "-parse-as-library", *sources, "-o", str(binary)], ROOT, timeout=600, kind="build", suite="macos")
    return built and run(f"macos · check-{name}", [str(binary)], ROOT, timeout=180, kind=kind, suite="macos", note=note, skip_if=skip_if)


def macos_suite():
    if sys.platform != "darwin":
        skip("macos", "not on macOS", "build", "macos"); return True
    ok = run("macos · swift build", ["swift", "build", "--package-path", ".", "--cache-path", ".build/cache", "--configuration", "debug"], ROOT / "frontends/macos", timeout=1500, kind="build", suite="macos", note="debug build of the app target")
    for name, sources in SWIFT_CHECKS:
        ok = swift_check(name, sources) and ok
    ok = swift_check("hybrid-local", HYBRID_LOCAL_CHECK, kind="real", note="Apple Foundation Models on this Mac running memory learning and a card summary with synthetic input; no cloud model", skip_if=LOCAL_MODEL_UNAVAILABLE) and ok
    skip("macos · check-local-vision", "real Apple on-device model; runs in --privacy (the privacy-on-save hook)", "real", "macos")
    return ok


def ios_suite():
    """The iOS client (spec: hybrid-inference, Requirement 9). The Catalyst compile runs with the Command Line Tools alone; the real iOS
    Simulator build needs Xcode and XcodeGen and is skipped, with the reason, without them."""
    if sys.platform != "darwin":
        skip("ios", "not on macOS", "build", "ios"); return True
    ok = run("ios · compile for UIKit (Mac Catalyst proxy)", ["./scripts/check-ios-compile.sh"], ROOT, timeout=2400, kind="build", suite="ios",
             note="the shared Apple sources and the #if os(iOS) code built for arm64-apple-ios17.0-macabi with Firebase from source; proves the iOS code type-checks and links, not iPhone-only APIs")
    xcode = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True).returncode == 0 if shutil.which("xcodebuild") else False
    if not xcode: skip("ios · Simulator build", "Xcode isn't installed (xcode-select points at the Command Line Tools); install Xcode 26+ and run sudo xcode-select -s /Applications/Xcode.app", "build", "ios")
    elif not shutil.which("xcodegen"): skip("ios · Simulator build", "XcodeGen isn't installed; brew install xcodegen", "build", "ios")
    else: ok = run("ios · Simulator build", ["./scripts/run-ios.sh", "--build-only"], ROOT, timeout=2400, kind="build", suite="ios", note="xcodebuild for the iOS Simulator from the XcodeGen project") and ok
    return ok


def privacy_suite(path=None):
    """Screen privacy checks for the client a saved file belongs to (all clients when path is None or shared)."""
    def wanted(client):
        return path is None or PRIVACY_PATHS["shared"].search(path) or PRIVACY_PATHS[client].search(path)
    ok = run("privacy · screen boundary (all clients)", [sys.executable, "scripts/check-screen-boundary.py"], ROOT, kind="static", suite="privacy",
             note="no network, logging, cloud or memory client, or private storage in screen code; the tool result has no private value")
    if wanted("web"):
        web = ROOT / "frontends/web"
        if (web / "node_modules").exists():
            for name in ("screen", "nano", "screen-canary"):
                ok = run(f"privacy · web test:{name}", ["npm", "run", "-s", f"test:{name}"], web, timeout=180, kind="mocked", suite="privacy", note=WEB_NOTES[name]) and ok
        else:
            skip("privacy · web checks", "node_modules missing; run npm ci", "mocked", "privacy")
    if wanted("android"):
        android = ROOT / "frontends/android"
        env = {"ANDROID_HOME": os.getenv("ANDROID_HOME", str(Path.home() / "Library/Android/sdk"))}
        ok = run("privacy · android ScreenPolicyTest", ["./gradlew", "--console=plain", "testDebugUnitTest", "--tests", "com.orbit.app.ScreenPolicyTest"], android, env, timeout=900, kind="mocked", suite="privacy",
                 note="JVM test of screen consent and policy; no device", junit=android / "app/build/test-results/testDebugUnitTest") and ok
    if wanted("macos"):
        if sys.platform != "darwin":
            skip("privacy · macOS checks", "not on macOS", "mocked", "privacy")
        else:
            ok = swift_check("screen-policy", next(sources for name, sources in SWIFT_CHECKS if name == "screen-policy")) and ok
            ok = swift_check("local-vision", LOCAL_VISION_CHECK, kind="real", note="Apple Foundation Models on this Mac reading a generated image; no capture or cloud model", skip_if=LOCAL_MODEL_UNAVAILABLE) and ok
    return ok


def run_suite(name, real=False, changed=()):
    return {"backend": lambda: backend_suite(real, changed), "contracts": contracts_suite, "web": lambda: web_suite(real=real), "android": android_suite, "macos": macos_suite, "ios": ios_suite}[name]()


def saved_path_from_stdin():
    if sys.stdin is None or sys.stdin.isatty():
        return None
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return None
    found = []
    def walk(value):
        if isinstance(value, dict):
            for item in value.values(): walk(item)
        elif isinstance(value, list):
            for item in value: walk(item)
        elif isinstance(value, str) and ("/" in value or "\\" in value):
            found.append(value)
    walk(payload)
    for value in found:
        path = Path(value)
        try:
            return str((path if path.is_absolute() else ROOT / path).resolve().relative_to(ROOT))
        except ValueError:
            continue
    return None


def main():
    global EVIDENCE
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--suite", choices=sorted(SUITES), action="append")
    parser.add_argument("--hook-save", action="store_true")
    parser.add_argument("--privacy", action="store_true", help="screen privacy checks for a saved file (stdin or --file), or every client")
    parser.add_argument("--file")
    parser.add_argument("--real", action="store_true", help="also run the real Playwright and real-backend checks")
    args = parser.parse_args()

    if args.privacy:
        path = args.file or saved_path_from_stdin()
        EVIDENCE = Evidence("privacy", sys.argv[1:] + ([f"(saved {path})"] if path else []))
        print(f"privacy: {'saved ' + path if path else 'all clients'}")
        ok = privacy_suite(path)
        EVIDENCE.report([] if ok else ["privacy"], latest=False)
        return 0 if ok else 1

    if args.hook_save or args.file:
        path = args.file or saved_path_from_stdin()
        if not path:
            print("regression: no saved file path found; nothing to run."); return 0
        print(f"regression: saved {path}")
        ok = True
        if in_suite(path, "backend") and path.endswith((".py", ".json", ".toml")):
            ok = backend_suite(args.real, [path]) and ok
        if in_suite(path, "web") and path.endswith((".ts", ".tsx", ".mjs", ".json", ".css", ".js")):
            name = Path(path).name
            checks = sorted({check for key, values in WEB_CHECKS.items() if key in name for check in values}) or None
            ok = web_suite(checks) and ok
        if any(in_suite(path, s) for s in ("android", "macos")) and not path.startswith("shared/"):
            print("regression: native suites run when the agent finishes (Stop hook) or with --all.")
        return 0 if ok else 1

    EVIDENCE = Evidence("full", sys.argv[1:])
    changed = changed_files()
    state = load_state()
    suites = args.suite or (list(SUITES) if args.all else [s for s in SUITES if any(in_suite(p, s) for p in changed)])
    failures = []
    if not suites:
        print("regression: no changes in tested areas.")
        for suite in SUITES: skip(suite, "no uncommitted changes in its files", "mocked", suite)
    for suite in suites:
        files = [p for p in changed if in_suite(p, suite)]
        mark = fingerprint(files)
        if not (args.all or args.suite) and state.get(suite) == mark:
            skip(suite, f"unchanged since its last passing run (fingerprint {mark[:12]})", "mocked", suite); continue
        if run_suite(suite, args.real, files):
            state[suite] = mark; save_state(state)
        else:
            failures.append(suite)
    for suite in SUITES:
        if suite not in suites and suites and not args.suite:
            skip(suite, "no uncommitted changes in its files", "mocked", suite)
    print("\nregression: " + ("all selected suites passed." if not failures else "FAILED: " + ", ".join(failures)))
    EVIDENCE.report(failures, latest=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

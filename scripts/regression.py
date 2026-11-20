#!/usr/bin/env python3
"""Run the Orbit regression suites affected by a change.

  python3 scripts/regression.py                # suites with uncommitted changes since their last passing run
  python3 scripts/regression.py --all          # every suite, including native builds
  python3 scripts/regression.py --suite web    # one suite (backend, web, android, macos)
  python3 scripts/regression.py --hook-save    # fast, targeted run for one saved file (reads hook JSON on stdin)
  python3 scripts/regression.py --real         # also run the opt-in real Playwright MCP test

A suite is skipped when none of its files changed since the last passing run
(state in .cache/regression-state.json). Exit status is non-zero if any suite fails.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".cache/regression-state.json"
SHARED = ["shared/"]
SUITES = {
    "backend": ["backend/src/", "backend/tests/", "backend/pyproject.toml"] + SHARED,
    "web": ["frontends/web/src/", "frontends/web/scripts/", "frontends/web/public/", "frontends/web/package.json", "frontends/web/vite.config.ts"] + SHARED,
    "android": ["frontends/android/app/src/", "frontends/android/app/build.gradle.kts", "frontends/android/build.gradle.kts"] + SHARED,
    "macos": ["frontends/macos/Orbit/", "frontends/macos/Package.swift", "frontends/macos/Support/Info.plist", "scripts/check-", "scripts/run-macos.sh"] + SHARED,
}
BROWSER_FILES = ("backend/src/orbit/browser/", "shared/config/browser-automation.json", "shared/fixtures/playwright-mcp-tools.json")
# Web checks run for a saved file whose name contains the key; otherwise every web check runs.
WEB_CHECKS = {
    "browser-session": ["browser-session", "workflows"], "BrowserSession": ["browser-session"], "browser-automation": ["browser-session"],
    "browser-actions": ["browser", "workflows"], "reminders": ["reminders", "cards"], "task-cards": ["cards", "card-controls", "assistant", "browser-session", "workflows"], "TaskCards": ["cards", "card-controls", "card-layout", "charts", "browser-session", "workflows"],
    "workspace": ["workspace", "google"], "google": ["google", "workspace", "cards"], "maps": ["google"], "conversation": ["google"], "location": ["google"], "workspace-intents": ["google", "workspace"], "google-contract": ["google"], "WorkspaceCard": ["workspace", "google"], "live-voice": ["assistant"], "live-audio": ["audio"], "firebase": ["assistant", "nano"],
    "setup": ["setup", "onboarding"], "Onboarding": ["onboarding"], "AccountGate": ["account-journey"], "account": ["account-journey"],
    "device-time": ["time"], "chart": ["charts", "cards"], "screen": ["screen"], "nano": ["nano"], "App.tsx": ["onboarding", "account-journey", "workflows", "card-layout", "card-controls"],
    "workflow": ["workflows"], "Workflow": ["workflows"], "card-deck": ["cards", "card-controls"], "card-layout": ["card-layout", "card-controls"], "tasks": ["tasks", "tasks-properties", "cards", "card-controls"], "device": ["tasks", "device-commands"], "device-commands": ["device-commands"], "memory": ["memory"], "memory-tool": ["memory"], "memory-contract": ["memory"], "conversation": ["google", "memory"], "MemoryCards": ["memory"], "MemorySettings": ["memory"], "device-tool": ["device-commands"], "task-tool": ["tasks", "cards"], "task-contract": ["tasks"], "task-transitions": ["tasks"], "stage-harness": ["card-layout"], "ChartCard": ["charts", "card-controls"],
}
SWIFT_CHECKS = [
    ("setup", ["frontends/macos/Orbit/Features/Account/SetupStore.swift", "scripts/check-setup.swift"]),
    ("device-time", ["frontends/macos/Orbit/Features/Reminders/DeviceTime.swift", "scripts/check-device-time.swift"]),
    ("chart-data", ["frontends/macos/Orbit/Features/Cards/ChartData.swift", "scripts/check-chart-data.swift"]),
    ("browser", ["frontends/macos/Orbit/Features/Browser/ChromeRequest.swift", "scripts/check-browser.swift"]),
    ("screen-policy", ["frontends/macos/Orbit/Features/Screen/ScreenPolicy.swift", "scripts/check-screen-policy.swift"]),
    ("browser-session", ["frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift", "scripts/check-browser-session.swift"]),
    ("account-prompts", ["frontends/macos/Orbit/Features/Account/AccountJourney.swift", "scripts/check-account-prompts.swift"]),
    ("card-layout", ["frontends/macos/Orbit/Features/Cards/CardLayout.swift", "scripts/check-card-layout.swift"]),
    ("card-deck", ["frontends/macos/Orbit/Features/Cards/CardDeck.swift", "scripts/check-card-deck.swift"]),
    ("tasks", ["frontends/macos/Orbit/Features/Tasks/TaskModel.swift", "frontends/macos/Orbit/Features/Reminders/DeviceTime.swift", "scripts/check-tasks.swift"]),
    ("workflows", ["frontends/macos/Orbit/Features/Workflows/WorkflowModel.swift", "frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift", "scripts/check-workflows.swift"]),
    ("google", ["frontends/macos/Orbit/Features/Google/GoogleModel.swift", "scripts/check-google.swift"]),
    ("device-commands", ["frontends/macos/Orbit/Features/Devices/DeviceCommandModel.swift", "scripts/check-device-commands.swift"]),
    ("memory", ["frontends/macos/Orbit/Features/Memory/MemoryModel.swift", "frontends/macos/Orbit/Features/Google/GoogleModel.swift", "scripts/check-memory.swift"]),
]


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


def run(label, command, cwd, env=None, timeout=1500):
    started = time.time()
    print(f"\n▶ {label}\n  $ {' '.join(command)}", flush=True)
    try:
        result = subprocess.run(command, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"✗ {label}: timed out after {timeout}s"); return False
    output = (result.stdout + result.stderr).strip().splitlines()
    ok = result.returncode == 0
    tail = output[-25:] if not ok else [line for line in output if "success" in line.lower() or "passed" in line.lower() or "BUILD" in line or "Build complete" in line][-3:]
    for line in tail:
        print("  " + line[:300])
    print(f"{'✓' if ok else '✗'} {label} ({time.time() - started:.0f}s)", flush=True)
    return ok


def backend_suite(real=False, changed=()):
    python = ROOT / "backend/.venv/bin/python"
    if not python.exists():
        print("✗ backend: backend/.venv is missing. Run `cd backend && uv sync --extra dev`."); return False
    env = {}
    if (real or any(p.startswith(BROWSER_FILES) for p in changed)) and shutil.which("npx"):
        env["ORBIT_TEST_PLAYWRIGHT"] = "1"
    return run("backend · pytest" + (" (+ real Playwright)" if env else ""), [str(python), "-m", "pytest", "-q", "-p", "no:cacheprovider"], ROOT / "backend", env)


def web_suite(checks=None, real=False):
    web = ROOT / "frontends/web"
    if not (web / "node_modules").exists():
        print("✗ web: node_modules missing. Run `cd frontends/web && npm ci`."); return False
    ok = run("web · TypeScript", ["npx", "tsc", "-b"], web)
    scripts = json.loads((web / "package.json").read_text())["scripts"]
    names = sorted(name[5:] for name in scripts if name.startswith("test:"))
    if not os.getenv("VITE_FIREBASE_AUTH_EMULATOR_URL"):
        names = [name for name in names if name != "auth"]  # needs the Firebase Auth emulator
    for name in (checks or names):
        if name in names:
            ok = run(f"web · test:{name}", ["npm", "run", "-s", f"test:{name}"], web, timeout=180) and ok
    if real and shutil.which("node"):
        ok = run("web · card layout in real Chrome", ["node", "scripts/check-card-layout-browser.mjs"], web, timeout=300) and ok
        ok = run("web · tasks on two devices against the real backend", ["node", "scripts/check-tasks-live.mjs"], web, timeout=300) and ok
        ok = run("web · device commands across devices against the real backend", ["node", "scripts/check-device-commands-live.mjs"], web, timeout=300) and ok
        ok = run("web · memory across devices against the real backend", ["node", "scripts/check-memory-live.mjs"], web, timeout=300) and ok
    return ok


def android_suite():
    android = ROOT / "frontends/android"
    env = {"ANDROID_HOME": os.getenv("ANDROID_HOME", str(Path.home() / "Library/Android/sdk"))}
    return run("android · unit tests + compile", ["./gradlew", "--console=plain", "testDebugUnitTest", "compileDebugKotlin"], android, env, timeout=1800)


def macos_suite():
    if sys.platform != "darwin":
        print("- macos: skipped (not on macOS)"); return True
    ok = run("macos · swift build", ["swift", "build", "--package-path", ".", "--cache-path", ".build/cache", "--configuration", "debug"], ROOT / "frontends/macos", timeout=1500)
    out = ROOT / ".cache/kiro-checks"; out.mkdir(parents=True, exist_ok=True)
    for name, sources in SWIFT_CHECKS:
        binary = out / f"check-{name}"
        built = run(f"macos · compile check-{name}", ["swiftc", "-module-cache-path", str(out / "mod"), "-parse-as-library", *sources, "-o", str(binary)], ROOT, timeout=600)
        ok = built and run(f"macos · check-{name}", [str(binary)], ROOT, timeout=120) and ok
    return ok


def run_suite(name, real=False, changed=()):
    return {"backend": lambda: backend_suite(real, changed), "web": lambda: web_suite(real=real), "android": android_suite, "macos": macos_suite}[name]()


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
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--suite", choices=sorted(SUITES), action="append")
    parser.add_argument("--hook-save", action="store_true")
    parser.add_argument("--file")
    parser.add_argument("--real", action="store_true", help="also run the real Playwright MCP test")
    args = parser.parse_args()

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

    changed = changed_files()
    state = load_state()
    suites = args.suite or (sorted(SUITES) if args.all else [s for s in sorted(SUITES) if any(in_suite(p, s) for p in changed)])
    if not suites:
        print("regression: no changes in tested areas."); return 0
    failures = []
    for suite in suites:
        files = [p for p in changed if in_suite(p, suite)]
        mark = fingerprint(files)
        if not (args.all or args.suite) and state.get(suite) == mark:
            print(f"- {suite}: unchanged since its last passing run, skipped."); continue
        if run_suite(suite, args.real, files):
            state[suite] = mark; save_state(state)
        else:
            failures.append(suite)
    print("\nregression: " + ("all selected suites passed." if not failures else "FAILED: " + ", ".join(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

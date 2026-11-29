#!/usr/bin/env python3
"""Orbit diagnostics: a small, read-only MCP server for the development agent.

It explains whether this machine, a connected Android phone or this Mac can run the Orbit demo, and why not.
Every answer comes from a real check run now (files, versions, adb, the backend health route, Apple's model
availability, the regression evidence on disk). Nothing is guessed, and nothing is changed.

Tools:
  check_demo_readiness(client)      Can this client run the demo? Blocking problems first, each with a fix.
  get_client_capabilities(client)   What the client supports, what each feature needs, and whether it's met here.
  get_verification_report(kind)     The last regression or privacy evidence report, with a staleness check.

Safety:
  - Read-only. It never writes files outside .cache/orbit-diagnostics/, installs anything or changes a device.
  - Secrets are never read into results: for .env files it reports only which keys are set, never values.
  - Results are sanitised: home paths become ~, emails and token-like strings are redacted, device serials masked.
  - Network: only http://127.0.0.1:8000/api/health. adb talks to the connected phone.

Run under Kiro (stdio):   python3 scripts/orbit_diagnostics_mcp.py   (from the repository root; it switches to backend/.venv itself)
Try it in a terminal:     python3 scripts/orbit_diagnostics_mcp.py --check all
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache/orbit-diagnostics"
CLIENTS = ("web", "android", "macos")
HOME = str(Path.home())


# ---------------------------------------------------------------------------------------------------------------------
# Sanitising
TOKENISH = re.compile(r"(?<![\w/.-])[A-Za-z0-9_\-]{32,}(?![\w/.-])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET_ASSIGNMENT = re.compile(r"((?:token|key|secret|password|authorization)\w*\s*[=:]\s*)(?:(?:bearer|basic)\s+)?\S+", re.I)
BEARER = re.compile(r"\b(bearer|basic)\s+\S+", re.I)


def clean(value):
    """Recursively sanitise anything returned to the agent."""
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(item) for item in value]
    if not isinstance(value, str):
        return value
    text = value.replace(str(ROOT), "<repo>").replace(HOME, "~")
    text = EMAIL.sub("<email>", text)
    text = SECRET_ASSIGNMENT.sub(r"\1<redacted>", text)
    text = BEARER.sub(r"\1 <redacted>", text)
    # Long hex or base64-like runs are tokens or keys; commit hashes are allowed through the dedicated fields only.
    return TOKENISH.sub("<redacted>", text)


def mask(serial):
    return f"…{serial[-4:]}" if len(serial) > 4 else "…"


# ---------------------------------------------------------------------------------------------------------------------
# Helpers
def run(command, timeout=10, cwd=ROOT):
    try:
        result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return result.returncode, (result.stdout + result.stderr).strip()
    except FileNotFoundError:
        return 127, "not installed"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"


def env_keys(path):
    """Names of keys with a non-empty value in a dotenv file. Values are never returned."""
    if not path.is_file():
        return None
    keys = set()
    for line in path.read_text(errors="replace").splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*(.*)$", line)
        if match and match.group(2).strip().strip("'\"") and not line.lstrip().startswith("#"):
            keys.add(match.group(1))
    return keys


def version_tuple(text):
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(part or 0) for part in match.groups()) if match else None


def check(id, status, detail, fix=None, area="general"):
    """status: pass, fail (blocks what depends on it), warn (works, with a caveat), unknown (can't be checked from here)."""
    return {"id": id, "area": area, "status": status, "detail": detail, **({"fix": fix} if fix and status != "pass" else {})}


def newest_mtime(*folders):
    newest = 0.0
    for folder in folders:
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and "/.build/" not in str(path):
                newest = max(newest, path.stat().st_mtime)
    return newest


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------------------------------------------------
# Checks shared by every client
def backend_checks():
    found = []
    venv = ROOT / "backend/.venv/bin/python"
    found.append(check("backend_venv", "pass" if venv.exists() else "fail", "backend/.venv exists" if venv.exists() else "backend/.venv is missing",
                       "cd backend && uv sync --extra dev", "backend"))
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=2) as response:
            healthy = json.loads(response.read()).get("status") == "ok"
        found.append(check("backend_up", "pass" if healthy else "fail", "the backend answers on :8000" if healthy else "the backend answered but not with status ok", "./scripts/run-backend.sh", "backend"))
    except OSError:
        found.append(check("backend_up", "fail", "nothing answers on http://127.0.0.1:8000/api/health", "Start it in a terminal: ./scripts/run-backend.sh", "backend"))
    keys = env_keys(ROOT / "backend/.env")
    if keys is None:
        found.append(check("backend_env", "warn", "backend/.env is missing, so only defaults apply", "cp backend/.env.example backend/.env and fill in what you need", "backend"))
        keys = set()
    has_data_key = bool(keys & {"ORBIT_DATA_KEY", "ORBIT_GOOGLE_TOKEN_KEY"}) or bool(os.getenv("ORBIT_DATA_KEY") or os.getenv("ORBIT_GOOGLE_TOKEN_KEY"))
    found.append(check("data_key", "pass" if has_data_key else "fail", "an encryption key for memory and private values is set" if has_data_key else "neither ORBIT_DATA_KEY nor ORBIT_GOOGLE_TOKEN_KEY is set in backend/.env or this environment, so memory is unavailable (a key exported only in the backend's own terminal isn't visible here)",
                       "Generate a Fernet key (see backend/README.md) and set ORBIT_DATA_KEY in backend/.env", "backend"))
    client_file = ROOT / "backend" / ".secrets/google-oauth-client.json"
    google = client_file.is_file() and "ORBIT_GOOGLE_TOKEN_KEY" in keys
    found.append(check("google_configured", "pass" if google else "fail", "a Google OAuth client file and token key are present" if google else "no Google OAuth client file or token key, so Google Workspace reports not_configured",
                       "See docs/integrations/google-workspace.md", "backend"))
    found.append(check("maps_key", "pass" if "ORBIT_MAPS_API_KEY" in keys else "fail", "ORBIT_MAPS_API_KEY is set" if "ORBIT_MAPS_API_KEY" in keys else "ORBIT_MAPS_API_KEY is not set, so Maps is unavailable",
                       "See docs/integrations/google-maps.md", "backend"))
    chrome = Path("/Applications/Google Chrome.app").exists() or bool(shutil.which("google-chrome"))
    npx = bool(shutil.which("npx"))
    found.append(check("playwright_ready", "pass" if chrome and npx else "fail", "npx and Google Chrome are installed for the Orbit browser" if chrome and npx else f"missing for the Orbit browser: {', '.join(n for n, ok in (('npx', npx), ('Google Chrome', chrome)) if not ok)}",
                       "Install Node.js 20+ and Google Chrome on the backend host", "backend"))
    return found


def firebase_checks(client):
    files = {"web": [("frontends/web/src/lib/firebase-config.json", "web Firebase config")],
             "android": [("frontends/android/app/google-services.json", "google-services.json"), ("frontends/android/firebase-debug.properties", "App Check debug token")],
             "macos": [("frontends/macos/Support/GoogleService-Info.plist", "GoogleService-Info.plist"), ("frontends/macos/Support/FirebaseDebug.plist", "App Check debug token")]}[client]
    found = [check(f"firebase_{client}_{Path(path).stem.replace('-', '_').lower()}", "pass" if (ROOT / path).is_file() else "fail",
                   f"{label} is present" if (ROOT / path).is_file() else f"{label} is missing ({path})", "python3 scripts/configure-firebase.py", "firebase") for path, label in files]
    if client == "web":
        keys = env_keys(ROOT / "frontends/web/.env.local") or set()
        ok = "VITE_FIREBASE_APPCHECK_DEBUG_TOKEN" in keys
        found.append(check("firebase_web_appcheck", "pass" if ok else "fail", "the App Check debug token is set in .env.local" if ok else "VITE_FIREBASE_APPCHECK_DEBUG_TOKEN is not set in frontends/web/.env.local",
                           "python3 scripts/configure-firebase.py", "firebase"))
    return found


# ---------------------------------------------------------------------------------------------------------------------
# Per-client checks
def web_checks():
    found = []
    code, out = run(["node", "--version"])
    version = version_tuple(out) if code == 0 else None
    ok = bool(version) and ((version[0] == 20 and version >= (20, 19, 0)) or version >= (22, 12, 0))
    found.append(check("node_version", "pass" if ok else "fail", f"Node {out}" if code == 0 else "Node.js is not installed", "Install Node ^20.19 or >=22.12", "web"))
    modules = (ROOT / "frontends/web/node_modules").is_dir()
    found.append(check("web_dependencies", "pass" if modules else "fail", "node_modules is installed" if modules else "node_modules is missing", "cd frontends/web && npm ci", "web"))
    try:
        with urllib.request.urlopen("http://127.0.0.1:5173/", timeout=2):
            found.append(check("web_dev_server", "pass", "the Vite dev server answers on :5173", area="web"))
    except OSError:
        found.append(check("web_dev_server", "warn", "the dev server isn't running on :5173", "./scripts/run-web.sh", "web"))
    chrome = Path("/Applications/Google Chrome.app").exists()
    found.append(check("chrome_desktop", "pass" if chrome else "fail", "desktop Chrome is installed" if chrome else "desktop Chrome isn't installed; screen awareness needs it", "Install Google Chrome", "web"))
    found.append(check("gemini_nano", "unknown", "Gemini Nano availability is only visible inside Chrome; this server can't query it",
                       "Open chrome://on-device-internals, or type “See my screen” in Orbit and choose Set up local model (see docs/features/screen-awareness.md)", "web"))
    return found


def android_checks():
    found = []
    sdk = Path(os.getenv("ANDROID_HOME", str(Path.home() / "Library/Android/sdk")))
    adb = shutil.which("adb") or str(sdk / "platform-tools/adb")
    found.append(check("android_sdk", "pass" if sdk.is_dir() else "fail", "the Android SDK is installed" if sdk.is_dir() else "no Android SDK at ANDROID_HOME or ~/Library/Android/sdk", "See docs/platforms/android/android-vscode.md", "android"))
    code, out = run(["java", "-version"])
    java = version_tuple(out)
    found.append(check("jdk", "pass" if code == 0 and java and java[0] >= 17 else "fail", f"JDK {'.'.join(map(str, java))}" if java else "no JDK found", "Install JDK 17", "android"))
    apk = ROOT / "frontends/android/app/build/outputs/apk/debug/app-debug.apk"
    if apk.is_file():
        stale = newest_mtime("frontends/android/app/src/main", "shared/config") > apk.stat().st_mtime
        found.append(check("android_apk", "warn" if stale else "pass", "the debug APK is older than the source or shared config" if stale else "the debug APK is built and current", "./scripts/run-android.sh --build-only", "android"))
    else:
        found.append(check("android_apk", "warn", "no debug APK has been built yet", "./scripts/run-android.sh --build-only", "android"))
    code, out = run([adb, "devices", "-l"])
    if code != 0:
        found.append(check("android_device", "fail", "adb isn't available", "Install platform-tools", "android"))
        return found, []
    devices = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            devices.append((parts[0], parts[1], next((p.split(":", 1)[1] for p in parts if p.startswith("model:")), "unknown")))
    if not devices:
        found.append(check("android_device", "fail", "no phone is connected over USB or Wi-Fi debugging", "Connect and authorize a phone (docs/platforms/android/android-vscode.md)", "android"))
        return found, []
    reports = []
    model_bytes = json.loads((ROOT / "shared/config/screen-awareness.json").read_text())["android"]
    for serial, state, model in devices:
        name = f"{model.replace('_', ' ')} ({mask(serial)})"
        device = []
        if state != "device":
            device.append(check("device_authorized", "fail", f"{name} is {state}", "Unlock the phone and accept the USB debugging prompt", "android"))
            reports.append({"device": name, "checks": device}); continue
        device.append(check("device_authorized", "pass", f"{name} is connected and authorized", area="android"))
        shell = lambda *args, timeout=10: run([adb, "-s", serial, "shell", *args], timeout=timeout)
        _, abi = shell("getprop", "ro.product.cpu.abi")
        device.append(check("device_abi", "pass" if abi.strip() == "arm64-v8a" else "fail", f"CPU ABI {abi.strip()}", "Orbit builds arm64-v8a only; build with -PorbitAbis=<abi> for other phones", "android"))
        _, sdk_level = shell("getprop", "ro.build.version.sdk")
        level = int(sdk_level.strip()) if sdk_level.strip().isdigit() else 0
        device.append(check("device_api", "pass" if level >= 26 else "fail", f"Android API {level}", "Orbit needs Android 8.0 (API 26) or later", "android"))
        _, df = shell("df", "/data")
        free = next((int(row.split()[3]) for row in df.splitlines()[1:] if len(row.split()) > 3 and row.split()[3].isdigit()), None)
        if free is not None:
            gb = free / 1024 / 1024
            device.append(check("device_storage", "pass" if gb >= 2 else "warn", f"{gb:.1f} GB free", "Free about 2 GB for the app, plus 1.2 GB for the screen model", "android"))
        _, packages = shell("pm", "list", "packages", "com.orbit.app")
        installed = "package:com.orbit.app" in packages
        device.append(check("orbit_installed", "pass" if installed else "fail", "Orbit is installed" if installed else "Orbit isn't installed", "./scripts/run-android.sh", "android"))
        _, reverse = run([adb, "-s", serial, "reverse", "--list"])
        forwarded = "tcp:8000" in reverse
        device.append(check("adb_reverse", "pass" if forwarded else "fail", "port 8000 is forwarded to this Mac" if forwarded else "port 8000 isn't forwarded, so the phone can't reach the backend",
                            f"adb -s <serial> reverse tcp:8000 tcp:8000 (or ./scripts/run-android.sh)", "android"))
        if installed:
            _, size = shell("run-as", "com.orbit.app", "stat", "-c", "%s", f"no_backup/local-vision/{model_bytes['file']}")
            has_model = size.strip().isdigit() and int(size.strip()) == model_bytes["bytes"]
            device.append(check("screen_model", "pass" if has_model else "fail", "the FastVLM model is installed and the right size" if has_model else "the FastVLM screen model isn't installed",
                                "In Orbit, type “See my screen” and choose Set up local model (about 1.2 GB)", "android"))
        _, chrome = shell("pm", "list", "packages", "com.android.chrome")
        device.append(check("phone_chrome", "pass" if "com.android.chrome" in chrome else "warn", "Chrome is installed" if "com.android.chrome" in chrome else "Chrome isn't installed; Chrome actions won't open", "Install Chrome from Google Play", "android"))
        reports.append({"device": name, "checks": device})
    if len(devices) > 1:
        found.append(check("android_device", "warn", f"{len(devices)} devices are connected", "Set ANDROID_SERIAL when running scripts/run-android.sh", "android"))
    else:
        found.append(check("android_device", "pass", "one phone is connected", area="android"))
    return found, reports


APPLE_PROBE = """
import FoundationModels
@main struct Probe { static func main() {
    if #available(macOS 26.0, *) {
        switch SystemLanguageModel.default.availability {
        case .available: print("available")
        case .unavailable(let reason): print("unavailable: \\(reason)")
        @unknown default: print("unavailable: unknown")
        }
    } else { print("unavailable: macOS 26 or later is required") }
} }
"""


def apple_model():
    CACHE.mkdir(parents=True, exist_ok=True)
    source, binary = CACHE / "apple-model-probe.swift", CACHE / "apple-model-probe"
    if not binary.exists() or not source.exists() or source.read_text() != APPLE_PROBE:
        source.write_text(APPLE_PROBE)
        code, out = run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], timeout=120)
        if code != 0:
            return "unavailable: the probe didn't compile (needs the macOS 26 SDK)"
    return run([str(binary)], timeout=20)[1] or "unavailable: no answer"


def macos_checks():
    found = []
    _, version = run(["sw_vers", "-productVersion"])
    parsed = version_tuple(version) or (0, 0, 0)
    found.append(check("macos_version", "pass" if parsed >= (14, 0, 0) else "fail", f"macOS {version}", "Orbit needs macOS 14 or later", "macos"))
    code, out = run(["swift", "--version"])
    swift = version_tuple(re.search(r"Swift version [\d.]+", out).group(0)) if code == 0 and re.search(r"Swift version [\d.]+", out) else None
    found.append(check("swift", "pass" if swift and swift >= (6, 0, 0) else "fail", f"Swift {'.'.join(map(str, swift))}" if swift else "Swift isn't installed", "Install Apple's command-line tools", "macos"))
    app = ROOT / "frontends/macos/dist/Orbit.app/Contents/MacOS/Orbit"
    if app.is_file():
        stale = newest_mtime("frontends/macos/Orbit", "shared/config") > app.stat().st_mtime
        found.append(check("mac_app_built", "warn" if stale else "pass", "Orbit.app is older than the source or shared config" if stale else "Orbit.app is built and current", "./scripts/run-macos.sh --build-only", "macos"))
    else:
        found.append(check("mac_app_built", "fail", "frontends/macos/dist/Orbit.app hasn't been built", "./scripts/run-macos.sh --build-only", "macos"))
    _, identities = run(["security", "find-identity", "-p", "codesigning", "-v"])
    stable = bool(os.getenv("ORBIT_SIGN_IDENTITY")) or "Orbit Local Signing" in identities
    found.append(check("mac_signing", "pass" if stable else "warn", "a stable signing identity is available, so permissions survive rebuilds" if stable else "builds are signed ad hoc, so macOS asks for Screen Recording and Microphone again after each build",
                       "Create the 'Orbit Local Signing' certificate (docs/getting-started/running.md#mac-permissions-after-a-rebuild)", "macos"))
    availability = apple_model()
    found.append(check("apple_model", "pass" if availability == "available" else "fail", f"Apple on-device model: {availability}",
                       "Needs macOS 26 with Apple Intelligence on (System Settings → Apple Intelligence & Siri)", "macos"))
    chrome = Path("/Applications/Google Chrome.app").exists()
    found.append(check("mac_chrome", "pass" if chrome else "warn", "Google Chrome is installed" if chrome else "Chrome isn't installed; Chrome actions won't open", "Install Google Chrome", "macos"))
    found.append(check("mac_permissions", "unknown", "Microphone and Screen Recording grants live in the TCC database, which this server can't read",
                       "If voice or screen fails, see docs/getting-started/running.md#mac-permissions-after-a-rebuild", "macos"))
    return found


# ---------------------------------------------------------------------------------------------------------------------
# Capabilities: what each client supports and the checks each feature needs. `demo` marks what the demo can't do without.
CAPABILITIES = [
    {"id": "voice_and_typing", "label": "Voice and typed chat with Gemini Live", "demo": True, "clients": {"web": ["node_version", "web_dependencies", "firebase_web_*"], "android": ["android_device", "device_authorized", "device_abi", "device_api", "orbit_installed", "firebase_android_*"], "macos": ["mac_app_built", "firebase_macos_*"]}},
    {"id": "account_sync", "label": "Reminders, tasks and cross-device sync", "demo": True, "clients": {"web": ["backend_up"], "android": ["android_device", "backend_up", "adb_reverse"], "macos": ["backend_up"]}},
    {"id": "memory", "label": "Memory across devices", "demo": False, "clients": {c: ["backend_up", "data_key"] for c in CLIENTS}},
    {"id": "device_commands", "label": "Device commands (show a card or open a page on another device)", "demo": False, "clients": {c: ["backend_up"] for c in CLIENTS}, "note": "Opening a page works only when the target is the Mac app."},
    {"id": "browser_automation", "label": "Orbit browser (browse_web)", "demo": False, "clients": {c: ["backend_up", "playwright_ready"] for c in CLIENTS}},
    {"id": "google_workspace", "label": "Gmail, Chat, Calendar, Docs, Sheets", "demo": False, "clients": {c: ["backend_up", "google_configured"] for c in CLIENTS}},
    {"id": "maps", "label": "Google Maps places, routes and weather", "demo": False, "clients": {c: ["backend_up", "maps_key"] for c in CLIENTS}},
    {"id": "screen_awareness", "label": "On-device screen awareness", "demo": False, "clients": {"web": ["chrome_desktop", "gemini_nano"], "android": ["device_abi", "screen_model"], "macos": ["apple_model"]}},
    {"id": "chrome_actions", "label": "Open Chrome, tabs and profiles", "demo": False, "clients": {"web": [], "android": ["phone_chrome"], "macos": ["mac_chrome"]}, "note": "Web can only show a tap-to-open card or hand off to the native app."},
    {"id": "background_voice", "label": "Background conversation and Hey Orbit wake word", "demo": False, "clients": {"android": ["orbit_installed"]}},
]


def collect(client):
    """Run the checks a client needs. Returns (checks, per-device reports)."""
    checks, devices = backend_checks() + firebase_checks(client), []
    if client == "web":
        checks += web_checks()
    elif client == "android":
        found, devices = android_checks(); checks += found
    else:
        checks += macos_checks()
    return checks, devices


def evaluate(client, checks):
    by_id = {item["id"]: item for item in checks}
    def matching(pattern):
        return [item for key, item in by_id.items() if (key.startswith(pattern[:-1]) if pattern.endswith("*") else key == pattern)]
    results = []
    for capability in CAPABILITIES:
        needs = capability["clients"].get(client)
        if needs is None:
            results.append({"id": capability["id"], "label": capability["label"], "supported": False, "status": "not_supported", "detail": f"Not available on {client}."})
            continue
        relevant = [item for pattern in needs for item in matching(pattern)]
        missing = [pattern for pattern in needs if not matching(pattern)]
        failed = [item for item in relevant if item["status"] == "fail"]
        unknown = [item for item in relevant if item["status"] == "unknown"] + [{"id": m, "detail": "not checked (no device?)"} for m in missing]
        status = "blocked" if failed else "unverified" if unknown else "ready"
        results.append({"id": capability["id"], "label": capability["label"], "supported": True, "demo": capability["demo"], "status": status,
                        **({"note": capability["note"]} if capability.get("note") else {}),
                        **({"blockedBy": [{"check": f["id"], "detail": f["detail"], "fix": f.get("fix")} for f in failed]} if failed else {}),
                        **({"unverified": [{"check": u["id"], "detail": u["detail"], "fix": u.get("fix")} for u in unknown]} if unknown and not failed else {})})
    return results


def readiness(client):
    checks, devices = collect(client)
    if client == "android" and devices:
        # Each phone is judged on its own checks, plus the shared ones.
        phones = []
        for device in devices:
            capabilities = evaluate(client, checks + device["checks"])
            phones.append(summary(client, capabilities, checks + device["checks"], device["device"]))
        return {"client": client, "devices": phones}
    return summary(client, evaluate(client, checks), checks)


def summary(client, capabilities, checks, device=None):
    blocking = [c for c in capabilities if c.get("demo") and c["status"] == "blocked"]
    degraded = [c["label"] for c in capabilities if c.get("supported") and not c.get("demo") and c["status"] != "ready"]
    return {"client": client, **({"device": device} if device else {}),
            "demoReady": not blocking and all(c["status"] == "ready" for c in capabilities if c.get("demo")),
            "blocking": [{"feature": c["label"], "reasons": c["blockedBy"]} for c in blocking],
            "featuresNotReady": degraded,
            "checks": [c for c in checks if c["status"] != "pass"], "passedChecks": [c["id"] for c in checks if c["status"] == "pass"]}


def declared_tools():
    """Tool names each client declares to Gemini, parsed from source by check-tool-parity.py."""
    try:
        parity = load_module("orbit_tool_parity", "check-tool-parity.py")
        return {"web": sorted(parity.web_declarations()), "android": sorted(parity.kotlin_declarations()), "macos": sorted(parity.swift_declarations())}
    except Exception as error:  # a parser error must not hide the rest of the answer
        return {"error": f"could not parse the declarations: {error}"}


def verification_report(kind="full"):
    folder = ROOT / ".cache/regression-evidence"
    reports = []
    for candidate in sorted(folder.glob(f"2*-{kind}-*.json")):
        try: reports.append((candidate, json.loads(candidate.read_text())))
        except ValueError: continue
    # A Stop-hook run that skipped every suite (nothing changed) has no results; report the newest run that ran checks.
    ran = [(path, data) for path, data in reports if data.get("checks")]
    if not ran:
        return {"status": "missing", "detail": f"No {kind} evidence report with results yet.", "fix": "python3 scripts/regression.py --all" if kind == "full" else "python3 scripts/regression.py --privacy"}
    path, data = ran[-1]
    later_empty = [d for p, d in reports if p.name > path.name and not d.get("checks")]
    regression = load_module("orbit_regression", "regression.py")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    changed = regression.changed_files()
    current = regression.fingerprint(changed) if changed else None
    same_tree = data["git"]["commit"] == head and data["git"].get("workingTreeFingerprint") == current
    age = time.time() - Path(path).stat().st_mtime
    return {
        "status": data["result"], "mode": data["mode"], "finishedAt": data["finishedAt"], "ageMinutes": round(age / 60),
        "commit": data["git"]["commit"][:12], "currentCommit": head[:12],
        "stale": not same_tree, "staleness": "The report matches the current commit and working tree." if same_tree else "The code changed since this report: its results may not apply to the current tree.",
        "summary": data["summary"],
        "checks": [{"label": c["label"], "kind": c["kind"], "ok": c["ok"], "seconds": c["durationSeconds"], **({"counts": {k: v for k, v in c.get("counts", {}).items() if k != "skipReasons"}} if c.get("counts") else {}),
                    **({"failure": c.get("failureOutput", [])[-12:]} if not c["ok"] else {})} for c in data["checks"]],
        "skipped": data["skipped"], "notCoveredByAnyAutomatedRun": data.get("notCoveredByAnyAutomatedRun", []),
        **({"laterRunsSkippedEverything": len(later_empty), "laterRunsNote": "Newer runs found no changed files since each suite last passed, so they ran nothing."} if later_empty else {}),
        "kinds": data.get("kinds", {}),
    }


# ---------------------------------------------------------------------------------------------------------------------
# MCP tools
def tool_check_demo_readiness(client="all"):
    clients = CLIENTS if client == "all" else (client,)
    return clean({"results": [readiness(name) for name in clients],
                  "note": "Every result comes from a check run just now. 'unknown' means this server can't observe it (Chrome's Nano state, macOS privacy grants); the fix says how to check by hand."})


def tool_get_client_capabilities(client="all"):
    clients = CLIENTS if client == "all" else (client,)
    tools = declared_tools()
    result = []
    for name in clients:
        checks, devices = collect(name)
        if name == "android" and devices:
            per_device = [{"device": d["device"], "capabilities": evaluate(name, checks + d["checks"])} for d in devices]
            result.append({"client": name, "declaredTools": tools.get(name, tools), "devices": per_device})
        else:
            result.append({"client": name, "declaredTools": tools.get(name, tools), "capabilities": evaluate(name, checks)})
    return clean({"results": result, "note": "Statuses: ready (every requirement checked and met), blocked (a requirement failed), unverified (a requirement can't be checked from here), not_supported (the client doesn't have this feature)."})


def tool_get_verification_report(kind="full"):
    return clean(verification_report(kind))


def use_backend_venv():
    """Started with any python3: switch to backend/.venv, which has the mcp package, so mcp.json needs no absolute path."""
    venv = ROOT / "backend/.venv/bin/python"
    if importlib.util.find_spec("mcp") is None and venv.exists() and Path(sys.executable).resolve() != venv.resolve():
        os.execv(str(venv), [str(venv), str(Path(__file__).resolve()), *sys.argv[1:]])
    if importlib.util.find_spec("mcp") is None:
        sys.exit("orbit-diagnostics needs the backend venv: cd backend && uv sync --extra dev")


def serve():
    use_backend_venv()
    from mcp.server.fastmcp import FastMCP
    from typing import Literal
    server = FastMCP("orbit-diagnostics", instructions=(
        "Read-only diagnostics for Orbit development. Use check_demo_readiness to explain why a client or connected phone "
        "can or can't run the demo, get_client_capabilities for per-feature requirements, and get_verification_report for the "
        "last regression evidence. Results are sanitised; quote the check IDs and fixes rather than guessing."))

    @server.tool()
    def check_demo_readiness(client: Literal["web", "android", "macos", "all"] = "all") -> dict:
        """Run real checks now and report whether each client (and each connected Android phone) can run the Orbit demo. Blocking problems come first, each with a fix."""
        return tool_check_demo_readiness(client)

    @server.tool()
    def get_client_capabilities(client: Literal["web", "android", "macos", "all"] = "all") -> dict:
        """List what a client supports, which checks each feature needs, whether they're met on this machine or phone, and the tools the client declares to Gemini."""
        return tool_get_client_capabilities(client)

    @server.tool()
    def get_verification_report(kind: Literal["full", "privacy"] = "full") -> dict:
        """Return the last regression (full) or screen privacy evidence report: commands, results, durations, skipped checks, mocked versus real, and whether the code changed since."""
        return tool_get_verification_report(kind)

    server.run()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", choices=[*CLIENTS, "all"], help="print check_demo_readiness for a client and exit")
    parser.add_argument("--capabilities", choices=[*CLIENTS, "all"], help="print get_client_capabilities and exit")
    parser.add_argument("--report", choices=["full", "privacy"], help="print get_verification_report and exit")
    args = parser.parse_args()
    if args.check:
        print(json.dumps(tool_check_demo_readiness(args.check), indent=1))
    elif args.capabilities:
        print(json.dumps(tool_get_client_capabilities(args.capabilities), indent=1))
    elif args.report:
        print(json.dumps(tool_get_verification_report(args.report), indent=1))
    else:
        serve()


if __name__ == "__main__":
    main()

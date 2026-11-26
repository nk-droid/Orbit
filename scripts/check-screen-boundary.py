#!/usr/bin/env python3
"""Static privacy boundary for local screen awareness on web, Android and macOS.

Screen images, OCR text, the local question and the local answer must stay on the device. This check reads the source
of all three clients and fails when:

  1. screen code uses a network client, a logger, or stores private values (persistent storage may hold only settings);
  2. screen code imports or calls the cloud conversation, memory, or backend clients;
  3. the screen tool's result (what the cloud model receives) references the answer, question, frame or OCR text;
  4. code outside the screen modules reads a screen member that isn't on the reviewed allowlist (for example `.answer`).

Each rule is first run against a known-bad snippet, so a rule that stops matching fails loudly instead of passing.
It is a static check: it complements, and doesn't replace, the runtime canary check (frontends/web/scripts/check-screen-canary.mjs).

  python3 scripts/check-screen-boundary.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB, ANDROID, MACOS = "frontends/web/src", "frontends/android/app/src/main/kotlin/com/orbit/app", "frontends/macos/Orbit"

SCREEN_FILES = {
    "web": [f"{WEB}/lib/screen-awareness.ts", f"{WEB}/lib/screen-policy.ts", f"{WEB}/lib/nano-vision.ts", f"{WEB}/lib/local-speaker.ts", f"{WEB}/app/ScreenAwareness.tsx"],
    "android": [f"{ANDROID}/{name}.kt" for name in ("ScreenAwareness", "ScreenAwarenessPanel", "ScreenCaptureConsentActivity", "ScreenCaptureService", "ScreenPolicy", "LocalScreenModel", "NanoVision", "LocalSpeaker")],
    "macos": sorted(str(path.relative_to(ROOT)) for path in (ROOT / MACOS / "Features/Screen").glob("*.swift")),
}
PRIVATE = r"\b(answer|question|prompt|ocr|jpeg|pixels|frame|bytes|result|recognized)\b"
CLOUD_MODULES = "live-voice|use-live-voice|memory|memory-extract|conversation|workspace|tasks|device|device-commands|browser-session|maps|reminders|firebase|workflows|task-cards|location"
SINKS = {
    "web": [
        ("network client", r"\bfetch\s*\(|XMLHttpRequest|new\s+WebSocket|sendBeacon|EventSource"),
        ("logging", r"\bconsole\.\w+"),
        ("browser storage", r"\b(sessionStorage|indexedDB|caches\.open)\b"),
        ("cloud or sync module", rf"from\s+'(\.\.?/)+(lib/)?({CLOUD_MODULES})'"),
        ("hybrid runner", r"hybrid-task|hybrid-firebase|runHybrid"),
        ("inference mode other than ONLY_ON_DEVICE", r"PREFER_ON_DEVICE|PREFER_IN_CLOUD|ONLY_IN_CLOUD"),
    ],
    "android": [
        ("network client", r"HttpURLConnection|openConnection|OkHttp|Retrofit|\bSocket\(|\bURL\("),
        ("logging", r"\bLog\.[vdiwe]\(|\bprintln\(|printStackTrace"),
        ("persistent text storage", r"\.putString(Set)?\(|openFileOutput|\.writeText\("),
        ("cloud or sync client", r"\b(MemoryStore|ConversationLog|MemoryModel|LiveSession|sendFunctionResponse|BackendClient|TaskStore|WorkspaceStore|FirebaseFirestore|FirebaseDatabase)\b"),
        ("hybrid runner", r"\bHybridTask\b|\bOnDeviceConfig\b"),
        ("inference mode other than ONLY_ON_DEVICE", r"PREFER_ON_DEVICE|PREFER_IN_CLOUD|ONLY_IN_CLOUD"),
    ],
    "macos": [
        ("network client", r"\bURLSession\b|\bURLRequest\b|NWConnection|\bdataTask\("),
        ("logging", r"\bprint\(|\bNSLog\(|\bos_log\(|\bLogger\(|\bdebugPrint\(|\bdump\("),
        ("file write", r"\.write\(to:|createFile\(atPath"),
        ("cloud or sync client", r"\b(MemoryStore|ConversationLog|VoiceSession|LiveSession|sendContent|sendFunctionResponses|TaskStore|WorkspaceStore)\b"),
        ("hybrid runner", r"\bHybridTask\b|\bHybridModel\b|\bgeminiModel\(|\bgenerativeModel\("),
        ("inference mode other than ONLY_ON_DEVICE", r"preferOnDevice|preferInCloud|onlyInCloud"),
    ],
}
# Reviewed exceptions: (file suffix, exact text that must appear on the line, how many times it may appear).
ALLOWED = [
    # The pinned public model download. The URL is built only from shared/config/screen-awareness.json; no frame or answer is sent.
    ("LocalScreenModel.kt", 'val connection = URL(url).openConnection()', 1),
    # Gemini Nano through Firebase AI Logic for screen frames: only ONLY_ON_DEVICE, and NanoVision also rejects any answer whose
    # inferenceSource isn't ON_DEVICE. Its own model instance; the hybrid runner (HybridTask) is still forbidden here.
    ("NanoVision.kt", 'onDeviceConfig = com.google.firebase.ai.OnDeviceConfig(mode = InferenceMode.ONLY_ON_DEVICE,', 1),
]
STORAGE_LINES = r"localStorage|SharedPreferences|\.edit\(\)|UserDefaults"
# Tool-result builders: what the cloud model receives from the screen tool.
TOOL_FUNCTIONS = {"web": (f"{WEB}/lib/screen-awareness.ts", r"\brequest\(args: Record<string, unknown>\)", "return"),
                  "android": (f"{ANDROID}/ScreenAwareness.kt", r"fun request\(args: JSONObject\)", "put"),
                  "macos": (f"{MACOS}/Features/Screen/ScreenAwareness.swift", r"func tool\(_ args: \[String: Any\]\)", "return")}
# Members of the screen object that code outside the screen modules may read or call.
CONSUMERS = {
    "web": (r"\bscreen(?:State)?\??\.(\w+)(?:\(\))?(?:\.(\w+))?", {"request", "privateMode", "stop", "dispose", "subscribe", "snapshot", "approved", "ready", "phase"}),
    "android": (r"\bscreen\??\.(\w+)()", {"phase", "privateMode", "request", "sessionApproved", "stop", "modelSelected", "pauseCloud", "getString", "group", "groupActions"}),  # group/groupActions: approve or reject signals into the screen module; nothing comes back
    "macos": (r"\b(?:screen\??|ScreenAwareness\.shared)\.(\w+)()", {"activate", "approved", "attachWindow", "detachWindow", "phase", "privateMode", "sourceLost", "stop", "tool", "ready", "previewVoice", "voiceID", "declaration", "instruction", "answerConsent"}),  # answerConsent: a yes or no into the screen module; returns nothing
}
SOURCE_ROOTS = {"web": (WEB, (".ts", ".tsx")), "android": (ANDROID, (".kt",)), "macos": (MACOS, (".swift",))}


def strip_strings(line):
    """Drop string literal contents so user-facing text like "local answers stay here" isn't read as code."""
    return re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`", '""', line)


def strip_comments(line):
    return re.sub(r"//.*$", "", line) if not line.lstrip().startswith(("*", "/*")) else ""


def body(text, start_pattern):
    """The brace-balanced body that follows the first match of start_pattern (or None)."""
    match = re.search(start_pattern, text)
    if not match:
        return None
    opening = text.find("{", match.end()); depth = 0
    for index in range(opening, len(text)):
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if depth == 0:
            return text[opening:index + 1]
    return None


def sink_findings(client, path, text):
    found = []
    allowed = {needle: limit for suffix, needle, limit in ALLOWED if path.endswith(suffix)}
    used = {needle: 0 for needle in allowed}
    for number, raw in enumerate(text.splitlines(), 1):
        line = strip_comments(raw)
        if not line.strip():
            continue
        exempt = next((needle for needle in allowed if needle in line), None)
        if exempt:
            used[exempt] += 1
            continue
        for label, pattern in SINKS[client]:
            if re.search(pattern, strip_strings(line) if label != "cloud or sync module" else line):
                found.append(f"{path}:{number}: {label} in screen code: {raw.strip()[:140]}")
        if re.search(STORAGE_LINES, line) and re.search(PRIVATE, strip_strings(line), re.I):
            found.append(f"{path}:{number}: private value next to persistent storage: {raw.strip()[:140]}")
        if client == "web" and "localStorage" in line and not re.search(r"readAloudKey|typeof localStorage", line):
            found.append(f"{path}:{number}: browser storage other than the read-aloud setting: {raw.strip()[:140]}")
    for needle, count in used.items():
        if count > allowed[needle]:
            found.append(f"{path}: reviewed exception used {count} times (allowed {allowed[needle]}): {needle}")
    return found


def tool_findings(client, path, text):
    _, pattern, style = TOOL_FUNCTIONS[client]
    code = body(text, pattern)
    if code is None:
        return [f"{path}: could not find the screen tool function ({pattern}); update TOOL_FUNCTIONS in this script"]
    found = []
    if style == "put":
        for match in re.finditer(r'\.put\(\s*"([^"]+)"\s*,\s*((?:[^()]|\([^()]*\))*)\)', code):
            if re.search(PRIVATE, strip_strings(match.group(2)), re.I):
                found.append(f"{path}: the screen tool result puts a private value in \"{match.group(1)}\": {match.group(0)[:120]}")
    else:
        for statement in re.findall(r"return\s*[\[{][^\n]*", code):
            if re.search(PRIVATE, strip_strings(statement), re.I):
                found.append(f"{path}: the screen tool returns a private value: {statement.strip()[:140]}")
    return found


def consumer_findings(client, files, read):
    pattern, allowed = CONSUMERS[client]
    root, suffixes = SOURCE_ROOTS[client]
    screen_files = set(files)
    found = []
    for path in sorted(p for p in (ROOT / root).rglob("*") if p.suffix in suffixes):
        relative = str(path.relative_to(ROOT))
        if relative in screen_files or "/.build/" in relative:
            continue
        for number, raw in enumerate(read(relative).splitlines(), 1):
            for match in re.finditer(pattern, strip_comments(raw)):
                members = [member for member in match.groups() if member]
                for member in members:
                    if member not in allowed:
                        found.append(f"{relative}:{number}: reads screen.{member}, which isn't on the reviewed list; private values must stay in the screen modules (add it to CONSUMERS only if it can't carry screen content)")
    return found


def self_test():
    """Every rule must catch a known leak, or the real run below proves nothing."""
    bad = {
        "web": "fetch('/api/x', { body: answer })\nconsole.log(answer)\nimport { MemoryStore } from './memory'\nlocalStorage.setItem('last', answer)\nimport { runHybrid } from './hybrid-task'\nmode: InferenceMode.PREFER_ON_DEVICE",
        "android": 'Log.d("orbit", answer)\nval c = URL(u).openConnection()\nprefs.edit().putString("last", answer).apply()\nmemory: MemoryStore\nHybridTask.run(answer)\nInferenceMode.PREFER_ON_DEVICE',
        "macos": 'print(answer)\nURLSession.shared.dataTask(with: request)\nUserDefaults.standard.set(answer, forKey: "x")\nVoiceSession.shared\nHybridTask.run(answer)\nlet m = ai.generativeModel(modelName: "x")\nlet mode = HybridMode.preferOnDevice',
    }
    for client, snippet in bad.items():
        found = sink_findings(client, f"self-test.{client}", snippet)
        labels = {label for label, _ in SINKS[client] if any(label in item for item in found)}
        missing = {label for label, _ in SINKS[client] if label not in ("browser storage", "persistent text storage", "file write")} - labels
        assert not missing and any("private value" in item for item in found), f"self-test: {client} sink rules missed {missing or 'storage'}"
    leaky = {"web": "request(args: Record<string, unknown>): object {\n  return { status: 'ok', answer: this.state.answer }\n}",
             "android": 'fun request(args: JSONObject): JSONObject = try {\n JSONObject().put("status", phase).put("last", answer)\n}',
             "macos": 'func tool(_ args: [String: Any]) -> [String: Any] {\n return ["status": phase, "last": answer]\n}'}
    for client, snippet in leaky.items():
        assert tool_findings(client, "self-test", snippet), f"self-test: {client} tool-result rule missed a leak"
    clean = "request(args: Record<string, unknown>): object {\n  return { status: 'ok', message: 'Local answers stay in the panel.' }\n}"
    assert not tool_findings("web", "self-test", clean), "self-test: text inside string literals must not count"
    pattern, allowed = CONSUMERS["web"]
    assert "answer" not in allowed and re.search(pattern, "x = screen.snapshot().answer").groups()[-1] == "answer", "self-test: consumer rule must see snapshot().answer"


def main():
    self_test()
    cache = {}
    def read(relative):
        if relative not in cache:
            cache[relative] = (ROOT / relative).read_text(encoding="utf-8")
        return cache[relative]
    findings, checked = [], 0
    for client, files in SCREEN_FILES.items():
        for path in files:
            if not (ROOT / path).exists():
                findings.append(f"{path}: listed screen file is missing; update SCREEN_FILES"); continue
            findings += sink_findings(client, path, read(path)); checked += 1
        findings += tool_findings(client, TOOL_FUNCTIONS[client][0], read(TOOL_FUNCTIONS[client][0]))
        findings += consumer_findings(client, files, read)
    if findings:
        print("ORBIT_SCREEN_BOUNDARY_CHECK failed:\n  " + "\n  ".join(findings))
        return 1
    print(f"ORBIT_SCREEN_BOUNDARY_CHECK success: {checked} screen files on web, Android and macOS use no network client (except the pinned model download), logger, cloud or memory client, or storage for private values; the screen tool result carries no answer, question or frame; code outside the screen modules reads only reviewed members. Rule self-test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

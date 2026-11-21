#!/usr/bin/env python3
"""Run native cloud-voice or local microphone diagnostics without credential output."""

from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
BINARY = ROOT / "frontends/macos/dist/Orbit.app/Contents/MacOS/Orbit"


def main():
    if not BINARY.is_file():
        print("Build Orbit first with ./scripts/run-macos.sh --build-only.", file=sys.stderr)
        return 1
    audio_only = "--audio" in sys.argv[1:]
    auth_only = "--auth" in sys.argv[1:]
    kind = "many-charts" if "--many-charts" in sys.argv[1:] else "chart" if "--chart" in sys.argv[1:] else "sustained" if "--sustained" in sys.argv[1:] else "cards" if "--cards" in sys.argv[1:] else "typed" if "--typed" in sys.argv[1:] else "auth" if auth_only else "audio" if audio_only else "voice"
    marker = f"ORBIT_{kind.upper().replace('-', '_')}_CHECK "
    timeout_seconds = 180 if kind == "many-charts" else 100 if kind == "sustained" else 45
    try:
        result = subprocess.run(
            [str(BINARY), f"--check-{kind}"],
            capture_output=True, text=True, timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        advice = "Check the local Auth emulator and keychain prompts." if auth_only else "Check the microphone device and permission." if audio_only else "Check network access and retry."
        print(f"Native {kind} check timed out after {timeout_seconds} seconds. {advice}", file=sys.stderr)
        return 1
    # Firebase debug logs can include secrets. Only surface our diagnostic result,
    # with common credential formats redacted even inside server error messages.
    messages = [line for line in result.stdout.splitlines() if line.startswith(marker)]
    for line in messages:
        line = re.sub(r"(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", "[redacted]", line)
        line = re.sub(r"AIza[\w-]+|eyJ[\w-]+\.[\w-]+\.[\w-]+", "[redacted]", line)
        print(line)
    if not messages:
        print(f"Native voice check exited with status {result.returncode} before reporting a result.", file=sys.stderr)
    return result.returncode or (0 if any(" success:" in line for line in messages) else 1)


if __name__ == "__main__":
    sys.exit(main())

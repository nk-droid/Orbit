#!/usr/bin/env bash
set -euo pipefail
ORBIT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MACOS_DIR="$ORBIT_ROOT/frontends/macos"
APP_DIR="$MACOS_DIR/dist/Orbit.app"
export CLANG_MODULE_CACHE_PATH="$MACOS_DIR/.build/ModuleCache"
export SWIFTPM_MODULECACHE_OVERRIDE="$MACOS_DIR/.build/ModuleCache"

swift build --package-path "$MACOS_DIR" --cache-path "$MACOS_DIR/.build/cache" --configuration debug
BIN_DIR="$(swift build --package-path "$MACOS_DIR" --cache-path "$MACOS_DIR/.build/cache" --configuration debug --show-bin-path)"
mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources"
cp "$BIN_DIR/Orbit" "$APP_DIR/Contents/MacOS/Orbit"
cp "$ORBIT_ROOT/shared/design/Orbit.icns" "$APP_DIR/Contents/Resources/Orbit.icns"
cp "$MACOS_DIR/Support/Info.plist" "$APP_DIR/Contents/Info.plist"
cp "$MACOS_DIR/Support/GoogleService-Info.plist" "$APP_DIR/Contents/Resources/GoogleService-Info.plist"
cp "$MACOS_DIR/Support/FirebaseDebug.plist" "$APP_DIR/Contents/Resources/FirebaseDebug.plist"
cp "$ORBIT_ROOT/shared/config/voice.json" "$APP_DIR/Contents/Resources/Voice.json"
cp "$ORBIT_ROOT/shared/design/glass.json" "$APP_DIR/Contents/Resources/Glass.json"
cp "$ORBIT_ROOT/shared/config/service.json" "$APP_DIR/Contents/Resources/Service.json"
cp "$ORBIT_ROOT/shared/config/reminder-tool.json" "$APP_DIR/Contents/Resources/ReminderTool.json"
cp "$ORBIT_ROOT/shared/config/workspace-tool.json" "$APP_DIR/Contents/Resources/WorkspaceTool.json"
cp "$ORBIT_ROOT/shared/config/card-tool.json" "$APP_DIR/Contents/Resources/CardTool.json"
cp "$ORBIT_ROOT/shared/config/browser-tool.json" "$APP_DIR/Contents/Resources/BrowserTool.json"
cp "$ORBIT_ROOT/shared/config/browser-automation.json" "$APP_DIR/Contents/Resources/BrowserAutomation.json"
cp "$ORBIT_ROOT/shared/config/workflows.json" "$APP_DIR/Contents/Resources/Workflows.json"
cp "$ORBIT_ROOT/shared/config/card-layout.json" "$APP_DIR/Contents/Resources/CardLayout.json"
cp "$ORBIT_ROOT/shared/config/task-tool.json" "$APP_DIR/Contents/Resources/TaskTool.json"
cp "$ORBIT_ROOT/shared/config/device-tool.json" "$APP_DIR/Contents/Resources/DeviceTool.json"
cp "$ORBIT_ROOT/shared/config/memory-tool.json" "$APP_DIR/Contents/Resources/MemoryTool.json"
cp "$ORBIT_ROOT/shared/config/hybrid-tasks.json" "$APP_DIR/Contents/Resources/HybridTasks.json"
cp "$ORBIT_ROOT/shared/config/screen-awareness.json" "$APP_DIR/Contents/Resources/ScreenAwareness.json"
cp "$ORBIT_ROOT/shared/config/setup-tool.json" "$APP_DIR/Contents/Resources/SetupTool.json"
cp "$ORBIT_ROOT/shared/config/maps.json" "$APP_DIR/Contents/Resources/Maps.json"
cp "$ORBIT_ROOT/shared/config/workspace-intents.json" "$APP_DIR/Contents/Resources/WorkspaceIntents.json"
cp "$ORBIT_ROOT/shared/config/notion-tool.json" "$APP_DIR/Contents/Resources/NotionTool.json"
cp "$ORBIT_ROOT/shared/config/notion-intents.json" "$APP_DIR/Contents/Resources/NotionIntents.json"
cp "$ORBIT_ROOT/shared/config/notion-tools.json" "$APP_DIR/Contents/Resources/NotionTools.json"
cp "$ORBIT_ROOT/shared/config/github-tool.json" "$APP_DIR/Contents/Resources/GitHubTool.json"
cp "$ORBIT_ROOT/shared/config/github-intents.json" "$APP_DIR/Contents/Resources/GitHubIntents.json"
cp "$ORBIT_ROOT/shared/config/github-tools.json" "$APP_DIR/Contents/Resources/GitHubTools.json"
cp "$ORBIT_ROOT/shared/config/account-journey.json" "$APP_DIR/Contents/Resources/AccountJourney.json"
cp "$ORBIT_ROOT/shared/config/parallel.json" "$APP_DIR/Contents/Resources/Parallel.json"
cp "$ORBIT_ROOT/shared/config/rich-text.json" "$APP_DIR/Contents/Resources/RichText.json"
mkdir -p "$APP_DIR/Contents/Resources/Fonts"
cp "$ORBIT_ROOT/shared/design/fonts/"* "$APP_DIR/Contents/Resources/Fonts/"
# macOS ties Screen Recording, Microphone and keychain grants to the signature. An ad-hoc signature ("-") changes
# on every build, so earlier grants stop matching. Sign with a stable identity when one exists:
# ORBIT_SIGN_IDENTITY, else a certificate named "Orbit Local Signing" in the login keychain (see docs/getting-started/running.md).
IDENTITY="${ORBIT_SIGN_IDENTITY:-}"
if [[ -z "$IDENTITY" ]] && security find-identity -p codesigning 2>/dev/null | grep -q '"Orbit Local Signing"'; then IDENTITY="Orbit Local Signing"; fi
if [[ -n "$IDENTITY" ]]; then
    codesign --force --sign "$IDENTITY" "$APP_DIR"
    printf 'Signed with "%s"; macOS permissions carry over between builds.\n' "$IDENTITY"
else
    codesign --force --sign - "$APP_DIR"
    printf 'Signed ad hoc. macOS permissions (screen, microphone, keychain) must be granted again after each build; see docs/getting-started/running.md.\n'
fi

# Register the explicit, user-confirmed web-to-native browser handoff, even for --build-only.
LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
if [[ -x "$LSREGISTER" ]]; then "$LSREGISTER" -f "$APP_DIR"; fi

printf 'Built %s\n' "$APP_DIR"
if [[ "${1:-}" == "--check-many-charts" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py" --many-charts
elif [[ "${1:-}" == "--check-chart" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py" --chart
elif [[ "${1:-}" == "--check-sustained" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py" --sustained
elif [[ "${1:-}" == "--check-cards" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py" --cards
elif [[ "${1:-}" == "--check-typed" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py" --typed
elif [[ "${1:-}" == "--check-voice" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py"
elif [[ "${1:-}" == "--check-prompt-voice" ]]; then
    "$APP_DIR/Contents/MacOS/Orbit" --check-prompt-voice
elif [[ "${1:-}" == "--check-auth" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py" --auth
elif [[ "${1:-}" == "--check-audio" ]]; then
    python3 "$ORBIT_ROOT/scripts/check-macos-voice.py" --audio
elif [[ "${1:-}" != "--build-only" ]]; then
    # A running Orbit keeps its old executable and bundled config: quit it so the new build is the one that opens.
    if pgrep -x Orbit >/dev/null; then
        printf 'Quitting the running Orbit so this build loads...\n'
        osascript -e 'tell application id "com.orbit.macos" to quit' >/dev/null 2>&1 || true
        for _ in $(seq 1 20); do pgrep -x Orbit >/dev/null || break; sleep 0.5; done
        if pgrep -x Orbit >/dev/null; then pkill -x Orbit; sleep 1; fi
    fi
    open "$APP_DIR"
fi

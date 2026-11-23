#!/usr/bin/env bash
# Update every Orbit client (and the backend) to the code in this checkout, including apps that are already running.
#   ./scripts/update-apps.sh                  # backend, web, macOS and Android
#   ./scripts/update-apps.sh --mac --android  # only the named parts
#   ./scripts/update-apps.sh --no-launch      # build and install, but don't (re)open the apps
# macOS: a running Orbit keeps its old executable and bundled config, so it is quit, rebuilt and reopened.
# Android: built, reinstalled (which stops the old process) and reopened on the one connected device; build only when none is.
# Web: Vite reloads code by itself; dependencies are installed when package-lock.json changed. Refresh the tab.
# Backend: uvicorn --reload only watches Python files, so a running backend is nudged to reload shared/config changes too.
# Nothing here starts a long-running server; use run-backend.sh and run-web.sh for that.
set -uo pipefail
ORBIT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="$ORBIT_ROOT/frontends/macos/dist/Orbit.app"
BUNDLE_ID="com.orbit.macos"
usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; }
want_mac=0 want_android=0 want_web=0 want_backend=0 launch=1 any=0
for arg in "$@"; do
    case "$arg" in
        --mac|--macos) want_mac=1; any=1 ;;
        --android) want_android=1; any=1 ;;
        --web) want_web=1; any=1 ;;
        --backend) want_backend=1; any=1 ;;
        --no-launch) launch=0 ;;
        --help|-h) usage; exit 0 ;;
        *) printf 'Unknown option: %s\n\n' "$arg" >&2; usage >&2; exit 2 ;;
    esac
done
if [[ "$any" == 0 ]]; then want_mac=1; want_android=1; want_web=1; want_backend=1; fi
results=()
note() { results+=("$1"); }
listening() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
step() { printf '\n== %s ==\n' "$1"; }

if [[ "$want_backend" == 1 ]]; then
    step "Backend"
    cd "$ORBIT_ROOT/backend"
    if [[ ! -d .venv || pyproject.toml -nt .venv || ( -f uv.lock && uv.lock -nt .venv ) ]]; then
        if uv sync --extra dev >/dev/null 2>&1; then  # keep the test tools (pytest, hypothesis) the regression suite needs
            touch .venv; printf 'Python dependencies synced.\n'; else note "backend: uv sync failed; run it in backend/ to see why"; fi
    fi
    if listening 8000; then
        # --reload watches .py files only; touching the entry point reloads the app, which re-reads shared/config.
        touch "$ORBIT_ROOT/backend/src/orbit/main.py"
        note "backend: reloaded the running server on :8000"
    else
        note "backend: not running; start it with ./scripts/run-backend.sh"
    fi
fi

if [[ "$want_web" == 1 ]]; then
    step "Web"
    cd "$ORBIT_ROOT/frontends/web"
    if [[ ! -f node_modules/.package-lock.json || package-lock.json -nt node_modules/.package-lock.json ]]; then
        if npm install --no-audit --no-fund >/dev/null 2>&1; then printf 'npm dependencies installed.\n'; else note "web: npm install failed; run it in frontends/web to see why"; fi
    fi
    if listening 5173; then note "web: Vite on :5173 serves the new code; refresh the browser tab (Cmd+Shift+R)"
    elif npm run -s build >/dev/null 2>&1; then note "web: build passes; start it with ./scripts/run-web.sh"
    else note "web: build FAILED; run 'npm run build' in frontends/web"; fi
fi

if [[ "$want_mac" == 1 ]]; then
    step "macOS"
    was_running=0
    if pgrep -f "$APP_DIR/Contents/MacOS/Orbit" >/dev/null || pgrep -x Orbit >/dev/null; then
        was_running=1
        printf 'Quitting the running Orbit so the new build loads...\n'
        osascript -e "tell application id \"$BUNDLE_ID\" to quit" >/dev/null 2>&1 || true
        for _ in $(seq 1 20); do pgrep -x Orbit >/dev/null || break; sleep 0.5; done
        if pgrep -x Orbit >/dev/null; then pkill -x Orbit; sleep 1; fi
    fi
    if "$ORBIT_ROOT/scripts/run-macos.sh" --build-only </dev/null; then
        if [[ "$launch" == 1 ]]; then open "$APP_DIR"; note "macOS: rebuilt and $( [[ $was_running == 1 ]] && echo reopened || echo opened ) Orbit"
        else note "macOS: rebuilt (not opened: --no-launch)"; fi
    else
        note "macOS: build FAILED; see the output above"
    fi
fi

if [[ "$want_android" == 1 ]]; then
    step "Android"
    export ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
    ADB="$ANDROID_HOME/platform-tools/adb"
    devices=0
    if [[ -x "$ADB" ]]; then devices="$("$ADB" devices | awk 'NR > 1 && $2 == "device"' | wc -l | tr -d ' ')"; fi
    if [[ "$launch" == 1 && ( "$devices" == 1 || -n "${ANDROID_SERIAL:-}" ) ]]; then
        # Installing over the old APK stops the running app; run-android.sh then forwards :8000 and reopens it.
        if "$ORBIT_ROOT/scripts/run-android.sh" </dev/null; then note "android: rebuilt, reinstalled and reopened on the device"
        else note "android: build or install FAILED; see the output above"; fi
    else
        if "$ORBIT_ROOT/scripts/run-android.sh" --build-only </dev/null; then
            if [[ "$devices" -gt 1 ]]; then note "android: built; $devices devices connected, set ANDROID_SERIAL to choose one"
            elif [[ "$launch" == 0 ]]; then note "android: built (not installed: --no-launch)"
            else note "android: built; no device connected, so nothing was installed"; fi
        else note "android: build FAILED; see the output above"; fi
    fi
fi

printf '\n== Summary ==\n'
failed=0
for line in "${results[@]}"; do printf -- '- %s\n' "$line"; [[ "$line" == *FAILED* ]] && failed=1; done
exit "$failed"

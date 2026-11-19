#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s [--build-only | --help]\n' "$0"
    printf 'Build, install, forward API port 8000, and open Orbit on one Android device connected over USB or Wi-Fi.\n'
    printf 'Set ANDROID_SERIAL to choose a device when more than one is connected.\n'
}

MODE=run
if [[ "$#" -gt 1 ]]; then
    usage >&2
    exit 2
fi
case "${1:-}" in
    --help|-h) usage; exit 0 ;;
    --build-only) MODE=build ;;
    "") ;;
    *) usage >&2; exit 2 ;;
esac

ORBIT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ANDROID_PROJECT="$ORBIT_ROOT/frontends/android"
export ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-$ANDROID_PROJECT/.cache/gradle}"

if ! command -v java >/dev/null || ! java -version >/dev/null 2>&1; then
    printf 'A JDK is required. See %s/docs/platforms/android/android-vscode.md.\n' "$ORBIT_ROOT" >&2
    exit 1
fi
if [[ ! -f "$ANDROID_HOME/platforms/android-36/android.jar" || ! -d "$ANDROID_HOME/build-tools/36.0.0" ]]; then
    printf 'Install SDK Platform 36 and Build Tools 36.0.0 under %s.\n' "$ANDROID_HOME" >&2
    printf 'Command-line setup: %s/docs/platforms/android/android-vscode.md\n' "$ORBIT_ROOT" >&2
    exit 1
fi

ADB="$ANDROID_HOME/platform-tools/adb"
device_serial="${ANDROID_SERIAL:-}"
if [[ "$MODE" == run ]]; then
    if [[ ! -x "$ADB" ]]; then
        printf 'Install Android SDK Platform Tools (adb) first.\n' >&2
        exit 1
    fi
    if [[ -z "$device_serial" ]]; then
        device_list="$("$ADB" devices)"
        device_count=0
        while read -r candidate device_state device_details; do
            if [[ "$device_state" == device ]]; then
                device_serial="$candidate"
                device_count=$((device_count + 1))
            fi
        done <<< "$device_list"
        if [[ "$device_count" -ne 1 ]]; then
            printf 'Connect and authorize one Android device, or set ANDROID_SERIAL to choose one.\n' >&2
            printf '%s\n' "$device_list" >&2
            exit 1
        fi
    fi
    if [[ "$("$ADB" -s "$device_serial" get-state)" != device ]]; then
        printf 'The selected Android device is not ready. Check USB authorization or Wi-Fi pairing and connection.\n' >&2
        exit 1
    fi
fi

cd "$ANDROID_PROJECT"
./gradlew --no-daemon --max-workers=1 --console=plain :app:assembleDebug
APK="$ANDROID_PROJECT/app/build/outputs/apk/debug/app-debug.apk"
printf 'Built %s\n' "$APK"

if [[ "$MODE" == run ]]; then
    printf 'Installing Orbit on the selected Android device...\n'
    if install_output="$("$ADB" -s "$device_serial" install -r "$APK" 2>&1)"; then
        printf '%s\n' "$install_output"
    else
        install_status=$?
        printf '%s\n' "$install_output" >&2
        if [[ "$install_output" == *"not enough space"* || "$install_output" == *"INSTALL_FAILED_INSUFFICIENT_STORAGE"* ]]; then
            printf '\nOrbit built successfully, but the phone has insufficient internal storage for installation.\n' >&2
            printf 'On the phone, open Settings > Device care > Storage and free some space.\n' >&2
            printf 'Aim for around 2 GB free as a practical target, then rerun ./scripts/run-android.sh.\n' >&2
            printf 'Current phone storage:\n' >&2
            "$ADB" -s "$device_serial" shell df -h /data >&2 || true
        fi
        exit "$install_status"
    fi
    "$ADB" -s "$device_serial" reverse tcp:8000 tcp:8000
    "$ADB" -s "$device_serial" shell am start -n com.orbit.app/.MainActivity
    printf 'Orbit opened on the selected Android device.\n'
    printf 'Local backend access is forwarded over adb on port 8000.\n'
fi

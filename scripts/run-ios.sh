#!/usr/bin/env bash
# Orbit for iPhone and iPad (spec: .kiro/specs/hybrid-inference Requirement 9, guide: docs/platforms/ios/README.md).
#   ./scripts/run-ios.sh                 build, install and launch on an iOS Simulator (booted one, else an iPhone)
#   ./scripts/run-ios.sh --build-only    build for the iOS Simulator only
#   ./scripts/run-ios.sh --device        build, install and launch on the connected iPhone or iPad (needs ORBIT_IOS_TEAM)
# Environment:
#   ORBIT_IOS_TEAM       Apple developer team ID for device signing (Xcode → Settings → Accounts)
#   ORBIT_IOS_BUNDLE_ID  bundle ID (default com.orbit.ios; must match the Firebase iOS app)
#   ORBIT_IOS_BACKEND    API base for a real device, e.g. http://192.168.1.20:8000/api (the simulator uses 127.0.0.1)
#   ORBIT_IOS_SIMULATOR  simulator name to use (default: the booted one, else the first available iPhone)
# Needs Xcode 26+ (not just the Command Line Tools) and XcodeGen (brew install xcodegen).
set -euo pipefail
usage() { sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; }
MODE=simulator BUILD_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --build-only) BUILD_ONLY=1 ;;
        --device) MODE=device ;;
        --help|-h) usage; exit 0 ;;
        *) printf 'Unknown option: %s\n\n' "$arg" >&2; usage >&2; exit 2 ;;
    esac
done
ORBIT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
IOS_DIR="$ORBIT_ROOT/frontends/ios"
BUILD_DIR="$IOS_DIR/Build"
RESOURCES="$BUILD_DIR/Resources"
export ORBIT_IOS_BUNDLE_ID="${ORBIT_IOS_BUNDLE_ID:-com.orbit.ios}" ORBIT_IOS_TEAM="${ORBIT_IOS_TEAM:-}"
fail() { printf '%s\n' "$1" >&2; exit 1; }
xcodebuild -version >/dev/null 2>&1 || fail "Xcode is required to build for iOS. Install Xcode 26 or later from the App Store, then run:
  sudo xcode-select -s /Applications/Xcode.app/Contents/Developer && sudo xcodebuild -license accept
(The Command Line Tools alone can only run scripts/check-ios-compile.sh.)"
command -v xcodegen >/dev/null || fail "XcodeGen is required: brew install xcodegen"
[[ -f "$IOS_DIR/Support/GoogleService-Info.plist" || "$BUILD_ONLY" == 1 ]] || fail "Missing frontends/ios/Support/GoogleService-Info.plist. Register an Apple app with bundle ID $ORBIT_IOS_BUNDLE_ID in Firebase project my-first-firebase-projec-901d0 and download its config (docs/platforms/ios/README.md)."
[[ "$MODE" != device || -n "$ORBIT_IOS_TEAM" ]] || fail "Set ORBIT_IOS_TEAM to your Apple developer team ID to sign for a device."

# ---- bundle resources: the same shared config, tokens and fonts as the Mac app, plus the iOS Firebase plists and icon
rm -rf "$RESOURCES"; mkdir -p "$RESOURCES"
source "$ORBIT_ROOT/scripts/apple-resources.sh"
copy_apple_resources "$ORBIT_ROOT" "$RESOURCES"
if [[ -f "$IOS_DIR/Support/GoogleService-Info.plist" ]]; then cp "$IOS_DIR/Support/GoogleService-Info.plist" "$RESOURCES/GoogleService-Info.plist"
else printf 'Note: building without frontends/ios/Support/GoogleService-Info.plist; the app builds but can'\''t sign in or talk until the iOS Firebase app is registered.\n'; fi
# The App Check debug token for simulator and debug builds. Register it for the iOS app in the Firebase console.
if [[ -f "$IOS_DIR/Support/FirebaseDebug.plist" ]]; then cp "$IOS_DIR/Support/FirebaseDebug.plist" "$RESOURCES/FirebaseDebug.plist"
else printf 'Note: no frontends/ios/Support/FirebaseDebug.plist; run python3 scripts/configure-firebase.py ios to register an App Check debug token, or Live and AI features will refuse to start.\n'; fi
if [[ "$MODE" == device && -n "${ORBIT_IOS_BACKEND:-}" ]]; then
    python3 - "$RESOURCES/Service.json" "$ORBIT_IOS_BACKEND" <<'PY'
import json, sys
path, base = sys.argv[1], sys.argv[2]
data = json.load(open(path)); data["ios"] = base.rstrip("/")
open(path, "w").write(json.dumps(data, indent=2) + "\n")
PY
elif [[ "$MODE" == device ]]; then
    printf 'Note: a device can'\''t reach 127.0.0.1 on this Mac. Set ORBIT_IOS_BACKEND=http://<this Mac'\''s LAN address>:8000/api (and run the backend on 0.0.0.0).\n'
fi
# App icon from the shared design asset.
ICONSET="$RESOURCES/Assets.xcassets/AppIcon.appiconset"; mkdir -p "$ICONSET"
sips -s format png -z 1024 1024 "$ORBIT_ROOT/shared/design/Orbit.icns" --out "$ICONSET/AppIcon.png" >/dev/null
cat > "$ICONSET/Contents.json" <<'JSON'
{ "images": [ { "filename": "AppIcon.png", "idiom": "universal", "platform": "ios", "size": "1024x1024" } ], "info": { "author": "orbit", "version": 1 } }
JSON
printf '{ "info": { "author": "orbit", "version": 1 } }\n' > "$RESOURCES/Assets.xcassets/Contents.json"

# ---- project and build
(cd "$IOS_DIR" && xcodegen generate --quiet --spec project.yml)
DERIVED="$BUILD_DIR/DerivedData"
if [[ "$MODE" == device ]]; then
    xcodebuild -project "$IOS_DIR/Orbit.xcodeproj" -scheme Orbit -configuration Debug -destination 'generic/platform=iOS' -derivedDataPath "$DERIVED" -allowProvisioningUpdates build > "$BUILD_DIR/xcodebuild.log" 2>&1 || { grep -E "error:|BUILD FAILED" "$BUILD_DIR/xcodebuild.log" | sort -u | head -60; fail "xcodebuild failed (full log: $BUILD_DIR/xcodebuild.log)"; }
    APP="$DERIVED/Build/Products/Debug-iphoneos/Orbit.app"
else
    xcodebuild -project "$IOS_DIR/Orbit.xcodeproj" -scheme Orbit -configuration Debug -destination 'generic/platform=iOS Simulator' -derivedDataPath "$DERIVED" build > "$BUILD_DIR/xcodebuild.log" 2>&1 || { grep -E "error:|BUILD FAILED" "$BUILD_DIR/xcodebuild.log" | sort -u | head -60; fail "xcodebuild failed (full log: $BUILD_DIR/xcodebuild.log)"; }
    APP="$DERIVED/Build/Products/Debug-iphonesimulator/Orbit.app"
fi
[[ -d "$APP" ]] || fail "The build didn't produce $APP."
printf 'Built %s\n' "$APP"
[[ "$BUILD_ONLY" == 1 ]] && exit 0

# ---- install and launch
if [[ "$MODE" == device ]]; then
    DEVICE="$(xcrun devicectl list devices 2>/dev/null | awk '/available|connected/ && /iPhone|iPad/ {print $(NF-2); exit}')"
    [[ -n "$DEVICE" ]] || fail "No connected iPhone or iPad. Connect one, unlock it and trust this Mac (and turn on Developer Mode)."
    xcrun devicectl device install app --device "$DEVICE" "$APP"
    xcrun devicectl device process launch --device "$DEVICE" "$ORBIT_IOS_BUNDLE_ID"
    printf 'Orbit opened on the device.\n'
else
    UDID="$(xcrun simctl list devices booted | awk -F '[()]' '/Booted/ {print $2; exit}')"
    if [[ -z "$UDID" ]]; then
        NAME="${ORBIT_IOS_SIMULATOR:-}"
        if [[ -n "$NAME" ]]; then UDID="$(xcrun simctl list devices available | awk -F '[()]' -v name="$NAME" '$0 ~ name {print $2; exit}')"
        else UDID="$(xcrun simctl list devices available | awk -F '[()]' '/iPhone/ {print $2; exit}')"; fi
        [[ -n "$UDID" ]] || fail "No iOS Simulator is available. Add one in Xcode → Settings → Components (iOS platform)."
        xcrun simctl boot "$UDID"
    fi
    # Xcode 26 and earlier ship Simulator.app; newer Xcode ships DeviceHub.app instead.
    DEV_APPS="$(xcode-select -p)/../Applications"
    if [[ -d "$DEV_APPS/DeviceHub.app" ]]; then open "$DEV_APPS/DeviceHub.app"
    else open -a Simulator 2>/dev/null || printf 'Note: no Simulator or DeviceHub app found; the simulator runs headless.\n'; fi
    xcrun simctl install "$UDID" "$APP"
    xcrun simctl launch "$UDID" "$ORBIT_IOS_BUNDLE_ID" >/dev/null
    printf 'Orbit opened in the iOS Simulator. It reaches the backend at http://127.0.0.1:8000.\n'
fi

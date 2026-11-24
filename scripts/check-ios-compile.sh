#!/usr/bin/env bash
# Compiles the shared Apple sources (frontends/macos/Orbit, including the #if os(iOS) code) for UIKit, with only the
# Command Line Tools: the Swift package is built for Mac Catalyst (arm64-apple-ios17.0-macabi), which uses the iOS SDK
# surface (UIKit, AVAudioSession, UNUserNotificationCenter, Foundation Models with iOS availability) and compiles
# Firebase from source. It proves the iOS code type-checks and links; it does not replace an Xcode build for iOS
# itself (scripts/run-ios.sh), which also checks iPhone-only APIs and signing.
set -uo pipefail
ORBIT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MACOS_DIR="$ORBIT_ROOT/frontends/macos"
SCRATCH="${ORBIT_IOS_COMPILE_DIR:-$ORBIT_ROOT/.cache/ios-catalyst-build}"
SDK="$(xcrun --show-sdk-path)"
SUPPORT="$SDK/System/iOSSupport"
if [[ ! -d "$SUPPORT/System/Library/Frameworks/UIKit.framework" ]]; then
    printf 'ORBIT_IOS_COMPILE_CHECK skipped: this macOS SDK has no iOSSupport (UIKit) frameworks.\n'; exit 0
fi
export CLANG_MODULE_CACHE_PATH="$SCRATCH/ModuleCache" SWIFTPM_MODULECACHE_OVERRIDE="$SCRATCH/ModuleCache"
log="$(mktemp)"
swift build --package-path "$MACOS_DIR" --scratch-path "$SCRATCH" --triple arm64-apple-ios17.0-macabi --sdk "$SDK" \
    -Xswiftc -Fsystem -Xswiftc "$SUPPORT/System/Library/Frameworks" -Xswiftc -I -Xswiftc "$SUPPORT/usr/lib/swift" \
    -Xcc -iframework -Xcc "$SUPPORT/System/Library/Frameworks" --product Orbit >"$log" 2>&1
status=$?
# Distinct errors, colour codes stripped, paths relative to the repository.
errors="$(LC_ALL=C sed -E 's/\x1b\[[0-9;]*m//g' "$log" | LC_ALL=C grep -a '\.swift:[0-9]*:[0-9]*: error:' | LC_ALL=C sed "s#^$ORBIT_ROOT/##" | sort -u)"
if [[ $status -eq 0 ]]; then
    printf 'ORBIT_IOS_COMPILE_CHECK success: the shared Apple sources and the iOS code compile and link for UIKit (Mac Catalyst proxy, iOS 17 deployment target).\n'
else
    if [[ -n "$errors" ]]; then printf '%s\n' "$errors" | head -${ORBIT_IOS_COMPILE_ERRORS:-60}; printf '%s distinct errors\n' "$(printf '%s\n' "$errors" | wc -l | tr -d ' ')"
    else tail -40 "$log"; fi
    printf 'ORBIT_IOS_COMPILE_CHECK failure: see the errors above (full log: %s).\n' "$log"
fi
exit $status

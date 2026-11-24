#!/usr/bin/env python3
"""Fetch SDK configs and register local App Check tokens without displaying them."""

import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parent.parent
APPS = json.loads((ROOT / "shared/config/apps.json").read_text())
ENV = dict(os.environ, DEBUG="", npm_config_cache=str(ROOT / ".cache/npm"))


def cli(*args):
    result = subprocess.run(
        ["npx", "-y", "firebase-tools@latest", *args,
         "--project", APPS["projectId"], "--json"],
        cwd=ROOT, env=ENV, capture_output=True, text=True,
    )
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise RuntimeError(f"Firebase {args[0]} did not return JSON; check CLI sign-in.")
    if result.returncode or data.get("status") != "success":
        raise RuntimeError(f"Firebase {args[0]} failed: {data.get('error', {}).get('message', 'check permissions')}")
    return data["result"]


def save(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(0o600)


def main():
    private = ROOT / ".firebase/voice-secrets.json"
    secrets = json.loads(private.read_text()) if private.exists() else {}
    installation = ROOT / ".firebase/installation-id"
    if not installation.exists():
        save(installation, uuid.uuid4().hex[:8])
    only = set(sys.argv[1:])  # optional platform names, e.g. `configure-firebase.py ios`
    for platform, app_id in APPS["apps"].items():
        if only and platform not in only:
            continue
        apple_dir = ROOT / f"frontends/{platform}/Support"
        keep_config = platform == "ios" and (apple_dir / "GoogleService-Info.plist").exists()
        config = None
        if not keep_config:
            result = cli("apps:sdkconfig", {"web": "WEB", "android": "ANDROID", "macos": "IOS", "ios": "IOS"}[platform], app_id)
            config = json.dumps(result["sdkConfig"], indent=2) if platform == "web" else result["fileContents"]
        token = secrets.get(app_id)
        if not token:
            token = cli("appcheck:debugtokens:create", "--app", app_id,
                        "--display-name", f"Orbit {platform} {installation.read_text().strip()}",
                        "--no-save-local")
            if not isinstance(token, str) or len(token) != 36:
                raise RuntimeError("Firebase returned an unexpected debug token format.")
            secrets[app_id] = token
            save(private, json.dumps(secrets, indent=2) + "\n")
        if platform == "web":
            save(ROOT / "frontends/web/src/lib/firebase-config.json", config + "\n")
            env_file = ROOT / "frontends/web/.env.local"
            existing = env_file.read_text().splitlines() if env_file.exists() else []
            lines = [line for line in existing if not line.startswith("VITE_FIREBASE_APPCHECK_DEBUG_TOKEN=")]
            save(env_file, "\n".join(lines + [f"VITE_FIREBASE_APPCHECK_DEBUG_TOKEN={token}"]) + "\n")
        elif platform == "android":
            save(ROOT / "frontends/android/app/google-services.json", config)
            save(ROOT / "frontends/android/firebase-debug.properties", f"appCheckDebugToken={token}\n")
        else:
            if config is not None:
                save(apple_dir / "GoogleService-Info.plist", config)
            debug = apple_dir / "FirebaseDebug.plist"
            debug.write_bytes(plistlib.dumps({"AppCheckDebugToken": token}))
            debug.chmod(0o600)
        print(f"{platform}: SDK config and registered App Check development token saved privately.", flush=True)


if __name__ == "__main__":
    main()

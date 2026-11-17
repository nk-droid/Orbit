#!/usr/bin/env python3
"""Fetch the pinned, Apache-2.0 Vosk model into the ignored Android build cache."""
import hashlib
from pathlib import Path
import shutil
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "vosk-model-small-en-us-0.15"
SHA256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
CACHE = ROOT / ".cache"
ARCHIVE = CACHE / f"{NAME}.zip"
ASSETS = ROOT / "frontends/android/app/build/generated/wake-assets"
MODEL = ASSETS / "wake-model"


def main():
    if (MODEL / "orbit-model-version").is_file() and (MODEL / "orbit-model-version").read_text() == SHA256:
        return
    CACHE.mkdir(exist_ok=True)
    if not ARCHIVE.exists():
        print("Downloading the offline Hey Orbit model (39 MiB)...", flush=True)
        temporary = ARCHIVE.with_suffix(".download")
        try:
            with urllib.request.urlopen(f"https://alphacephei.com/vosk/models/{NAME}.zip", timeout=60) as source, temporary.open("wb") as target:
                shutil.copyfileobj(source, target)
            temporary.replace(ARCHIVE)
        finally:
            temporary.unlink(missing_ok=True)
    if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != SHA256:
        raise SystemExit(f"Wake model checksum mismatch. Remove {ARCHIVE} and retry.")
    staging = ASSETS / "unpacking"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    with zipfile.ZipFile(ARCHIVE) as archive:
        for member in archive.infolist():
            destination = (staging / member.filename).resolve()
            if not destination.is_relative_to(staging.resolve()):
                raise SystemExit("Unsafe wake model archive path.")
        archive.extractall(staging)
    shutil.rmtree(MODEL, ignore_errors=True)
    (staging / NAME).rename(MODEL)
    shutil.rmtree(staging)
    (MODEL / "orbit-model-version").write_text(SHA256)
    print("Offline Hey Orbit model verified and prepared.")


if __name__ == "__main__":
    main()

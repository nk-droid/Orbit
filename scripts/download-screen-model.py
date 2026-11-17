#!/usr/bin/env python3
"""Download only the pinned Android model. No screen data or credentials are read."""
import hashlib
import json
import os
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
config = json.loads((ROOT / 'shared/config/screen-awareness.json').read_text())['android']
folder = ROOT / '.cache/screen-models/android'
folder.mkdir(parents=True, exist_ok=True)
os.chmod(folder, 0o700)
target = folder / config['file']

def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            sha.update(chunk)
    return sha.hexdigest()

if target.exists() and target.stat().st_size == config['bytes'] and digest(target) == config['sha256']:
    print('Pinned Android screen model is ready:', target)
else:
    temporary = target.with_suffix('.partial')
    url = f"https://huggingface.co/{config['model']}/resolve/{config['revision']}/{config['file']}"
    with urllib.request.urlopen(url, timeout=180) as remote, temporary.open('wb') as output:
        os.chmod(temporary, 0o600)
        count, reported = 0, 0
        while chunk := remote.read(4 * 1024 * 1024):
            output.write(chunk)
            count += len(chunk)
            if count - reported > 128 * 1024 * 1024:
                reported = count
                print(f'Model download: {count // (1024 * 1024)} MiB', flush=True)
    if temporary.stat().st_size != config['bytes'] or digest(temporary) != config['sha256']:
        temporary.unlink(missing_ok=True)
        raise RuntimeError('Model integrity check failed; no model was installed.')
    temporary.replace(target)
    print('Android model verified and ready:', target)

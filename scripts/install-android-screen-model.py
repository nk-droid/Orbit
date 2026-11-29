#!/usr/bin/env python3
"""Install verified public weights directly into a connected debug app: one phone copy."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--serial', help='ADB device serial if multiple devices are connected')
args = parser.parse_args()
config = json.loads((ROOT / 'shared/config/screen-awareness.json').read_text())['android']
source = ROOT / '.cache/screen-models/android' / config['file']
if not source.is_file():
    raise SystemExit('Run python3 scripts/download-screen-model.py first.')
sha = hashlib.sha256()
with source.open('rb') as stream:
    for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
        sha.update(chunk)
if source.stat().st_size != config['bytes'] or sha.hexdigest() != config['sha256']:
    raise SystemExit('Host model verification failed. Download the pinned model again.')
sdk = Path(os.environ.get('ANDROID_HOME', str(Path.home() / 'Library/Android/sdk')))
adb = str(sdk / 'platform-tools/adb') if (sdk / 'platform-tools/adb').is_file() else 'adb'
base = [adb] + (['-s', args.serial] if args.serial else [])
subprocess.run(base + ['get-state'], check=True, stdout=subprocess.DEVNULL)
folder = 'no_backup/local-vision'
final = folder + '/' + config['file']
temporary = final + '.installing'
def shell(*command, **kwargs):
    return subprocess.run(base + ['shell', '-T', shlex.join(['run-as', 'com.orbit.app', *command])], check=True, **kwargs)
shell('mkdir', '-p', folder)
try:
    with source.open('rb') as data:
        shell('dd', 'of=' + temporary, 'bs=1048576', stdin=data)
    check = shell('sha256sum', temporary, capture_output=True, text=True).stdout.split()[0]
    if check != config['sha256']:
        raise RuntimeError('Phone model verification failed; it was not installed.')
    shell('chmod', '600', temporary)
    shell('mv', temporary, final)
finally:
    shell('rm', '-f', temporary)
print('Verified local model installed in Orbit’s private storage. In Orbit, type “See my screen” to use it; no capture was authorized.')

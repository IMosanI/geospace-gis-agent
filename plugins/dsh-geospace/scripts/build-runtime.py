#!/usr/bin/env python3
"""Build Windows runtime from pinned upstream distributions; no user-side pip."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]


def verified(path, digest):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest


def obtain(path, url, digest):
    if not verified(path, digest):
        with urllib.request.urlopen(url, timeout=120) as response:
            path.write_bytes(response.read())
    if not verified(path, digest):
        raise ValueError('Distribution checksum mismatch: '+path.name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cache', type=Path, default=REPO/'.state/f2-build')
    args = parser.parse_args()
    lock = json.loads((PLUGIN/'runtime/win32-x64.lock.json').read_text())
    cache = args.cache.resolve(); cache.mkdir(parents=True, exist_ok=True)
    wheels = cache/'downloads'; wheels.mkdir(exist_ok=True)
    python = lock['python']; archive = cache/python['file']
    obtain(archive, python['url'], python['sha256'])
    for wheel in lock['wheels']:
        path = wheels/wheel['file']
        if not verified(path, wheel['sha256']):
            with urllib.request.urlopen('https://pypi.org/pypi/'+wheel['name']+'/'+wheel['version']+'/json', timeout=30) as r:
                release = json.load(r)
            url = next(item['url'] for item in release['urls'] if item['filename'] == wheel['file'] and item['digests']['sha256'] == wheel['sha256'])
            obtain(path, url, wheel['sha256'])
    target = PLUGIN/'dist/runtime/win32-x64'
    if target.exists(): shutil.rmtree(target)
    (target/'python').mkdir(parents=True)
    with zipfile.ZipFile(archive) as z: z.extractall(target/'python')
    requirements = cache/'windows-requirements.txt'
    requirements.write_text('\n'.join(w['name']+'=='+w['version']+' --hash=sha256:'+w['sha256'] for w in lock['wheels'])+'\n')
    subprocess.run([sys.executable,'-m','pip','install','--no-index','--no-deps','--no-compile','--require-hashes','--only-binary=:all:','--platform','win_amd64','--python-version','3.14','--implementation','cp','--abi','cp314','--find-links',str(wheels),'--target',str(target/'python/Lib/site-packages'),'-r',str(requirements)], check=True)
    (target/'python/python314._pth').write_text('python314.zip\n.\nLib/site-packages\n../backend\nimport site\n')
    shutil.copytree(REPO/'backend/app',target/'backend/app',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    shutil.copytree(REPO/'examples',target/'examples')
    shutil.copyfile(PLUGIN/'runtime/win32-x64.lock.json',target/'distributions.json')
    (target/'manifest.json').write_text(json.dumps({'format':1,'platform':'win32-x64','python':'python/python.exe','backend':'backend','python_version':python['version'],'development':False},indent=2)+'\n')
    print('Built pinned Windows x64 GIS runtime:',target)


if __name__ == '__main__': main()

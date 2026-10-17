#!/usr/bin/env python3
"""Build a platform runtime from pinned upstream distributions; no user-side pip."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]
TARGETS = ('win32-x64', 'linux-x64', 'linux-arm64', 'darwin-x64', 'darwin-arm64')


def pip_platforms(platform):
    if platform == 'win32-x64': return ['win_amd64']
    if platform.startswith('darwin-'):
        return ['macosx_15_0_'+('x86_64' if platform.endswith('x64') else 'arm64')]
    arch = 'x86_64' if platform.endswith('x64') else 'aarch64'
    return ['manylinux_2_'+str(minor)+'_'+arch for minor in range(28, 4, -1)] + ['manylinux2014_'+arch, 'manylinux2010_'+arch, 'manylinux1_'+arch]


def materialize_links(root):
    # npm pack omits symlinks. Keep the linked bytes and executable modes in tgz.
    for path in sorted(root.rglob('*')):
        if not path.is_symlink(): continue
        source = path.resolve(strict=True)
        source.relative_to(root.resolve())
        path.unlink()
        if source.is_dir(): shutil.copytree(source, path, symlinks=False)
        else: shutil.copy2(source, path)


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
    parser.add_argument('--platform', choices=TARGETS, default='win32-x64')
    parser.add_argument('--cache', type=Path)
    args = parser.parse_args()
    lock_path = PLUGIN/'runtime'/(args.platform+'.lock.json')
    lock = json.loads(lock_path.read_text())
    cache = (args.cache or REPO/'.state/f3-build'/args.platform).resolve()
    cache.mkdir(parents=True, exist_ok=True)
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
    target = PLUGIN/'dist/runtime'/args.platform
    if target.exists(): shutil.rmtree(target)
    target.mkdir(parents=True)
    windows = args.platform == 'win32-x64'
    if windows:
        with zipfile.ZipFile(archive) as z: z.extractall(target/'python')
    else:
        with tarfile.open(archive, 'r:gz') as z: z.extractall(target, filter='data')
        materialize_links(target)
    requirements = cache/'requirements.txt'
    requirements.write_text('\n'.join(w['name']+'=='+w['version']+' --hash=sha256:'+w['sha256'] for w in lock['wheels'])+'\n')
    site = target/('python/Lib/site-packages' if windows else 'python/lib/python3.14/site-packages')
    platform_flags = [arg for value in pip_platforms(args.platform) for arg in ('--platform', value)]
    subprocess.run([sys.executable,'-m','pip','install','--no-index','--no-deps','--no-compile','--require-hashes','--only-binary=:all:',*platform_flags,'--python-version','3.14','--implementation','cp','--abi','cp314','--find-links',str(wheels),'--target',str(site),'-r',str(requirements)], check=True)
    if windows: (target/'python/python314._pth').write_text('python314.zip\n.\nLib/site-packages\n../backend\nimport site\n')
    shutil.copytree(REPO/'backend/app',target/'backend/app',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    shutil.copytree(REPO/'examples',target/'examples')
    shutil.copyfile(lock_path,target/'distributions.json')
    (target/'manifest.json').write_text(json.dumps({'format':1,'platform':args.platform,'python':'python/python.exe' if windows else 'python/bin/python3.14','backend':'backend','python_version':python['version'],'minimum':lock.get('minimum',{}),'development':False},indent=2)+'\n')
    print('Built pinned GIS runtime:',target)


if __name__ == '__main__': main()

"""Publish one reusable GIS runtime per platform, independently of Web/DSH."""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def pack_runtime(root, output, service_version):
    manifest = json.loads((root / 'manifest.json').read_text())
    platform = manifest['platform']
    if manifest.get('development') or manifest.get('format') != 1:
        raise ValueError('Production runtime required')
    for field in ('python', 'backend'):
        target = (root / manifest[field]).resolve()
        target.relative_to(root.resolve())
        if not target.exists():
            raise ValueError('Runtime path missing: ' + field)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f'geospace-gis-{service_version}-{platform}.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for file in sorted(root.rglob('*')):
            if file.is_file() and '__pycache__' not in file.parts and file.suffix != '.pyc':
                bundle.write(file, str(Path('runtimes') / platform / file.relative_to(root)))
    receipt = {'kind':'gis-runtime','platform':platform,'version':service_version,'filename':archive.name,
               'bytes':archive.stat().st_size,'sha256':hashlib.file_digest(archive.open('rb'),'sha256').hexdigest()}
    archive.with_suffix('.zip.json').write_text(json.dumps(receipt,indent=2)+'\n')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=['win32-x64','linux-x64','linux-arm64','darwin-x64','darwin-arm64'])
    parser.add_argument('--runtime-root',type=Path,default=REPO/'plugins/dsh-geospace/dist/runtime')
    parser.add_argument('--output',type=Path,default=REPO/'releases')
    args = parser.parse_args()
    root = args.runtime_root / args.platform
    if json.loads((root/'manifest.json').read_text())['platform'] != args.platform:
        raise ValueError('Runtime platform mismatch')
    for source in (REPO/'backend/app').rglob('*'):
        if source.is_file() and '__pycache__' not in source.parts and source.suffix != '.pyc':
            if (root/'backend/app'/source.relative_to(REPO/'backend/app')).read_bytes() != source.read_bytes():
                raise ValueError('Stale runtime: rebuild backend before packing: ' + str(source))
    from sys import path
    path.insert(0,str(REPO/'backend'))
    from app.service_contract import SERVICE_VERSION
    print(json.dumps(pack_runtime(root,args.output,SERVICE_VERSION)))


if __name__ == '__main__':
    main()

"""Build thin desktop adapter previews; never include proprietary GIS assemblies.

The optional Pro .NET add-in must be built on a compatible, licensed Windows
environment first; absence of a binary does not prevent building the .pyt tools.
"""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'releases'
SHARED=ROOT/'integrations/desktop/geospace_desktop'
VERSION='0.2.2'
QGIS_VERSION='0.4.0'


def add_client(z,prefix):
    for file in sorted(SHARED.glob('*.py')):
        z.write(file,prefix+'/geospace_desktop/'+file.name)


def finish(file,*,native_verified=False):
    with zipfile.ZipFile(file) as archive:
        if archive.testzip() is not None:
            raise RuntimeError(f'Invalid ZIP: {file.name}')
    value={'filename':file.name,'bytes':file.stat().st_size,
           'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),
           'version':QGIS_VERSION if file.name.startswith('geospace-qgis-') else VERSION,'native_verified':native_verified}
    file.with_suffix(file.suffix+'.json').write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(value))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT)
    parser.add_argument('--pro-addin-dll',type=Path,
                        help='Explicitly include a locally built compatible Pro DLL; never picks up a stale binary automatically.')
    args=parser.parse_args(argv)
    if args.pro_addin_dll and (not args.pro_addin_dll.is_file() or args.pro_addin_dll.name!='GeoSpace.Pro.dll'):
        parser.error('--pro-addin-dll must point to an existing GeoSpace.Pro.dll')
    out=args.output;out.mkdir(parents=True,exist_ok=True)
    filenames=[f'geospace-qgis-{QGIS_VERSION}.zip',f'geospace-arcgis-pro-{VERSION}.zip']
    if args.pro_addin_dll:filenames.append(f'geospace-pro-3.0-{VERSION}.esriAddinX')
    if any((out/name).exists() or (out/(name+'.json')).exists() for name in filenames):
        parser.error('Output already exists: select a fresh directory; previews are not overwritten.')
    file=out/filenames[0]
    with zipfile.ZipFile(file,'x',zipfile.ZIP_DEFLATED) as z:
        for source in sorted((ROOT/'integrations/qgis/geospace').iterdir()):
            if source.is_file() and source.suffix in ('.py','.txt','.png','.svg'):
                z.write(source,'geospace/'+source.name)
        add_client(z,'geospace')
        z.write(ROOT/'integrations/desktop/README.md','geospace/README.md')
    finish(file)
    file=out/filenames[1];pro=ROOT/'integrations/arcgis-pro'
    with zipfile.ZipFile(file,'x',zipfile.ZIP_DEFLATED) as z:
        z.write(pro/'GeoSpace.pyt','geospace-pro/GeoSpace.pyt')
        add_client(z,'geospace-pro')
        # Source preview only. Never package proprietary ArcGIS references or
        # a stale DLL in the .pyt ZIP. Build/verify on licensed target Windows.
        for source in sorted((pro/'addin').iterdir()):
            if source.is_file() and source.suffix in ('.cs','.csproj','.xaml','.daml'):
                z.write(source,'geospace-pro/addin-source/'+source.name)
        z.write(ROOT/'integrations/desktop/README.md','geospace-pro/README.md')
        z.writestr('geospace-pro/PRO_README.md',(pro/'README.md').read_text(encoding='utf-8').replace('../desktop/README.md','README.md'))
    finish(file)
    if args.pro_addin_dll:
        file=out/filenames[2]
        with zipfile.ZipFile(file,'x',zipfile.ZIP_DEFLATED) as z:
            z.write(pro/'addin/Config.daml','Config.daml')
            z.write(args.pro_addin_dll,'Install/GeoSpace.Pro.dll')
            z.write(pro/'GeoSpace.pyt','Install/GeoSpace.pyt')
            add_client(z,'Install')
        # Building an add-in does not prove its native execution.
        finish(file)


if __name__=='__main__':
    main()

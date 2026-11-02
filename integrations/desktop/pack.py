"""Build thin desktop adapters; never include proprietary GIS assemblies."""
import hashlib,json,zipfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'releases'
SHARED=ROOT/'integrations/desktop/geospace_desktop'

def add_client(z,prefix):
    for file in sorted(SHARED.glob('*.py')):z.write(file,prefix+'/geospace_desktop/'+file.name)
def finish(file):
    value={'filename':file.name,'bytes':file.stat().st_size,'sha256':hashlib.sha256(file.read_bytes()).hexdigest()}
    file.with_suffix(file.suffix+'.json').write_text(json.dumps(value,indent=2));print(json.dumps(value))
def main():
    OUT.mkdir(exist_ok=True)
    file=OUT/'geospace-qgis-0.1.0.zip'
    with zipfile.ZipFile(file,'w',zipfile.ZIP_DEFLATED) as z:
        for source in (ROOT/'integrations/qgis/geospace').glob('*'):
            if source.is_file():z.write(source,'geospace/'+source.name)
        add_client(z,'geospace');z.write(ROOT/'integrations/desktop/README.md','geospace/README.md')
    finish(file)
    file=OUT/'geospace-arcgis-pro-0.1.2.zip';pro=ROOT/'integrations/arcgis-pro'
    with zipfile.ZipFile(file,'w',zipfile.ZIP_DEFLATED) as z:
        z.write(pro/'GeoSpace.pyt','geospace-pro/GeoSpace.pyt');add_client(z,'geospace-pro');z.write(ROOT/'integrations/desktop/README.md','geospace-pro/README.md')
    finish(file)
    binary=pro/'addin/bin/Release/net6.0-windows/GeoSpace.Pro.dll'
    if binary.exists():
        file=OUT/'geospace-pro-3.0-0.1.2.esriAddinX'
        with zipfile.ZipFile(file,'w',zipfile.ZIP_DEFLATED) as z:
            z.write(pro/'addin/Config.daml','Config.daml')
            z.write(binary,'Install/GeoSpace.Pro.dll');z.write(pro/'GeoSpace.pyt','Install/GeoSpace.pyt');add_client(z,'Install')
        finish(file)
if __name__=='__main__':main()

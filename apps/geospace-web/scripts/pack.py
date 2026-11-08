#!/usr/bin/env python3
"""Ship the independent app separately from each native GIS runtime."""
import argparse,hashlib,json,re,zipfile
from pathlib import Path
APP=Path(__file__).resolve().parents[1]
REPO=APP.parents[1]

def receipt(path,kind,version,platform=None):
 value={'filename':path.name,'kind':kind,'version':version,'platform':platform,'bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
 with zipfile.ZipFile(path) as z:value['unpacked_bytes']=sum(f.file_size for f in z.infolist());value['entries']=len(z.infolist())
 path.with_suffix(path.suffix+'.json').write_text(json.dumps(value,indent=2)+chr(10));print(json.dumps(value));return value

def add(z,path,target):
 if path.is_dir():
  for file in sorted(path.rglob('*')):
   if file.is_file():z.write(file,'geospace/'+str(Path(target)/file.relative_to(path)))
 else:z.write(path,'geospace/'+target)

def main():
 parser=argparse.ArgumentParser();parser.add_argument('platforms',nargs='*');parser.add_argument('--output',type=Path,default=REPO/'releases');parser.add_argument('--runtime-root',type=Path,default=REPO/'plugins/dsh-geospace/dist/runtime');args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
 if any(p not in ['linux-x64','linux-arm64','win32-x64','darwin-x64','darwin-arm64'] for p in args.platforms):parser.error('Unsupported platform')
 version=json.loads((APP/'package.json').read_text())['version']
 destination=args.output/('geospace-web-'+version+'.zip')
 with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
  for name in ['package.json','package-lock.json','README.md','THIRD_PARTY_NOTICES.md','model.example.json','start.cmd']:add(z,APP/name,name)
  add(z,REPO/'integrations/earthengine/sdk-requirements.txt','earthengine-requirements.txt');add(z,APP/'dist','dist');add(z,APP/'scripts/start.mjs','scripts/start.mjs')
 receipt(destination,'web-app',version)
 if not args.platforms:return
 service=re.search(r'SERVICE_VERSION\s*=\s*["\x27]([^"\x27]+)',(REPO/'backend/app/service_contract.py').read_text()).group(1)
 for platform in args.platforms:
  root=args.runtime_root/platform
  manifest=json.loads((root/'manifest.json').read_text());assert manifest['platform']==platform and not manifest.get('development')
  for name in ['arcpy_engine/bridge.py','arcpy_engine/worker.py','extensions.py','implementations.py','provider_api.py','model_builder/compiler.py','extension_contract.json','native_component_contract.json','earthengine/engine.py','earthengine/models.py','earthengine/tools.py','earthengine/storage.py','earthengine/api.py','service_contract.py','raster_tools.py','schemas.py','data.py','builtin_modules/vector.py','browser_vector_contract.json']:
   assert (root/'backend/app'/name).read_bytes()==(REPO/'backend/app'/name).read_bytes(),('stale GIS runtime',platform,name)
  destination=args.output/('geospace-gis-'+service+'-'+platform+'.zip')
  with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
   add(z,root,'runtimes/'+platform)
   z.writestr('geospace/runtimes/'+platform+'/release.json',json.dumps({'service_version':service,'protocol_version':1,'platform':platform}))
  receipt(destination,'gis-runtime',service,platform)

if __name__=='__main__':main()

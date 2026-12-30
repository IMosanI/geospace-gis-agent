import {build} from 'esbuild';
import {readFile, mkdir, copyFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {createRequire} from 'node:module';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import contract from '../contracts/browser_wasm_contract.json' with {type:'json'};
const require = createRequire(import.meta.url);
const source = fileURLToPath(new URL('../src/', import.meta.url));

export function browserOptions(reactRoot) {
  return {loader:{'.css':'text'}, ...(reactRoot ? {alias:{react:join(reactRoot,'node_modules/react'),'react-dom':join(reactRoot,'node_modules/react-dom')}} : {})};
}

// Hosts bundle this development package, preserving their existing standalone
// distribution formats and externalizing only their actual runtime dependencies.
export function bundleCore() {
  return {name:'geospace-core', setup(b) {
    b.onResolve({filter:/^@geospace\/gis-core\//}, args=>({path:require.resolve(args.path)}));
  }};
}

export async function copyHostAssets(directory) {
  const wasm = join(dirname(require.resolve('geolibre-wasm')), 'geolibre-cli.wasm');
  const bytes = await readFile(wasm);
  if(bytes.length!==contract.asset.bytes || createHash('sha256').update(bytes).digest('hex')!==contract.asset.sha256)throw new Error('WASM dependency does not match pinned contract');
  await mkdir(join(directory,'engines'),{recursive:true});
  await mkdir(join(directory,'skills/geoagent'),{recursive:true});
  await copyFile(wasm,join(directory,'engines',contract.asset.file));
  await copyFile(join(source,'skills/geoagent/SKILL.md'),join(directory,'skills/geoagent/SKILL.md'));
}

export async function workbenchStyles() {
  const paths = [join(dirname(require.resolve('ol/package.json')),'ol.css'),
    join(dirname(require.resolve('maplibre-gl/package.json')),'dist/maplibre-gl.css'),
    ...['styles.css','layout.css','scene.css','floatingWindow.css','modelBuilder/modelBuilder.css','assistant.css','stac.css','python-gis.css'].map(path=>join(source,'workbench',path))];
  return (await Promise.all(paths.map(path=>readFile(path,'utf8')))).join('\n');
}

export async function browserWorkers() {
  const paths = {globe:join(dirname(require.resolve('maplibre-gl/package.json')),'dist/maplibre-gl-worker.mjs'),
    browser:join(source,'processing/worker.mjs'), wasm:join(source,'processing/wasm-worker.mjs'), raster:join(source,'processing/raster-worker.mjs')};
  const compiled = await Promise.all(Object.entries(paths).map(async([name,path])=>{
    const result=await build({entryPoints:[path],bundle:true,write:false,minify:true,format:'iife',platform:'browser',target:'es2022',define:{'import.meta.url':'"about:blank"'}});
    return ['geospace-'+name+'-worker',result.outputFiles[0].text];
  }));
  const workers = Object.fromEntries(compiled);
  return {name:'gis-workers',setup(b){
    b.onResolve({filter:/^geospace-(globe|browser|wasm|raster)-worker$/},args=>({path:args.path,namespace:'gis-worker'}));
    b.onLoad({filter:/.*/,namespace:'gis-worker'},args=>({contents:'export default '+JSON.stringify(workers[args.path]),loader:'js'}));
  }};
}

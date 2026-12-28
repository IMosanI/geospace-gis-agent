import type {EnginePlan, ModelGraph, ProjectRecord, ResourceRef} from '../../contracts.generated.ts';

type Sources = Record<string, ResourceRef>;
type Inputs = {refs: Sources; names: Record<string, string>};
type Notice = {node_id: string; message: string; code: string};
export type ModelCheck = {
  order: string[]; engine_plan?: Record<string, EnginePlan>;
  warnings?: Notice[]; resolved_inputs: Sources; input_names?: Record<string, string>;
  input_review: {expected_input_digest: string; expected_inputs?: Sources};
};
export type Review = {
  key: string; project: string; epoch: number; check: ModelCheck;
  layers: Record<string,string>; displayed: Sources; baseline: Inputs; current: Inputs; changes: Notice[];
};

function sameResource(a: ResourceRef, b: ResourceRef) {
  return a.kind===b.kind && a.id===b.id && a.version===b.version;
}

// The layer list can refresh after validation, or catch up with a newer
// server response. Only a third, unseen version makes that response stale.
export function bindingsUpdated(review: Review, project: ProjectRecord) {
  return Object.entries(review.layers).some(([id,layerId])=>{
    const resource=project.layers.find(layer=>layer.id===layerId)?.resource;
    return !resource || (!sameResource(resource,review.current.refs[id]) &&
      (!review.displayed[id] || !sameResource(resource,review.displayed[id])));
  });
}
function describe(ref: ResourceRef, name: string | undefined) {
  const short=(s:string)=>s.length>16?s.slice(0,8)+'…'+s.slice(-6):s;
  return [name, short(ref.id), '版本 '+short(ref.version.replace(/^sha256:/,''))].filter(Boolean).join(' · ');
}

// Only show each connected input once. The server digest still covers every
// downstream alias and every independent constant reference in the graph.
function sources(graph: ModelGraph, check: ModelCheck): Inputs {
  if(!/^[a-f0-9]{64}$/.test(check.input_review?.expected_input_digest) || !check.resolved_inputs)
    throw new Error('GIS 服务没有返回输入版本，请更新服务后重新检查。');
  const refs: Sources=Object.create(null);
  const aliases=new Set<string>();
  for(const node of graph.nodes) {
    if(node.kind!=='input')continue;
    const ref=check.resolved_inputs[node.id];
    if(!ref?.version)throw new Error('检查结果缺少输入版本，请重新检查。');
    refs[node.id]=ref;
    for(const edge of graph.edges)if(edge.source===node.id)
      aliases.add('fixed:'+edge.target+':'+edge.target_port+':'+ref.id);
  }
  for(const [key,ref] of Object.entries(check.resolved_inputs)) {
    if(!key.startsWith('fixed:')||aliases.has(key))continue;
    const suffix=':'+ref.id;
    refs[key.endsWith(suffix)?key.slice(0,-suffix.length):key]=ref;
  }
  return {refs,names:check.input_names||{}};
}

type Saved = {graph: ModelGraph; saved_inputs?: Sources | null};

export function inputBaseline(graph: ModelGraph, project: ProjectRecord, previous?: Review | null,
  saved?: Saved | null, current?: Inputs) {
  const layers:Record<string,string>=Object.create(null);
  const baseline: Inputs={refs:Object.create(null),names:Object.create(null)};
  for(const node of graph.nodes) {
    if(node.kind!=='input'||!node.layer_id)continue;
    layers[node.id]=node.layer_id;
    // A parameter or layout edit does not approve a rebind on the same layer.
    if(previous?.layers[node.id]===node.layer_id && previous.baseline.refs[node.id]){
      baseline.refs[node.id]=previous.baseline.refs[node.id];
      baseline.names[node.id]=previous.baseline.names[node.id];
      continue;
    }
    const layer=project.layers.find(l=>l.id===node.layer_id);
    if(layer){baseline.refs[node.id]=layer.resource;baseline.names[node.id]=layer.name;}
    const original=saved?.saved_inputs&&Object.hasOwn(saved.saved_inputs,node.id)?saved.saved_inputs[node.id]:undefined;
    if(original && (!current || !sameResource(original,current.refs[node.id])) &&
      saved?.graph.nodes.some(n=>n.kind==='input'&&n.id===node.id&&n.layer_id===node.layer_id)){
      baseline.refs[node.id]=original;
      baseline.names[node.id]=node.label||'模型保存时';
    }
  }
  return {baseline,layers};
}

export function reviewInputs(graph: ModelGraph, project: ProjectRecord, check: ModelCheck, key: string, epoch: number,
  previous?: Review | null, saved?: Saved | null): Review {
  const current=sources(graph,check);
  const {baseline,layers}=inputBaseline(graph,project,previous,saved,current);
  const displayed:Sources=Object.create(null);
  for(const [id,layerId] of Object.entries(layers)){
    const layer=project.layers.find(l=>l.id===layerId);
    if(layer)displayed[id]=layer.resource;
  }
  const changes: Notice[]=[];
  for(const [id,ref] of Object.entries(current.refs)) {
    if(id.startsWith('fixed:')&&previous?.baseline.refs[id]){
      baseline.refs[id]=previous.baseline.refs[id];
      baseline.names[id]=previous.baseline.names[id];
    }
    const nodeId=id.startsWith('fixed:')?id.split(':')[1]:id;
    const old=baseline.refs[id];
    if(!old || sameResource(old,ref))continue;
    const oldName=baseline.names[id];
    changes.push({node_id:nodeId,code:'input_changed',message:
      '输入已变化\n原输入  '+describe(old,oldName)+'\n新输入  '+describe(ref,current.names[id])});
  }
  return {key,project:project.id,epoch,check,layers,displayed,baseline:changes.length?baseline:current,current,changes};
}

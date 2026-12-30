"""Map history uses package-local keys and never carries live resource handles."""
from datetime import datetime
from typing import Literal
from pydantic import Field
from .schemas import StrictModel
from .workspace_models import LayerStyle, MapView, MapWorkspace, Name
from .map_commands import load, signature, capture


class Flags(StrictModel):
    favorite: bool = False
    locked: bool = False
    scale: tuple[int,int] = (0,0)


class Row(StrictModel):
    id: str
    name: Name
    visible: bool
    style: LayerStyle


class Scene(StrictModel):
    view: MapView
    workspace: MapWorkspace | None
    layers: list[Row] = Field(max_length=100)
    flags: dict[str,Flags]


class Step(StrictModel):
    step: int = Field(ge=1,le=9007199254740990)
    action: str = Field(max_length=30)
    time: datetime
    origin: Literal['agent','workbench']
    before: Scene
    after: Scene


class History(StrictModel):
    flags: dict[str,Flags]
    saved: dict[Name,Scene|MapView] = Field(max_length=24)
    past: list[Step] = Field(max_length=30)
    future: list[Step] = Field(max_length=30)


def convert(data, keys, resources=None, validate=None):
    def view(v):
        key=v['terrain_source']
        return {**v,'terrain_source':keys.get(key,key if key in ('auto','none') else 'auto')}

    def flags(values):
        result={}
        for k,v in values.items():
            lo,hi=v.get('scale',(0,0))
            if not 0<=lo<=hi<=2000000000:
                raise ValueError('invalid scale range')
            result[keys[k]]=v
        return result

    def scene(state):
        rows=state['layers']
        if len(rows)!=len(keys) or {r['id'] for r in rows}!=set(keys):
            raise ValueError('snapshot layers do not match package')
        layers=[]
        for r in rows:
            k=keys[r['id']]
            row={**r,'id':k}
            row.pop('resource',None)
            if resources is not None:
                row['resource']=resources[k]
                validate(r['id'],row['style'])
            layers.append(row)
        ws=state['workspace']
        if ws:
            if validate:
                for pane in ws['panes']:
                    for r in pane['layers']:
                        if r['style_override']:
                            validate(r['layer_id'],r['style_override'])
            ws=MapWorkspace.model_validate(ws).remap(keys).model_dump(mode='json')
        return dict(view=view(state['view']),layers=layers,flags=flags(state['flags']),workspace=ws)

    def steps(stack):
        return [{**s,'before':scene(s['before']),'after':scene(s['after'])} for s in stack]

    result=dict(flags=flags(data['flags']),past=steps(data['past']),future=steps(data['future']),saved={})
    for name,entry in data['saved'].items():
        if resources is None:
            result['saved'][name]=scene(entry['value']) if entry['kind']=='snapshot' else view(entry['value'])
        else:
            snap='layers' in entry
            result['saved'][name]=dict(kind='snapshot' if snap else 'bookmark',value=scene(entry) if snap else view(entry))
    return result


def export_history(connection,project):
    data=load(connection,project.id)
    current=signature(capture(project,{}))
    data['saved']={k:v for k,v in data['saved'].items() if v['kind']=='bookmark' or signature(v['value'])==current}
    if not any(data.values()):
        return None
    keys={l.id:'layer:'+str(i) for i,l in enumerate(project.layers)}
    return convert(data,keys)


def import_history(history,project,manifest,prepared):
    from .raster_display import validate_display
    from .vector_style import validate_classification,validate_extrusion
    originals={f'layer:{i}':prepared[l.resource_key] for i,l in enumerate(manifest.project.layers)}
    checked=set()
    def validate(key,style):
        item=LayerStyle.model_validate(style)
        fingerprint=(key,item.model_dump_json())
        if fingerprint in checked:
            return
        checked.add(fingerprint)
        resource,desc,body=originals[key]
        if item.raster:
            if resource.kind!='raster':
                raise ValueError('invalid history raster source')
            validate_display(item.raster,desc.count)
        if item.wms and (resource.kind!='wms' or item.wms.style and item.wms.style not in desc.styles):
            raise ValueError('invalid historical WMS style')
        if item.classification or item.extrusion:
            if resource.kind!='vector':
                raise ValueError('invalid history vector source')
            if item.classification:
                validate_classification(body,item.classification)
            if item.extrusion and item.extrusion.enabled:
                validate_extrusion(body,item.extrusion)
    keys={f'layer:{i}':l.id for i,l in enumerate(project.layers)}
    data=convert(history.model_dump(mode='json'),keys,signature(capture(project,{})),validate)
    steps=data['past']+data['future']
    if len(steps)>30 or len({s['step'] for s in steps})!=len(steps):
        raise ValueError('invalid map history')
    for i,step in enumerate(data['past']+data['future'][::-1],1):
        step['step']=i
    project.revision=max(1,len(steps)+1)
    return data

"""Revision checked cartographic operations. History never rewrites source data."""
import json
import zlib
from datetime import datetime, timezone
from typing import Literal

from pydantic import Field

from .registry import ToolError
from .schemas import StrictModel
from .workspace_models import Identifier, LayerStyle, MapView, MapWorkspace, Name, PaneLayer, LayerGroup, MapFrame


class MapCommand(StrictModel):
    revision: int = Field(ge=1, strict=True)
    action: Literal['layer', 'group', 'camera', 'snapshot', 'bookmark', 'restore', 'forget', 'undo', 'redo', 'replay']
    origin: Literal['workbench', 'agent'] = 'workbench'
    layer_id: Identifier | None = None
    members: list[Identifier] | None = Field(default=None, min_length=1, max_length=100)
    source_id: Identifier | None = None
    name: Name | None = None
    step: int | None = Field(default=None, ge=1)
    visible: bool | None = Field(default=None, strict=True)
    locked: bool | None = Field(default=None, strict=True)
    favorite: bool | None = Field(default=None, strict=True)
    scale: tuple[int, int] | None = None
    style: dict | None = None
    view: dict | None = None


def load(c, key):
    row = c.execute('SELECT record FROM gis_map_history WHERE id=?', (key,)).fetchone()
    return json.loads(zlib.decompress(row[0])) if row else dict(flags={}, saved={}, past=[], future=[])


def store(c, key, data):
    raw = json.dumps(data, separators=(',', ':'), allow_nan=False).encode()
    c.execute('INSERT OR REPLACE INTO gis_map_history VALUES(?,?)', (key, zlib.compress(raw, 1)))


def capture(project, flags):
    return dict(view=project.view.model_dump(mode='json'),
                workspace=project.workspace.model_dump(mode='json') if project.workspace else None,
                layers=[l.model_dump(mode='json', include={'id','resource','name','visible','style'}) for l in project.layers],
                flags=flags)


def signature(state):
    return {v['id']:v['resource'] for v in state['layers']}


def check_locks(before, after):
    def protected(state, key):
        row = next((r for r in state['layers'] if r['id']==key), None)
        return row and (row['name'], row['style'], row['resource'])
    for key, flag in before['flags'].items():
        if not flag.get('locked'):
            continue
        if protected(before, key) != protected(after, key):
            raise ToolError('请先解除图层锁定，再修改样式、名称、数据源或移除图层', 409)
        def overrides(state):
            return {p['id']:r['style_override'] for p in (state['workspace'] or {}).get('panes', [])
                    for r in p['layers'] if r['layer_id']==key}
        a,b = overrides(before),overrides(after)
        if any(a[k]!=b[k] for k in a.keys() & b.keys()):
            raise ToolError('请先解除图层锁定', 409)


def record(c, previous, project, data=None, action='edit', origin='workbench'):
    old = load(c, project.id)
    before = capture(previous, old['flags'])
    data = old.copy() if data is None else data
    data['flags'] = {l.id:data['flags'][l.id] for l in project.layers if l.id in data['flags']}
    after = capture(project, data['flags'])
    if action not in ('undo','redo'):
        check_locks(before, after)
        if signature(before)!=signature(after):
            data['past'], data['future'] = [], []
        elif before!=after:
            if action=='edit':
                action = 'camera' if before['view']!=after['view'] else 'layout' if before['workspace']!=after['workspace'] else 'layer'
            data['past'] = data['past'][-29:] + [dict(step=project.revision+1, action=action, origin=origin,
                time=datetime.now(timezone.utc).isoformat(), before=before, after=after)]
            data['future'] = []
    if data!=old:
        store(c, project.id, data)


def status(repo, key):
    with repo.store._connect() as c:
        c.execute('BEGIN')
        project = repo._project(c,key)
        d = load(c,key)
        return dict(revision=project.revision, flags=d['flags'], bookmarks={k:v['value'] for k,v in d['saved'].items() if v['kind']=='bookmark'}, saved={k:v['kind'] for k,v in d['saved'].items()},
                    history=[{k:v[k] for k in ('step','time','action','origin')} for v in d['past']],
                    redo=len(d['future']))


def apply_state(project, state, data):
    if signature(capture(project, {}))!=signature(state):
        raise ToolError('工程图层或数据版本已改变，无法安全恢复此快照',409)
    layers = {l.id:l for l in project.layers}
    project.layers = [layers[v['id']] for v in state['layers']]
    for layer, row in zip(project.layers,state['layers']):
        layer.name,layer.visible,layer.style = row['name'],row['visible'],LayerStyle.model_validate(row['style'])
    project.view = MapView.model_validate(state['view'])
    project.workspace = MapWorkspace.model_validate(state['workspace']) if state['workspace'] else None
    data['flags'] = state['flags']


def execute(repo, key, req):
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        p = repo._project(c,key)
        if p.revision!=req.revision:
            raise ToolError('工程已变化，请刷新后再试',409)
        data = load(c,key)
        apply_command(repo,p,data,req)
        repo._save_project(c,p,command=(data,req.action,req.origin))
        return p


def apply_command(repo,p,data,req):
    pane = next((q for q in p.workspace.panes if q.id==p.workspace.active_pane_id),None) if p.workspace else None
    view = pane.view if pane else p.view
    action = req.action
    name = (req.name or '').strip()
    if action in ('bookmark','snapshot','restore','forget') and not name:
        raise ToolError('请指定名称',422)
    if action in ('bookmark','snapshot'):
        if name in data['saved'] or len(data['saved'])>=24:
            raise ToolError('名称已存在或已达到 24 项上限',409)
        value = capture(p,data['flags']) if action=='snapshot' else view.model_dump(mode='json')
        data['saved'][name] = dict(kind=action,value=value)
    elif action in ('restore','forget'):
        entry = data['saved'].get(name)
        if not entry:
            raise ToolError('找不到书签或快照',404)
        if action=='forget':
            del data['saved'][name]
        elif entry['kind']=='snapshot':
            apply_state(p,entry['value'],data)
        else:
            req.view = entry['value']
            action = 'camera'
    elif action in ('undo','redo'):
        a,b = ('past','future') if action=='undo' else ('future','past')
        if not data[a]:
            raise ToolError('没有更多操作记录',409)
        step = data[a].pop()
        apply_state(p,step['before' if a=='past' else 'after'],data)
        data[b].append(step)
    elif action=='replay':
        step = next((v for v in data['past'] if v['step']==req.step),None)
        if not step:
            raise ToolError('没有对应的操作记录',404)
        apply_state(p,step['after'],data)
    elif action=='group':
        members = set(req.members or [])
        if not members or not members.issubset({l.id for l in p.layers}):
            raise ToolError('请指定当前工程内的图层',422)
        if not p.workspace:
            frame = MapFrame(id='p1',name='图面 1',view=p.view,fit_mode='manual',
                layers=[PaneLayer(layer_id=l.id, visible=l.visible) for l in p.layers])
            p.workspace = MapWorkspace(layout='single',active_pane_id=frame.id,panes=[frame])
        groups = p.workspace.groups
        for group in groups:
            group.members = [key for key in group.members if key not in members]
        if name:
            parts = name.split('/')
            if any(not part.strip() for part in parts):
                raise ToolError('子分组名称不能为空',422)
            for i in range(len(parts)):
                path = '/'.join(parts[:i+1])
                target = next((g for g in groups if g.name==path),None)
                if target is None:
                    if len(groups)>=100:
                        raise ToolError('图层组数量超过限制',422)
                    target = LayerGroup(name=path,members=[])
                    groups.append(target)
            target.members.extend(dict.fromkeys(req.members))
    elif action=='layer':
        layers = {l.id:l for l in p.layers}
        if req.layer_id not in layers:
            raise ToolError('找不到图层',404)
        layer = layers[req.layer_id]
        flags = data['flags'].setdefault(layer.id,{})
        for k in ('favorite','locked','scale'):
            val = getattr(req,k)
            if val is not None:
                if k=='scale' and not 0<=val[0]<=val[1]<=2000000000:
                    raise ToolError('比例尺分母范围无效',422)
                flags[k] = val
        def row_for(l):
            return next((r for r in pane.layers if r.layer_id==l.id),None) if pane else None
        row = row_for(layer)
        if pane and not row and (req.visible or req.style is not None or req.source_id):
            row = PaneLayer(layer_id=layer.id,visible=bool(req.visible))
            pane.layers.append(row)
        if req.name is not None:
            if not name:
                raise ToolError('图层名称不能为空',422)
            layer.name = name
        if req.visible is not None and (row or not pane):
            (row or layer).visible = req.visible
        if req.style is not None or req.source_id:
            source = layers.get(req.source_id) if req.source_id else layer
            if not source or source.resource.kind!=layer.resource.kind:
                raise ToolError('样式源与目标类型不匹配',422)
            sr = row_for(source)
            style = (sr and sr.style_override) or source.style
            style = LayerStyle.model_validate({**style.model_dump(), **(req.style or {})})
            repo.validate_layer_style(layer.resource,style)
            if row:
                row.style_override = style
            else:
                layer.style = style
    if action=='camera':
        new = MapView.model_validate({**view.model_dump(), **(req.view or {})})
        if new.terrain_source not in ('auto','none') and not any(l.id==new.terrain_source for l in p.layers):
            raise ToolError('地形源不在工程内',422)
        if pane:
            pane.view,pane.fit_mode = new,'manual'
            p.view = p.workspace.panes[0].view
        else:
            p.view = new


class MapPlan(StrictModel):
    revision: int = Field(ge=1, strict=True)
    mode: Literal['preview','apply'] = 'preview'
    steps: list[dict] = Field(min_length=1,max_length=32)


def plan(repo,key,req):
    """Dry runs and execution use the same validation and revision boundary."""
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE' if req.mode=='apply' else 'BEGIN')
        project=repo._project(c,key)
        from .project_sync import compatible
        needs = {'structure','style','link'}
        if any(s.get('action') != 'layer' for s in req.steps):
            needs.add('camera')
        if not compatible(project, req.revision, *needs):
            raise ToolError('工程已变化，请重新预览',409)
        journal=load(c,key)
        def summary():
            active=next((q for q in project.workspace.panes if q.id==project.workspace.active_pane_id),None) if project.workspace else None
            rows=active.layers if active else project.layers
            return {'view':(active.view if active else project.view).model_dump(mode='json'),
                    'visible':[r.layer_id if active else r.id for r in rows if r.visible],
                    'groups':[g.model_dump(mode='json') for g in project.workspace.groups] if project.workspace else [],
                    'flags':{k:v.copy() for k,v in journal['flags'].items()}}
        initial=summary()
        changes=[]
        for i,step in enumerate(req.steps):
            if step.get('action') not in ('camera','layer','group'):
                raise ToolError('批量方案仅支持视角、图层与分组',422)
            cmd=MapCommand.model_validate({**step,'revision':req.revision,'origin':'agent'})
            before=capture(project,journal['flags'].copy())
            before['flags']={k:v.copy() for k,v in before['flags'].items()}
            apply_command(repo,project,journal,cmd)
            after=capture(project,journal['flags'])
            check_locks(before,after)
            changes.append(dict(step=i+1,action=cmd.action,layer_id=cmd.layer_id,
                                changed=[k for k in before if before[k]!=after[k]]))
        check_locks(capture(repo._project(c,key),load(c,key)['flags']),capture(project,journal['flags']))
        if req.mode=='apply':
            repo._save_project(c,project,command=(journal,'batch','agent'))
        return dict(mode=req.mode,revision=project.revision,steps=changes,before=initial,**summary())

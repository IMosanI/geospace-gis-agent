"""Change tracking for clients that edit different parts of the same map."""
from .registry import ToolError

def sections(p):
    w = p.workspace
    panes = w.panes if w else []
    return {
        'structure': (p.name, [(l.id,l.name,l.resource,l.source_revision) for l in p.layers],
                      (w.layout,w.active_pane_id,w.split,w.groups) if w else None,
                      [(v.id,v.name,[r.layer_id for r in v.layers]) for v in panes]),
        'style': ([(l.visible,l.style) for l in p.layers],
                  [[(r.visible,r.style_override) for r in v.layers] for v in panes]),
        'camera': (p.view,[(v.view,v.fit_mode) for v in panes]),
        'link': (w.link,[v.linked for v in panes]) if w else None,
    }


def track(c, before, after, command):
    old, new = sections(before), sections(after)
    stamps = dict(before.channels)
    for key in new:
        if old[key] != new[key]:
            stamps[key] = before.revision + 1
        else:
            stamps.setdefault(key, before.revision)
    if command and command[0] is not None:
        from .map_commands import load
        if command[0].get('flags') != load(c,before.id)['flags']:
            stamps['style'] = before.revision + 1
    after.channels = stamps
    ids = {v.id for v in after.layers}
    for i,l in enumerate(before.layers):
        if l.id not in ids:
            c.execute('INSERT INTO gis_layer_bin(project_id,layer,position,removed) VALUES(?,?,?,CURRENT_TIMESTAMP)',
                      (before.id,l.model_dump_json(),i))


def compatible(p, revision, *keys):
    return revision == p.revision or (1 <= revision < p.revision and
        all(p.channels.get(key,p.revision) <= revision for key in keys))


def delta(repo, pid, since):
    p=repo.get_project(pid)
    if since>p.revision:
        raise ToolError('工程版本不匹配，请重新加载',409)
    changed=[k for k in sections(p) if p.channels.get(k,p.revision)>since]
    result=dict(revision=p.revision,channels=p.channels,updated_at=p.updated_at,changed=changed)
    if 'structure' in changed:
        result['project']=p
    else:
        if 'style' in changed:
            result['layers']=p.layers
        if 'camera' in changed:
            result['view']=p.view
        if changed and p.workspace:
            result['workspace']=p.workspace
    return result

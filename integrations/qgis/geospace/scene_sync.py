"""Project-scoped import into native QGIS bookmarks and layer tree."""
import json
import math
from qgis.core import (QgsBookmark, QgsCoordinateReferenceSystem, QgsReferencedRectangle,
                       QgsRectangle, QgsLayerTreeGroup)


def sync(project, origin, source, status, apply):
    pid=source['id']
    if source['revision']!=status['revision']:
        raise ValueError('GeoSpace project changed. Preview again.')
    workspace=source.get('workspace') or {}
    pane=next((p for p in workspace.get('panes',[]) if p['id']==workspace.get('active_pane_id')),None)
    visible={l['id']:l['visible'] for l in source['layers']}
    if pane:
        visible={r['layer_id']:r['visible'] for r in pane['layers']}
    versions={l['id']:l['resource']['version'] for l in source['layers']}
    groups={k:g['name'] for g in workspace.get('groups',[]) for k in g['members']}
    root=project.layerTreeRoot()
    namespace='GeoSpace '+pid
    nodes=[]
    for node in root.findLayers():
        layer=node.layer()
        if not layer or layer.customProperty('geospace/project','')!=pid or layer.customProperty('geospace/origin','')!=origin:
            continue
        key=layer.customProperty('geospace/layer','')
        if key not in versions or layer.customProperty('geospace/version','')!=versions[key]:
            continue
        nodes.append((node,key))
    result=dict(applied=apply,revision=status['revision'],matched=len(nodes),
                groups=sorted(set(groups.values())),bookmarks=list(status['bookmarks']),history=status['history'])
    if not apply:
        return result
    manager=project.bookmarkManager()
    existing={b.name():b for b in manager.bookmarks() if b.group()==namespace}
    for name,view in status['bookmarks'].items():
        lon,lat=view['center']
        dx=min(180,720/2**view['zoom'])
        dy=dx*.65*max(.05,math.cos(math.radians(lat)))
        rect=QgsRectangle(max(-180,lon-dx),max(-90,lat-dy),min(180,lon+dx),min(90,lat+dy))
        bookmark=existing.get(name) or QgsBookmark()
        bookmark.setName(name)
        bookmark.setGroup(namespace)
        bookmark.setExtent(QgsReferencedRectangle(rect,QgsCoordinateReferenceSystem('EPSG:4326')))
        bookmark.setRotation(view.get('bearing',0))
        if name in existing:
            manager.updateBookmark(bookmark)
        else:
            manager.addBookmark(bookmark)
    for node,key in nodes:
        parent=root
        for part in [namespace]+(groups[key].split('/') if key in groups else []):
            group=next((n for n in parent.children() if isinstance(n,QgsLayerTreeGroup) and n.name()==part),None)
            parent=group or parent.addGroup(part)
        if node.parent()!=parent:
            new=node.clone()
            parent.addChildNode(new)
            node.parent().removeChildNode(node)
            node=new
        node.setItemVisibilityChecked(visible.get(key,False))
    project.writeEntry('GeoSpace','/MapHistory/'+pid,json.dumps(status['history'],ensure_ascii=False))
    project.writeEntry('GeoSpace','/MapViews/'+pid,json.dumps(status['bookmarks'],ensure_ascii=False))
    project.setDirty(True)
    return result

"""Persistent attribute undo/redo using immutable resources; caller owns the transaction."""
import json
from .workspace_models import ResourceRef
from .workspace_store import canonical
from .registry import ToolError
from .geometry import checked_collection
from .data import describe_collection

MAX_HISTORY = 50


def load(connection, project_id, layer):
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gis_attribute_history'").fetchone()
    row = connection.execute('SELECT state FROM gis_attribute_history WHERE project_id=? AND layer_id=?', (project_id, layer.id)).fetchone() if exists else None
    state = json.loads(row[0]) if row else {'entries': [], 'cursor': 0}
    entries, cursor = state['entries'], state['cursor']
    expected = entries[cursor-1]['after'] if cursor else entries[0]['before'] if entries else None
    if expected is not None and expected != layer.resource.model_dump(mode='json'):
        return {'entries': [], 'cursor': 0}
    return state


def persist(connection, project_id, layer_id, state):
    connection.execute('CREATE TABLE IF NOT EXISTS gis_attribute_history (project_id TEXT, layer_id TEXT, state TEXT, PRIMARY KEY(project_id,layer_id))')
    connection.execute('INSERT OR REPLACE INTO gis_attribute_history VALUES (?,?,?)', (project_id, layer_id, canonical(state)))


def summary(state, resource):
    entries, cursor = state['entries'], state['cursor']
    return {'resource': resource, 'can_undo': cursor > 0, 'can_redo': cursor < len(entries),
            'undo_label': entries[cursor-1]['label'] if cursor else None,
            'redo_label': entries[cursor]['label'] if cursor < len(entries) else None}


def history(repo, project_id, layer_id):
    with repo.store._connect() as connection:
        project = repo._project(connection, project_id)
        layer = next((item for item in project.layers if item.id == layer_id), None)
        if layer is None: raise ToolError('layer not found in project', 404)
        return summary(load(connection, project_id, layer), layer.resource.model_dump(mode='json'))


def classification(layer):
    return layer.style.classification.model_dump(mode='json') if layer.style.classification else None


def commit(repo, connection, project, layer, collection, origin, label, *, style=None):
    state = load(connection, project.id, layer)
    before, before_classification = layer.resource.model_dump(mode='json'), classification(layer)
    output_style = style if style is not None else layer.style
    collection['metadata'] = {'origin': origin}
    try:
        collection = checked_collection(collection)
        if output_style.classification:
            from .vector_style import validate_classification
            validate_classification(collection, output_style.classification)
        descriptor = describe_collection(layer.name, collection).model_copy(update={'provenance': origin})
    except ValueError as error: raise ToolError(str(error)) from error
    repo.store._save_dataset_in(connection, descriptor, collection)
    layer.resource = ResourceRef(kind='dataset', id=descriptor.id, version=descriptor.version)
    layer.style = output_style
    layer.source_revision += 1
    repo._save_project(connection, project)
    after = layer.resource.model_dump(mode='json')
    entries = state['entries'][:state['cursor']]
    entries.append({'before': before, 'after': after, 'label': label, 'classification_before': before_classification, 'classification_after': classification(layer)})
    state = {'entries': entries[-MAX_HISTORY:], 'cursor': min(len(entries), MAX_HISTORY)}
    persist(connection, project.id, layer.id, state)
    return {'project_id': project.id, 'layer_id': layer.id, 'previous_resource': before, 'resource': after,
            'preserve_selection': True, 'history': summary(state, after)}


def restore(repo, connection, project, layer, direction):
    state = load(connection, project.id, layer)
    entries, cursor = state['entries'], state['cursor']
    undo = direction == 'undo'
    if undo and not cursor or not undo and cursor == len(entries): raise ToolError('没有可撤销的属性修改' if undo else '没有可重做的属性修改', 409)
    entry = entries[cursor-1 if undo else cursor]
    before_class, after_class = entry['classification_before'], entry['classification_after']
    if before_class != after_class:
        if classification(layer) != (after_class if undo else before_class):
            raise ToolError('字段专题样式已变化，请先恢复对应样式后撤销或重做', 409)
        from .workspace_models import VectorClassification
        value = before_class if undo else after_class
        layer.style = layer.style.model_copy(update={'classification': VectorClassification.model_validate(value) if value else None})
    before = layer.resource.model_dump(mode='json')
    resource = ResourceRef.model_validate(entry['before' if undo else 'after'])
    # Verify old data is still available, without changing feature positions or geometries.
    from .vector_style import resource_collection, validate_classification
    collection = resource_collection(repo, resource)
    if layer.style.classification:
        try: validate_classification(collection, layer.style.classification)
        except ValueError as error: raise ToolError(str(error)) from error
    layer.resource = resource
    layer.source_revision += 1
    state['cursor'] += -1 if undo else 1
    repo._save_project(connection, project)
    persist(connection, project.id, layer.id, state)
    return {'project_id': project.id, 'layer_id': layer.id, 'previous_resource': before,
            'resource': resource.model_dump(mode='json'), 'preserve_selection': True,
            'history': summary(state, resource.model_dump(mode='json'))}

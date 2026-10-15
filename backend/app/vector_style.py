"""Validate graduated display fields without altering source values or geometry."""
from .json_values import finite_web_number
from .registry import ToolError


def validate_classification(collection, settings):
    features = collection.get('features', []) if collection.get('type') == 'FeatureCollection' else [collection]
    if not any(isinstance(feature.get('properties'), dict) and
               finite_web_number(feature['properties'].get(settings.field)) for feature in features):
        raise ToolError('分级字段没有可用数值；请选择数值字段，或先恢复单色样式', 422)


def resource_collection(repo, resource):
    if resource.kind == 'dataset':
        item = repo.store.get_dataset(resource.id)
        if item is None:
            raise ToolError('dataset not found', 404)
        return item[1]
    if resource.kind == 'artifact':
        item = repo.store.get_artifact(resource.id)
        if item is not None and item[0].get('type') in ('Feature', 'FeatureCollection'):
            return item[0]
    raise ToolError('graduated styles require vector feature data', 422)

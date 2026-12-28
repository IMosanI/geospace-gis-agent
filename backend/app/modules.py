"""Controlled, single-process startup module lifecycle; no HTTP mutations."""
from dataclasses import dataclass
from importlib import metadata as importlib_metadata
from importlib import util as importlib_util
import os
from pathlib import Path
import re
from typing import get_args, get_origin
from .schemas import DataRef

from . import registry
from .schemas import GeoModuleSpec


@dataclass(frozen=True)
class ModuleDefinition:
    manifest: GeoModuleSpec
    registrations: tuple[registry.Registration, ...]


class ModuleManager:
    def __init__(self, catalog=None, input_models=None):
        self.catalog = registry._REGISTRY if catalog is None else catalog
        self.input_models = registry.INPUT_MODELS if input_models is None else input_models
        self.definitions = {}
        self.enabled = set()

    def register(self, definition):
        """Stage and validate a manifest before mutating any lifecycle state."""
        manifest = definition.manifest
        identifier = re.compile(r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*$")
        if not identifier.fullmatch(manifest.id) or any(not identifier.fullmatch(id) for id in manifest.dependencies + manifest.tool_ids):
            raise ValueError("module and tool IDs must be lowercase dotted identifiers")
        if not manifest.name.strip() or not manifest.version.strip():
            raise ValueError("module name and version must not be blank")
        if manifest.id in self.definitions:
            raise ValueError("module is already registered: " + manifest.id)
        ids = [item.spec.id for item in definition.registrations]
        if len(ids) != len(set(ids)) or ids != manifest.tool_ids:
            raise ValueError("module tool_ids must match unique registrations")
        owned = {id for value in self.definitions.values() for id in value.manifest.tool_ids}
        if owned.intersection(ids) or set(ids).intersection(self.catalog):
            raise ValueError("tool is already registered or owned")
        if manifest.id in manifest.dependencies or len(manifest.dependencies) != len(set(manifest.dependencies)):
            raise ValueError("invalid module dependencies")
        for item in definition.registrations:
            if not identifier.fullmatch(item.provider):raise ValueError("invalid implementation provider")
            if item.spec.id in {"unsupported", "sources", "workflow", "toolbox"}:
                raise ValueError("tool ID is reserved")
            if not callable(item.handler) or not isinstance(item.model, type) or not issubclass(item.model, registry.BaseModel):
                raise ValueError("invalid tool handler or input model")
            if item.model.model_config.get("extra") != "forbid":
                raise ValueError("module input model must forbid unknown fields")
            if item.spec.input_schema != item.model.model_json_schema():
                raise ValueError("input_schema does not match model")
            def data_reference(annotation):
                return isinstance(annotation,type) and issubclass(annotation,DataRef) or bool(get_args(annotation)) and all(part is type(None) or data_reference(part) for part in get_args(annotation))
            if len(set(item.reference_slots)) != len(item.reference_slots) or any(slot not in item.model.model_fields for slot in item.reference_slots):
                raise ValueError("invalid reference slots")
            if any(not data_reference(item.model.model_fields[slot].annotation) for slot in item.reference_slots):
                raise ValueError("reference slots must accept DataRef")
            all_slots=(*item.reference_slots,*item.reference_lists)
            if len(all_slots)!=len(set(all_slots)) or any(slot not in item.model.model_fields for slot in item.reference_lists):raise ValueError('invalid reference lists')
            if any(get_origin(item.model.model_fields[slot].annotation) is not list or not data_reference(get_args(item.model.model_fields[slot].annotation)[0]) for slot in item.reference_lists):raise ValueError('reference lists must contain DataRef')
            if any(callback is not None and not callable(callback) for callback in (item.preflight, item.eligibility, item.eligibility_context, item.raster_panel)):
                raise ValueError("invalid registration callback")
            if not item.spec.output_kind or len(item.spec.output_kind.split("|")) != len(set(item.spec.output_kind.split("|"))) or set(item.spec.output_kind.split("|")) - {"Feature", "FeatureCollection", "DatasetSummary", "RasterResult", "MapLayout", "PythonReport", "PythonEnvironment"}:
                raise ValueError("unsupported output contract")
        if any(set(item.reference_types)-set((*item.reference_slots,*item.reference_lists)) or set(item.reference_types.values())-{'geometry','raster','connection','resource'} for item in definition.registrations):
            raise ValueError('invalid declared reference types')
        proposed = {**self.definitions, manifest.id: definition}
        self._validate_graph(proposed, require_known=False)
        snapshot = ModuleDefinition(manifest.model_copy(deep=True), tuple(registry.replace(item, spec=item.spec.model_copy(deep=True), reference_slots=tuple(item.reference_slots),reference_lists=tuple(item.reference_lists),reference_types=dict(item.reference_types)) for item in definition.registrations))
        self.definitions[manifest.id] = snapshot

    @staticmethod
    def _validate_graph(definitions, *, require_known):
        visited, active = set(), set()
        def visit(id):
            if id in active:
                raise ValueError("module dependency cycle")
            if id in visited:
                return
            if id not in definitions:
                if require_known:
                    raise ValueError("unknown module dependency: " + id)
                return
            active.add(id)
            for dependency in definitions[id].manifest.dependencies:
                visit(dependency)
            active.remove(id)
            visited.add(id)
        for id in definitions:
            visit(id)

    def enable(self, module_id):
        if module_id not in self.definitions:
            raise ValueError("unknown module: " + module_id)
        if module_id in self.enabled:
            return
        definition = self.definitions[module_id]
        if set(definition.manifest.dependencies) - self.enabled:
            raise ValueError("module dependencies must be enabled first")
        if set(definition.manifest.tool_ids).intersection(self.catalog):
            raise ValueError("tool is already registered")
        # Ownership is authoritative and assigned only after all checks succeed.
        staged = {item.spec.id: registry.replace(item, spec=item.spec.model_copy(update={"module_id": module_id})) for item in definition.registrations}
        self.catalog.update(staged)
        self.input_models.update({id: item.model for id, item in staged.items()})
        self.enabled.add(module_id)

    def disable(self, module_id):
        if module_id not in self.definitions:
            raise ValueError("unknown module: " + module_id)
        if module_id not in self.enabled:
            return
        if any(module_id in self.definitions[id].manifest.dependencies for id in self.enabled if id != module_id):
            raise ValueError("enabled modules depend on this module")
        owned_ids = self.definitions[module_id].manifest.tool_ids
        if any(id not in self.catalog or self.catalog[id].spec.module_id != module_id for id in owned_ids):
            raise ValueError("module tool ownership changed")
        for id in owned_ids:
            self.catalog.pop(id, None)
            self.input_models.pop(id, None)
        self.enabled.remove(module_id)

    def configure(self, disabled=()):
        """Validate entire startup selection before exposing any tools."""
        disabled = set(disabled)
        if disabled - self.definitions.keys():
            raise ValueError("unknown disabled module: " + ", ".join(sorted(disabled - self.definitions.keys())))
        self._validate_graph(self.definitions, require_known=True)
        selected = set(self.definitions) - disabled
        for id in selected:
            if set(self.definitions[id].manifest.dependencies) - selected:
                raise ValueError("enabled module depends on disabled module: " + id)
        proposed = {id: value for id, value in self.catalog.items() if value.spec.module_id not in self.definitions}
        staged = {}
        for id, definition in self.definitions.items():
            if id not in selected:
                continue
            for item in definition.registrations:
                if item.spec.id in proposed or item.spec.id in staged:
                    raise ValueError("tool is already registered")
                staged[item.spec.id] = registry.replace(item, spec=item.spec.model_copy(update={"module_id": id}))
        proposed.update(staged)
        self.catalog.clear()
        self.catalog.update(proposed)
        self.input_models.clear()
        self.input_models.update({id: item.model for id,item in proposed.items()})
        self.enabled = selected

    def list_modules(self):
        return [definition.manifest.model_copy(deep=True, update={"enabled": id in self.enabled}) for id,definition in self.definitions.items()]


_MANAGER = ModuleManager()
_BOOTSTRAPPED = False


def _coerce_module_definitions(value, origin_label):
    if isinstance(value, ModuleDefinition):
        items = [value]
    elif isinstance(value, (list, tuple)) and all(isinstance(v, ModuleDefinition) for v in value):
        items = list(value)
    else:
        raise ValueError(f'external plugin "{origin_label}" must return ModuleDefinition')
    return [
        ModuleDefinition(item.manifest.model_copy(deep=True, update={'source': 'external'}), item.registrations)
        for item in items
    ]


def discover_external_modules(plugin_dirs=None, *, include_entry_points=True):
    """Discover third-party plugin ModuleDefinitions from explicit directories and Python entry points."""
    if plugin_dirs is None:
        raw = os.environ.get('GEOSPACE_PLUGIN_DIRS', '')
        dirs = [Path(part.strip()) for part in raw.split(os.pathsep) if part.strip()]
    else:
        dirs = [Path(part) for part in plugin_dirs if str(part).strip()]

    discovered = []
    seen_files = set()
    for root in dirs:
        if not root.is_dir():
            raise ValueError('plugin directory does not exist: ' + str(root))
        candidates = []
        direct = root / 'geospace_plugin.py'
        if direct.is_file():
            candidates.append(direct)
        for child in sorted(root.iterdir(), key=lambda p: p.name):
            if child.name.startswith(('.', '_')) or not child.is_dir():
                continue
            entry = child / 'geospace_plugin.py'
            if entry.is_file():
                candidates.append(entry)
        for index, entry_path in enumerate(candidates):
            resolved = entry_path.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            mod_name = f'_geospace_ext_{abs(hash(str(resolved)))}_{index}'
            spec = importlib_util.spec_from_file_location(mod_name, resolved)
            if spec is None or spec.loader is None:
                raise ValueError('unable to load plugin module specification: ' + str(resolved))
            mod = importlib_util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if hasattr(mod, 'module_definitions') and callable(mod.module_definitions):
                loaded = mod.module_definitions()
            elif hasattr(mod, 'module_definition') and callable(mod.module_definition):
                loaded = mod.module_definition()
            else:
                raise ValueError('external plugin lacks module_definition(): ' + str(resolved))
            discovered.extend(_coerce_module_definitions(loaded, str(resolved)))

    if include_entry_points:
        try:
            eps = importlib_metadata.entry_points(group='geospace.modules')
        except TypeError:
            eps = importlib_metadata.entry_points().get('geospace.modules', ())
        for ep in sorted(eps, key=lambda item: item.name):
            factory = ep.load()
            loaded = factory() if callable(factory) else factory
            discovered.extend(_coerce_module_definitions(loaded, ep.name))

    return discovered


def bootstrap():
    global _BOOTSTRAPPED
    if _BOOTSTRAPPED:
        return _MANAGER
    from .builtin_modules import definitions, module_definitions
    tools = definitions()
    temporary = ModuleManager({}, {})
    for definition in module_definitions():
        temporary.register(definition)
    for external in discover_external_modules():
        temporary.register(external)
    temporary.configure(part.strip() for part in os.environ.get("GEOSPACE_DISABLED_MODULES", "").split(",") if part.strip())
    ordered = {item.spec.id: temporary.catalog[item.spec.id] for item in tools if item.spec.id in temporary.catalog}
    ordered.update({id: item for id, item in temporary.catalog.items() if id not in ordered})
    if set(ordered).intersection(_MANAGER.catalog):
        raise ValueError("builtin tool registration conflicts with existing tools")
    _MANAGER.definitions = temporary.definitions
    _MANAGER.enabled = temporary.enabled
    _MANAGER.catalog.update(ordered)
    _MANAGER.input_models.update({id: item.model for id,item in ordered.items()})
    _BOOTSTRAPPED = True
    return _MANAGER


def list_modules():
    return bootstrap().list_modules()

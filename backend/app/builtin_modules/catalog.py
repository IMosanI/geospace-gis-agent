"""Trusted built-in definitions own execution, preflight, and decision eligibility."""
from ..registry import Registration, resolve_source
from ..schemas import DataRef, DescribeInput, GeoToolSpec

def source_ref(data):
    return data.source or DataRef(kind="dataset", id=data.dataset_id)


def _describe(data, store):
    reference = source_ref(data)
    descriptor, _, provenance = resolve_source(store, reference)
    if reference.kind == "dataset":
        result = {"type": "DatasetSummary", "dataset": descriptor.model_dump(mode="json")}
    else:
        result = {"type": "DatasetSummary", "source": reference.model_dump(),
                  "summary": descriptor.model_dump(mode="json", exclude={"id", "created_at"})}
    return result, [provenance]


def preflight_describe(data, sources):
    return sources["source"]

def _primary(primary, secondary):
    return primary is not None

def definitions():
    items = [
        ("data.describe", "Source summary", "Describe selected dataset or geometry artifact fields, counts, WGS84 extent and version.", DescribeInput, "DatasetSummary", _describe, ("source",), preflight_describe, _primary, False),
    ]
    return [Registration(GeoToolSpec(id=id, name=name, description=description, input_schema=model.model_json_schema(), version="2.0.0", output_kind=output, output_media_type="application/json" if output == "DatasetSummary" else "application/geo+json"), model, handler, slots, preflight, eligible, feature_id) for id,name,description,model,output,handler,slots,preflight,eligible,feature_id in items]


def module_definition():
    from ..modules import ModuleDefinition
    from ..schemas import GeoModuleSpec
    registrations = tuple(definitions())
    return ModuleDefinition(
        GeoModuleSpec(id="data.catalog", name="Data catalog", version="1.0.0", description="Dataset and geometry artifact summaries.",
                      tool_ids=[item.spec.id for item in registrations]),
        registrations,
    )

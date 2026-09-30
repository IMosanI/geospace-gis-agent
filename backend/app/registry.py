"""Explicit registration couples each executable tool to its input contract."""

from .schemas import BufferInput, DescribeInput, GeoToolSpec, QueryInput

INPUT_MODELS = {"vector.buffer": BufferInput, "data.describe": DescribeInput, "vector.query": QueryInput}
_TOOLS = {
    "vector.buffer": GeoToolSpec(
        id="vector.buffer", name="Point buffer",
        description="Create a metric buffer around one WGS84 point; accepts m or km.",
        input_schema=BufferInput.model_json_schema(),
    ),
    "data.describe": GeoToolSpec(
        id="data.describe", name="Dataset summary",
        description="Describe the selected dataset: fields, feature count, geometry types, WGS84 extent and version. Requires a selected dataset.",
        input_schema=DescribeInput.model_json_schema(), output_media_type="application/json",
    ),
    "vector.query": GeoToolSpec(
        id="vector.query", name="Vector query",
        description="Filter the selected dataset by attribute eq/contains/gte/lte and/or exact intersection with a WGS84 bbox; return matching features. Requires a selected dataset.",
        input_schema=QueryInput.model_json_schema(),
    ),
}


def list_tools() -> list[GeoToolSpec]:
    return list(_TOOLS.values())


def get_tool(tool_id: str) -> GeoToolSpec | None:
    return _TOOLS.get(tool_id)

"""Explicit, inspectable GIS tool registration."""

from .schemas import BufferInput, GeoToolSpec


_TOOLS = {
    "vector.buffer": GeoToolSpec(
        id="vector.buffer",
        name="Point buffer",
        description="Create a metric buffer around one WGS84 point; accepts m or km.",
        input_schema=BufferInput.model_json_schema(),
    )
}


def list_tools() -> list[GeoToolSpec]:
    return list(_TOOLS.values())


def get_tool(tool_id: str) -> GeoToolSpec | None:
    return _TOOLS.get(tool_id)

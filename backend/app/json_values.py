"""JSON numeric restrictions shared by ingestion and Web query inputs."""

import math

MAX_SAFE_INTEGER = 2**53 - 1


def finite_web_number(value) -> bool:
    # Never coerce arbitrary Python integers to float: math.isfinite(10**400)
    # raises OverflowError rather than returning False.
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER
    return (
        isinstance(value, float)
        and math.isfinite(value)
        and (not value.is_integer() or -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER)
    )


def validate_web_json_numbers(value):
    """Inspect all nested JSON values, including GeoJSON foreign members.

    Use an explicit stack so deeply nested JSON does not consume recursion in
    this guard. Accepted values are inspected without rewriting their content.
    """
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, bool):
            continue
        if isinstance(item, (int, float)):
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("JSON numbers must be finite")
            if not finite_web_number(item):
                raise ValueError(
                    "integer exceeds the Web safe range [-9007199254740991, 9007199254740991]; "
                    "use string IDs or string property/foreign values to preserve large integers"
                )
        elif isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, (list, tuple)):
            pending.extend(item)

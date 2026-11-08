"""Assign persistent colors when a new vector layer has no explicit style."""

from colorsys import hsv_to_rgb
from itertools import count

from .workspace_models import LayerStyle

PALETTE = ('#4477aa', '#ee7733', '#228833', '#cc6677', '#aa3377',
           '#66ccee', '#aa6600', '#7777cc', '#44aa99', '#bb4477')


def next_vector_style(layers):
    used = {color.lower() for layer in layers
            for color in (layer.style.color, layer.style.line_color, layer.style.point_color, layer.style.outline)
            if color}

    def candidates():
        yield from PALETTE
        for index in count():
            rgb = hsv_to_rgb((index * 0.38196601125) % 1, 0.65, 0.78)
            yield '#' + ''.join(f'{round(channel * 255):02x}' for channel in rgb)

    color = next(color for color in candidates() if color not in used)
    # Lines use outline by default; points inherit color. All geometry types differ.
    return LayerStyle(color=color, outline=color)

"""GIS calculations with an explicit metric projection and WGS84 output."""

from pyproj import CRS, Transformer
from shapely.geometry import Point, mapping
from shapely.ops import transform

from .schemas import BufferInput


def create_point_buffer(data: BufferInput) -> dict:
    lon, lat = data.geometry.coordinates if data.geometry else data.coordinate
    distance_m = data.distance * (1000 if data.unit == "km" else 1)

    # An azimuthal equidistant CRS centred on the input point makes radial
    # distances from that point meaningful in metres, even at high latitudes.
    local_crs = CRS.from_proj4(
        f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs"
    )
    to_wgs84 = Transformer.from_crs(local_crs, "EPSG:4326", always_xy=True)
    metric_polygon = Point(0, 0).buffer(distance_m, quad_segs=32)
    polygon = transform(to_wgs84.transform, metric_polygon)

    return {
        "type": "Feature",
        "geometry": mapping(polygon),
        "properties": {
            "tool_id": "vector.buffer",
            "center": [lon, lat],
            "distance_m": distance_m,
            "source_crs": "EPSG:4326",
            "output_crs": "EPSG:4326",
            "calculation_crs": "local azimuthal equidistant",
            "area_m2": metric_polygon.area,
        },
    }

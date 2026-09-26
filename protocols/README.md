# GIS Agent API contract, milestone 1

All geographic input and output coordinates are longitude, latitude in EPSG:4326.
The implemented tool is `vector.buffer`. Buffer distance is converted to metres and
computed in a local azimuthal equidistant projection before output as GeoJSON.
The supported radius is greater than zero and at most 100 km.

## Request

`POST /v1/runs` with JSON:

```json
{
  "tool_id": "vector.buffer",
  "prompt": "请在这个点周围做 1 公里缓冲区",
  "input": {
    "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]},
    "distance": 1,
    "unit": "km"
  },
  "context": {"client": "web", "crs": "EPSG:4326"}
}
```

`input.coordinate: [longitude, latitude]` may replace `input.geometry`.
Exactly one point representation is required. The prompt is stored only as
request context in this milestone; it is not parsed by a model. Distance and
unit are explicit fields and determine the calculation.

The response is HTTP 201:

```json
{
  "id": "<uuid>",
  "status": "succeeded",
  "tool_id": "vector.buffer",
  "artifact_id": "<uuid>",
  "error": null,
  "prompt": "请在这个点周围做 1 公里缓冲区",
  "created_at": "<ISO-8601 timestamp>",
  "context": {"client": "web", "crs": "EPSG:4326", "extent": null, "selected_layer_id": null}
}
```

`GET /v1/runs/{id}` returns the same run. `GET /v1/artifacts/{id}`
returns a GeoJSON Feature with Polygon geometry and provenance properties
`tool_id`, `center`, `distance_m`, `source_crs`, `output_crs`,
`calculation_crs`, and `area_m2`.

`GET /v1/tools` returns `{"tools": [GeoToolSpec, ...]}`. Tool specs include
`id`, `name`, `description`, `input_schema`, and
`output_media_type`. `GET /health` returns `{"status": "ok"}`.

This first implementation uses in-memory run and artifact storage; restarting
the server removes them. It does not claim Jev routing or model inference.

## Geographic boundary validation

The first milestone returns one GeoJSON Polygon. Requests whose radius may
cross longitude 180 degrees or reach a pole return HTTP 422 with a clear
validation error before calculation. The guard is intentionally conservative,
so a very close but valid request may also be rejected. Splitting buffers at
the antimeridian and polar-safe rendering belong to a later milestone.

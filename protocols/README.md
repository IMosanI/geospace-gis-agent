# GIS Agent API contract: Web W1

All geographic coordinates are WGS84 longitude/latitude. The executable registry contains `vector.buffer`, `data.describe`, and `vector.query`. Server file paths, expressions, and code execution inputs are not accepted. Invalid input returns HTTP 422; unknown tool, dataset, run, or artifact IDs return HTTP 404.

## Dataset catalog

`POST /v1/datasets` accepts `{name, geojson: FeatureCollection}` and returns HTTP 201 with a DatasetDescriptor:

```json
{
  "id": "<uuid>",
  "name": "Synthetic facilities",
  "version": "sha256:<canonical-content digest>",
  "feature_count": 2,
  "geometry_types": ["Point"],
  "fields": [{"name": "category", "type": "string"}, {"name": "capacity", "type": "number"}],
  "bbox": [114.1, 22.2, 114.2, 22.3],
  "byte_size": 300,
  "created_at": "<ISO-8601 timestamp>"
}
```

The bbox is calculated from actual geometries; a declared bbox never overrides it. Field names retain their original spelling and order of first appearance. Types are string/number/boolean/null/mixed. Null values do not make an otherwise single-type column mixed; a column containing only null values is null. Arrays and objects are represented as mixed. Missing properties do not count as null values for equality queries. Original properties and Feature IDs are retained. An empty FeatureCollection is valid and has bbox=null, fields=[] and geometry_types=[].

This Web prototype accepts JSON numbers with an integer value only in the inclusive range [-9007199254740991, 9007199254740991] (JavaScript safe integers). Ingestion recursively checks the entire GeoJSON, including Feature IDs, properties, nested arrays/objects, coordinates, and foreign members. Unsafe integers return a clear 422 recommending string IDs or string property/foreign values; no accepted integer is silently rewritten or rounded. Use strings for uint64 identifiers and other large exact integers. The restriction uses the parsed numeric value: exponent and decimal notation do not exempt integer-valued floats (for example, 1e20, 1e300, and 9007199254740992.0 return 422). Finite fractional numbers remain supported; NaN and infinities are rejected.

`version` is the SHA-256 digest of canonical UTF-8 GeoJSON, independent of the catalog name. `byte_size` measures that canonical representation. The entire HTTP upload, including JSON whitespace and the name wrapper, is limited to 5 MiB, including streamed requests. The dataset limit is 10000 features. Both limits can be configured with `GEOSPACE_MAX_DATASET_BYTES` and `GEOSPACE_MAX_FEATURES` before starting the service. Oversize HTTP bodies return 413; feature-count or canonical-data-limit violations return 422.

Accepted geometries are non-empty Point, MultiPoint, LineString, MultiLineString, Polygon, and MultiPolygon. Positions have two coordinates, with optional third altitude, all finite numeric values; longitude must be in [-180,180] and latitude in [-90,90]. Booleans and numeric strings are invalid coordinates. Rings must be explicitly closed and have at least four positions; lines have at least two. Invalid topology (including self-intersections and holes outside their shell), null geometries, empty components, and GeometryCollection are rejected. These are prototype restrictions, not full GeoJSON coverage. Bounds and intersection use longitude/latitude without antimeridian wrapping; crossing geometries should be split before import.

Without a CRS declaration the data follows RFC 7946. Legacy named WGS84 `EPSG:4326`, `OGC:CRS84`, `urn:ogc:def:crs:OGC:1.3:CRS84`, and `urn:ogc:def:crs:EPSG::4326` are accepted with the same longitude/latitude semantics. Other CRS declarations at collection, feature, or geometry level return a message asking the user to convert first.

- `GET /v1/datasets` returns `{datasets: DatasetDescriptor[]}`.
- `GET /v1/datasets/{id}` returns one descriptor.
- `GET /v1/datasets/{id}/features` returns the original FeatureCollection with media type `application/geo+json`.

## Registered execution and artifacts

`POST /v1/runs` preserves the existing envelope:

```json
{
  "tool_id": "vector.buffer",
  "prompt": "Create a 1 km buffer around this point",
  "input": {
    "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]},
    "distance": 1,
    "unit": "km"
  },
  "context": {"client": "web", "crs": "EPSG:4326"}
}
```

Each registered tool validates its own input and rejects unknown input fields. The response is HTTP 201 with `{id, status, tool_id, artifact_id, error, prompt, created_at, context, input}`. `input` preserves the executed request parameters for reproduction; execution still uses explicit parameters, not prompt parsing. `GET /v1/runs/{id}` returns the same record. `GET /v1/runs` returns `{runs: RunRecord[]}`, ordered newest first and capped at 50; older IDs remain available. `GET /v1/artifacts/{id}` returns the real tool output with its correct media type.

`vector.buffer` retains `geometry` or `coordinate: [longitude,latitude]` (exactly one), positive `distance`, and `unit: m|km`. Radius is at most 100 km. The calculation uses a local azimuthal equidistant metric projection. The artifact is the existing GeoJSON Feature with Polygon and provenance properties `tool_id`, `center`, `distance_m`, `source_crs`, `output_crs`, `calculation_crs`, and `area_m2`. Requests that may reach a pole or cross the antimeridian are conservatively rejected before calculation.

`data.describe` input is `{dataset_id}`. Its artifact is exactly `{type:"DatasetSummary",dataset:DatasetDescriptor}`, with media type `application/json`; this is metadata, not map geometry.

`vector.query` input is `{dataset_id,bbox?,field?,operator?,value?}`. A bbox is `[west,south,east,north]`, within WGS84 bounds with positive width and height; coordinate strings/booleans are rejected. Geometry intersection uses Shapely `intersects`, including boundary contact and excluding mere envelope overlaps or a bbox inside a polygon hole. The bbox and attribute filter may be combined; omitting both returns all features.

All query values, including nested equality values and the original bbox numbers, use the same finite-number and safe-integer checks before conversion or comparison. Extremely large integers therefore return 422 rather than causing a float-conversion OverflowError. The attribute condition requires field, operator, and an explicitly supplied value together. Unknown fields and incompatible operators return clear 422 errors. Operators are:

- `eq`: type-consistent equality; 100 and 100.0 are both numbers, while true and "100" are distinct. Explicit null matches stored null, not a missing property.
- `contains`: case-insensitive string containment; both the query value and at least one stored field value must be strings.
- `gte` / `lte`: finite numeric comparison; booleans never count as numbers. In a mixed column only numeric feature values can match. A field containing no numeric values is invalid for numeric comparison.

The query artifact has media type `application/geo+json`:

```json
{
  "type": "FeatureCollection",
  "features": [],
  "metadata": {
    "dataset_id": "<uuid>",
    "total_count": 2,
    "matched_count": 0,
    "filters": {"field": "category", "operator": "eq", "value": "missing"}
  }
}
```

A legal zero-hit query creates a succeeded run and a retrievable empty FeatureCollection. Complete matched features, including original properties and IDs, remain in the artifact.

## Persistent local state

Datasets, runs, and artifacts are stored in project-root `.state/geospace.sqlite3`. `GEOSPACE_STATE_DIR` can override the directory for testing or local deployments. IDs survive server restarts. Each operation uses and explicitly closes its own SQLite connection. Run and artifact insertion is one transaction. No source GeoJSON is fetched from arbitrary server paths. Tests override the Store dependency with a separate temporary database and do not touch runtime user data.

## Jev tool selection

`GET /v1/decisions/status` reports whether a server-side TypeSafe credential is configured and never returns it. `POST /v1/decisions/tool` accepts `{goal,dataset_id?}` with a goal of 3-1000 characters. No selected dataset means the candidate list contains only `vector.buffer` plus `unsupported`. A valid selected dataset enables all three real tools. An unknown dataset ID is a 404.

The transmitted state contains the task text, registered tool descriptions, and optional derived dataset metadata (ID, name, version, feature count, geometry types, bbox, and field names/types). Field metadata is bounded to 100 fields and 120 characters per name; truncation is disclosed in the transmitted summary. Features, Feature IDs, and stored property values are never sent. Task text may contain coordinates or any other values the user types.

The existing Choice response contains choice, confidence, probabilities, actual model, token usage, and decision_scope=registered_tool_selection. This endpoint does not execute GIS or infer form parameters. Explicit execution remains required. Unavailable credentials, authentication failures, or malformed upstream responses yield a sanitized 503; manual tool execution stays usable.

`GET /v1/tools` returns `{tools: GeoToolSpec[]}` with id, name, description, input_schema, and output_media_type. `GET /health` returns `{status:"ok"}`.

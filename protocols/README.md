# GIS Agent implemented API contract: Web W7 (W1/W2 compatible IDs)

> 历史 W1–W7 协议资料。当前桌面 GIS 会话、成果发现与原生模型联动见[桌面联动协议](desktop-interop.md) 与[地图范围联动](map-link.md)，共享核心接入参见[开发指南](../docs/development.md)。

This document describes implemented W1–W7 APIs, not the proposed V2 architecture. On 2026-10-05 the user rejected the project direction and usability; provider implementations, unified resources, primary LLM and asynchronous task/event interfaces are planned in the V2 implementation document and are not yet implemented.

All vector geographic coordinates are WGS84 longitude/latitude. The executable registry currently has 15 tools; `GET /v1/tools` is authoritative. The original `vector.buffer`, `data.describe`, `vector.query`, and `vector.intersection` remain compatible. Server file paths, expressions, and code execution inputs are not accepted. Invalid input returns HTTP 422; unknown tool, dataset, run, or artifact IDs return HTTP 404.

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

Each registered tool validates its own input and rejects unknown input fields. The response is HTTP 201 with `{id, status, tool_id, artifact_id, error, prompt, created_at, context, input, tool_version, sources}`. `input` preserves the executed request parameters for reproduction; execution still uses explicit parameters, not prompt parsing. `GET /v1/runs/{id}` returns the same record. `GET /v1/runs` returns `{runs: RunRecord[]}`, ordered newest first and capped at 50; older IDs remain available. `GET /v1/artifacts/{id}` returns the real tool output with its correct media type.

`vector.buffer` retains `geometry` or `coordinate: [longitude,latitude]` (exactly one), positive `distance`, and `unit: m|km`. Radius is at most 100 km. The calculation uses a local azimuthal equidistant metric projection. The artifact is the existing GeoJSON Feature with Polygon and provenance properties `tool_id`, `center`, `distance_m`, `source_crs`, `output_crs`, `calculation_crs`, and `area_m2`. Requests that may reach a pole or cross the antimeridian are conservatively rejected before calculation.

`data.describe` input is `{dataset_id}` or `{source:DataRef}` (exactly one). Dataset input returns `{type:"DatasetSummary",dataset:DatasetDescriptor,metadata}`, with media type `application/json`; this is metadata, not map geometry.

`vector.query` input is `{dataset_id,bbox?,field?,operator?,value?}` or uses `source:DataRef` instead of `dataset_id` (exactly one). A bbox is `[west,south,east,north]`, within WGS84 bounds with positive width and height; coordinate strings/booleans are rejected. Geometry intersection uses Shapely `intersects`, including boundary contact and excluding mere envelope overlaps or a bbox inside a polygon hole. The bbox and attribute filter may be combined; omitting both returns all features.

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

`GET /v1/decisions/status` reports whether a server-side TypeSafe credential is configured and never returns it. `POST /v1/decisions/tool` accepts `{goal,dataset_id?,secondary_dataset_id?}` with a goal of 3-1000 characters. No selected dataset means the candidate list contains only `vector.buffer` plus `unsupported`. A valid selected dataset enables buffer/describe/query. Intersection is eligible only with a valid primary dataset and a secondary dataset containing only Polygon/MultiPolygon geometry (or a legal empty set). An unknown dataset ID is a 404.

The transmitted state contains the task text, registered tool descriptions, and optional derived primary and secondary dataset metadata (ID, name, version, feature count, geometry types, bbox, and field names/types). Field metadata is bounded to 100 fields and 120 characters per name; truncation is disclosed in the transmitted summary. Features, Feature IDs, and stored property values are never sent. Task text may contain coordinates or any other values the user types.

The existing Choice response contains choice, confidence, probabilities, actual model, token usage, and decision_scope=registered_tool_selection. This endpoint does not execute GIS or infer form parameters. Explicit execution remains required. Unavailable credentials, authentication failures, or malformed upstream responses yield a sanitized 503; manual tool execution stays usable.

`GET /v1/tools` returns `{tools: GeoToolSpec[]}` with id, name, description, input_schema, output_media_type, version, and output_kind. `GET /health` returns `{status:"ok"}`.


## Data references, regional buffers and polygon masks

DataRef = {kind:"dataset"|"artifact",id:string}. Artifact references accept only valid Feature/FeatureCollection outputs, never DatasetSummary. Summaries of artifacts return {type:"DatasetSummary",source:DataRef,summary:{name,version,feature_count,geometry_types,fields,bbox,byte_size},metadata}; they do not invent a persistent dataset ID.

All successful artifacts receive metadata with tool_id, tool_version and resolved sources including content versions. Query artifacts retain the W1 dataset_id for dataset inputs, and use an explicit source reference for artifact inputs. Successful and failed RunRecord objects retain actual input, version and resolved sources. Geometric and JSON summary outputs use the same finite/safe-number and final byte limit (default 5 MiB), checked before any artifact write. FeatureCollection outputs also use the 10000-feature/topology rules. All tool input models forbid extra fields; buffer numbers and dissolve reject string/boolean coercion.

vector.buffer additionally accepts {source:DataRef,distance,unit?,dissolve?}. Exactly one of source, coordinate or geometry is required. dissolve defaults to true and is only accepted in data mode. Data mode outputs a FeatureCollection: transform sources to one regional UTM CRS with always_xy, buffer in metres, optionally union, then transform to EPSG:4326. The source must lie in one UTM zone and hemisphere, latitude [-80,84], extent spans at most 5 degrees per axis, at most 1000 source features; radius is positive and at most 100 km. Unsuitable geography is rejected. Empty data succeeds with an empty collection and calculation_crs=null. Metadata exposes input distance/unit, distance_m, calculation_crs, source_count and dissolve. Non-dissolved features preserve source properties/IDs; dissolved geometry records source indices. Point mode retains AEQD and Feature output; unrepresentable tiny buffers are rejected rather than persisted as invalid geometry.

vector.intersection accepts {left:DataRef,right:DataRef}. The right input contains only Polygon/MultiPolygon masks; empty masks are valid. Masks are merged before clipping each left feature, avoiding duplicates caused by overlapping masks. Boundary contact counts. Results retain properties/IDs and provenance source_index/source_id/split_index/split_count. GeometryCollection results are expanded into supported components, including point and line contact; zero output is a succeeded empty collection. A non-polygon mask is rejected even with an empty left input.

## Bounded TaskGraph 1.0.0

POST /v1/workflows accepts schema_version="1.0.0", nonblank name (max200 chars), nodes (1–12), context?, output_node_id?. HTTP body limit: 128 KiB; oversize bodies return413. Context uses the existing strict GeoContext. Each node has a unique nonblank id (max64 chars), registered tool_id, input, and optional depends_on list. NodeRef={node_id:string} is accepted only in declared source/left/right reference slots. Query value objects remain literal JSON and are never evaluated or substituted.

Compilation checks tools and strict input models, duplicate/missing IDs/dependencies, cycles, output_node_id, non-geometry output edges and polygon-mask compatibility before writes. Read-only query propagation validates known fields/types, actual filtered mask types and known buffer-source regional/resource limits. Dynamic geometry is revalidated at execution. The compiler conservatively treats intersection outputs as potentially mixed-dimensional; they cannot directly promise a subsequent polygon mask.

Validated workflows execute synchronously and return201 WorkflowRecord:

{ id, name, status:running|succeeded|failed, created_at, context, graph, nodes, execution_order, final_artifact_id, error }.

The graph retains the original request (with normalized default fields). nodes contains StepRecords with id,tool_id,status:pending|running|succeeded|failed|skipped,run_id?,artifact_id?,error?. execution_order records attempted steps in stable topological order. output_node_id defaults to the last submitted node. Final output is set only if the whole workflow succeeds.

The same versioned controlled dispatcher executes single runs and each graph step. NodeRefs are resolved to the real preceding artifact IDs, recorded in the executed Run input. Each successful run/artifact commits atomically. A tool error creates a failed run without an artifact, keeps earlier outputs, marks all later unexecuted steps skipped and returns a failed workflow; unexpected handler exceptions have sanitized messages. Schema/compile errors return422 without workflow or run writes. Disk/database failures remain infrastructure errors, not disguised geometry errors.

GET /v1/workflows returns {workflows:WorkflowRecord[]} (newest20); GET /v1/workflows/{id} returns the same saved record or404. SQLite migration preserves W1 run/artifact IDs. On Store initialization, previously running workflows become failed with an interrupted message; finished steps remain visible and unexecuted steps become skipped. No automatic resume, cancellation, background queue or complete project restoration is claimed.

Only developer application code can register a spec/input model/handler through register_tool. No HTTP request or model response can register code or run expressions. The test extension proves the same dispatcher works for a new registered summary handler; plugin manifests, loading/disable lifecycle and multiple execution engines remain later milestones.


## Web-W3 anonymous online snapshots

POST /v1/sources accepts {name, kind: ogc_features|arcgis_features, endpoint}; discovery succeeds before SourceRecord is saved. GET /v1/sources returns {sources: []}; GET /v1/sources/{id} returns the saved catalog. SourceRecord contains id, name, kind, endpoint, created_at, collections and collections_truncated. Collection metadata is bounded; imports must actually return supported GeoJSON features.

POST /v1/sources/{id}/import accepts {collection_id, name, bbox?, max_features?} and returns HTTP 201 DatasetDescriptor with source provenance. max_features (default 1000, range 1–10000) is the ceiling for a complete query. bbox uses positive-area WGS84 west, south, east, north. OGC follows constrained next pages and checks declared counts. ArcGIS reads layer Query/GeoJSON/pagination/OID metadata, obtains a fixed where=1=1 + bbox count, then fetches ordered pages, checking unique IDs/OIDs and final count. No arbitrary SQL/CQL/auth/source-path inputs. Empty queries succeed.

DatasetDescriptor.source is optional for compatibility. Remote provenance contains source_id, kind, endpoint, collection_id, query_bbox, fetched_at, feature_count, page_count and complete=true. Snapshot GeoJSON retains original features/IDs/properties and its canonical content SHA. Failed, oversized, incomplete or invalid queries leave no partial dataset. Registered runs add origin only for remote datasets; Jev compact excludes source.

The gateway enforces HTTPS/443, exact host allowlists, public DNS addresses, pinned IP connections, original SNI with certificate validation, and no redirects. It checks paging query/origin/path, response CRS, 16 KiB input, 1 MiB discovery, 5 MiB aggregate data, 10 pages, a 60-second fetch deadline and a 10-second HTTP bound. HTTP 404 indicates an unknown source; 422 invalid parameters; 502 upstream/data failures; 413 resource ceilings.

GEOSPACE_SOURCE_DNS=system (default) or google_doh is explicit. The optional Google JSON resolver has a fixed bounded endpoint; every A/AAAA result must be public. GEOSPACE_SOURCE_HOSTS overrides the exact deployment host list. This changes neither the OS DNS settings nor user credential files. No HTTP allowlist changes, live-layer updates or standard-certification claim are provided.


## Web W4: controlled module contributions

GET /v1/modules returns {modules:[{id,name,version,description,dependencies,enabled,tool_ids}]}. GET /v1/tools contains enabled registrations only, with additive module_id ownership. Existing four tool IDs, version 2.0.0, input shapes and graph schema 1.0.0 remain unchanged.

ModuleManager stages manifests and validates strict input schemas, DataRef slots, unique ownership and dependencies before catalog changes. Developer-owned preflight and eligibility callbacks serve workflows and Jev without built-in ID branches. SourceState.fields_known distinguishes unknown from known-empty fields; undeclared extension details remain conservative. No eligible candidates returns controlled 503 without a model request.

GEOSPACE_DISABLED_MODULES is a startup-only comma-separated selection of exact known module IDs. Unknown modules, cycles or enabled dependencies on disabled modules fail startup. No HTTP lifecycle mutation or remote code loading is exposed. Disabled tools return run 404 / workflow preflight 422; saved runs, datasets and artifacts remain readable.


## Web W5: controlled source adapters and static GeoJSON

GET /v1/source-adapters returns {adapters:[{kind,name,description,version}]}. Built-ins are ogc_features, arcgis_features and geojson, version1.0.0. SourceKind is a bounded lowercase identifier; registry lookup rejects unknown kinds with422 before network access. HTTP cannot install adapters.

GeoJSON endpoint is an anonymous HTTPS FeatureCollection document with collection_id=data. Discovery reads at most1MiB; import validates the complete document (5MiB/10000 absolute features), then applies exact WGS84 bbox intersection locally. max_features caps the full matched result; failures leave no partial dataset. IDs/properties survive. CRS, duplicates, finite/safe numbers, topology and partial-response markers are checked before filtering. text/plain is opt-in only for GeoJSON.

SourceRecord and SourceProvenance add optional adapter_version; legacy values defaultnull. All adapters retain common URL/DNS/TLS/deadline policy, final absolute5MiB/10000-feature guards, bounded page_count and central discovery truncation flags. Existing run/graph endpoints remain compatible.


## Web W6/W7: typed rasters, assets and bounded natural-language plans

Default enabled modules: vector.analysis, data.catalog, raster.analysis, insar.analysis, map.cartography. There are 15 executable logical tools; the catalog is authoritative. The original four APIs and TaskGraph 1.0.0 remain compatible. Raster refs use {kind:"raster"|"artifact",id}; geometry refs remain {kind:"dataset"|"artifact",id}. NodeRefs are resolved only in declared slots and checked against geometry/raster types before writes.

GET /v1/rasters returns {rasters:RasterDescriptor[]}. POST /v1/rasters?name=... accepts raw GeoTIFF bytes (not JSON or a server path), returns201 RasterDescriptor. Boundaries:32MiB,1048576 pixels,4194304 total band cells,16 bands; GTiff only, CRS and finite affine required. All TIFF directories/SubIFDs and decoded blocks are checked before native reading. POST /v1/rasters/demo returns two synthetic rasters plus four synthetic facility points; it does not represent observed research data. GET /v1/rasters/{id}, /download.tif and /preview.png?band=N read saved resources. Preview pixels are reprojected into EPSG:3857 with transparent NoData; band must be1..count.

RasterResult is a JSON manifest with persisted raster_id, descriptor, preview and download_url. Generated TIFF bytes and the artifact/run commit atomically. MapLayout is a JSON manifest with an SVG asset; GET /v1/artifacts/{id}/assets/map.svg returns it. JSON inputs/outputs remain finite and within web-safe limits. No arbitrary external asset URL, remote GDAL path or executable handler is supplied by HTTP/model input.

New tools: raster.describe, raster.ndvi, raster.threshold, raster.clip, raster.stats, raster.points, raster.reproject; insar.describe, insar.normalize, insar.anomaly; map.compose. Their exact input_schema is returned by GET /v1/tools. NDVI uses explicit bands, optional calibration overrides and quality classes; stored scale/offset apply once. Raster points return complete FeatureCollection capped2000, rejecting oversized matches. InSAR requires quantity, original unit, sign and reference; canonical output is mm or mm/year with positive toward sensor. LOS is not automatically interpreted as vertical motion. Map composition fits nonempty result bounds; optional extent is a WGS84 fallback for empty results. SVG has a clipped map frame, escaped text, grid, north arrow, legend, approximate scale and source version.

GET /v1/resources returns STAC metadata snapshots. POST /v1/resources/stac/search accepts collection, bbox?, datetime?, limit1..20; fixed Earth Search provider, response bound1MiB. Saved time/footprint/assets/scale/offset are metadata only; no COG pixels are downloaded, signed/local asset URIs are suppressed. Metadata batches commit atomically, malformed batches do not create resources.

POST /v1/plans accepts {goal,dataset_id?,raster_id?,threshold?,distance_m?,insar?}. Optional InSAR declarations may contain only band/quantity/unit/positive_direction/reference, never an alternative source. It returns201 a saved plan with id,goal,created_at,decision,graph?,notes,parameters. GET /v1/plans returns newest20 plans. The planning request uses Jev Choice over eligible workflow.vegetation/workflow.insar_facilities/workflow.facility_coverage plus unsupported; unavailable credentials/upstream failures return503 without rule masquerading as a model response. Only goal and derived bounded selected-resource metadata are sent, not pixels/features/asset URIs or reference text stored in provenance.

A successful supported plan compiles a five-node DAG but creates no GIS runs. Unsupported returnsgraph=null. Unknown resources, nonnumeric/bool/nonfinite overrides, invalid InSAR declarations or compile failures reject422 with no plan/flow/run writes. Explicit POST /v1/workflows remains the sole execution action; each actual run records resolved preceding artifact IDs. Strict threshold comparisons use nextafter against Float64 calculations; the draft discloses default bands/classes/category codes for review. This is bounded template planning, not unrestricted model-generated code or arbitrary task decomposition.

PWA production service worker caches only application shell/assets. /v1, health, cross-origin and non-GET requests stay network-only. No offline GIS, user-pixel caching, mobile installation or multi-user deployment guarantee is implied.

"""Sample third-party external GIS plugin: Low-altitude UAV airspace clearance & conflict check."""
import math

from pydantic import Field, model_validator
from pyproj import CRS, Transformer
from shapely.geometry import mapping, shape
from shapely.ops import transform as transform_geometry, unary_union

from app.geometry import checked_collection
from app.modules import ModuleDefinition
from app.registry import Registration, SourceState, resolve_source
from app.schemas import DataRef, DatasetField, GeoModuleSpec, GeoToolSpec, StrictModel, ToolLocalization


class AirspaceCheckInput(StrictModel):
    sites: DataRef
    restricted_zones: DataRef | None = None
    core_radius_m: float = Field(
        default=500.0,
        gt=0,
        le=50000.0,
        strict=True,
        allow_inf_nan=False,
        description='起降核心管控半径（米）',
    )
    warning_radius_m: float = Field(
        default=1500.0,
        gt=0,
        le=100000.0,
        strict=True,
        allow_inf_nan=False,
        description='外围预警空域外半径（米），需大于 core_radius_m',
    )

    @model_validator(mode='after')
    def check_radii(self):
        if self.warning_radius_m <= self.core_radius_m:
            raise ValueError('warning_radius_m 必须严格大于 core_radius_m')
        return self


def _local_utm_epsg(features) -> str:
    lons: list[float] = []
    lats: list[float] = []
    for feat in features:
        geom = shape(feat['geometry'])
        c = geom.centroid
        lons.append(float(c.x))
        lats.append(float(c.y))
    mean_lon = sum(lons) / len(lons)
    mean_lat = sum(lats) / len(lats)
    zone = max(1, min(60, int(math.floor((mean_lon + 180.0) / 6.0)) + 1))
    base = 32600 if mean_lat >= 0 else 32700
    return f'EPSG:{base + zone}'


def preflight(data: AirspaceCheckInput, sources: dict[str, SourceState]) -> SourceState:
    site_state = sources['sites']
    if not site_state.descriptor.geometry_types:
        raise ValueError('起降点/航路图层必须包含有效的空间要素')
    if 'restricted_zones' in sources:
        rz_types = set(sources['restricted_zones'].descriptor.geometry_types)
        if rz_types - {'Polygon', 'MultiPolygon'}:
            raise ValueError('禁飞区/障碍区图层必须为 Polygon 或 MultiPolygon 面要素')
    fields = [
        DatasetField(name='site_index', type='number'),
        DatasetField(name='site_name', type='string'),
        DatasetField(name='zone_tier', type='string'),
        DatasetField(name='radius_m', type='number'),
        DatasetField(name='area_km2', type='number'),
        DatasetField(name='conflict_count', type='number'),
        DatasetField(name='conflict_area_m2', type='number'),
        DatasetField(name='risk_level', type='string'),
    ]
    return SourceState(
        site_state.descriptor.model_copy(
            update={
                'geometry_types': ['Polygon', 'MultiPolygon'],
                'fields': fields,
            }
        ),
        fields_known=True,
    )


def execute(data: AirspaceCheckInput, store):
    _, site_col, site_parent = resolve_source(store, data.sites)
    site_features = site_col.get('features') or []
    if not site_features:
        raise ValueError('起降点/航路图层没有要素')

    parents = [site_parent]
    rz_polys_wgs84 = []
    if data.restricted_zones is not None:
        _, rz_col, rz_parent = resolve_source(store, data.restricted_zones)
        parents.append(rz_parent)
        for feat in rz_col.get('features') or []:
            geom = shape(feat['geometry'])
            if geom.geom_type not in ('Polygon', 'MultiPolygon'):
                raise ValueError('禁飞区图层必须全部为面要素')
            if not geom.is_empty:
                rz_polys_wgs84.append(geom)

    utm_crs = CRS.from_user_input(_local_utm_epsg(site_features))
    fwd = Transformer.from_crs('EPSG:4326', utm_crs, always_xy=True).transform
    bwd = Transformer.from_crs(utm_crs, 'EPSG:4326', always_xy=True).transform
    rz_metric = [transform_geometry(fwd, g) for g in rz_polys_wgs84]

    out_features = []
    report_rows = []
    risk_counts = {'restricted': 0, 'warning': 0, 'clear': 0}

    for idx, feat in enumerate(site_features, 1):
        props = feat.get('properties') or {}
        site_name = str(props.get('name') or props.get('Name') or f'Site-{idx}')
        metric_geom = transform_geometry(fwd, shape(feat['geometry']))
        core_buf = metric_geom.buffer(data.core_radius_m, quad_segs=24)
        warn_ring = metric_geom.buffer(data.warning_radius_m, quad_segs=24).difference(core_buf)

        def eval_zone(tier_label: str, radius_val: float, zone_geom):
            conflicts = [rz for rz in rz_metric if zone_geom.intersects(rz)]
            conflict_area = 0.0
            if conflicts:
                merged = unary_union([zone_geom.intersection(rz) for rz in conflicts])
                conflict_area = float(merged.area)
            has_conflict = conflict_area > 1e-3 or (bool(conflicts) and tier_label == 'core')
            if tier_label == 'core':
                risk = 'restricted' if has_conflict else 'clear'
            else:
                risk = 'warning' if has_conflict else 'clear'
            risk_counts[risk] += 1
            wgs_geom = transform_geometry(bwd, zone_geom)
            out_props = {
                'site_index': idx,
                'site_name': site_name,
                'zone_tier': tier_label,
                'radius_m': float(radius_val),
                'area_km2': round(float(zone_geom.area) / 1_000_000.0, 6),
                'conflict_count': len(conflicts),
                'conflict_area_m2': round(conflict_area, 2),
                'risk_level': risk,
            }
            out_features.append(
                {
                    'type': 'Feature',
                    'id': f'{idx}-{tier_label}',
                    'geometry': mapping(wgs_geom),
                    'properties': out_props,
                }
            )
            report_rows.append(out_props)

        eval_zone('core', data.core_radius_m, core_buf)
        if not warn_ring.is_empty:
            eval_zone('warning', data.warning_radius_m, warn_ring)

    collection = checked_collection(
        {
            'type': 'FeatureCollection',
            'features': out_features,
            'metadata': {
                'operation': 'lowaltitude.airspace_check',
                'utm_crs': utm_crs.to_string(),
                'core_radius_m': data.core_radius_m,
                'warning_radius_m': data.warning_radius_m,
                'report': {
                    'title': '低空空域净空与禁飞区评估表',
                    'columns': [
                        'site_index',
                        'site_name',
                        'zone_tier',
                        'radius_m',
                        'area_km2',
                        'conflict_count',
                        'conflict_area_m2',
                        'risk_level',
                    ],
                    'rows': report_rows,
                    'summary': {
                        'site_count': len(site_features),
                        **risk_counts,
                    },
                },
            },
        }
    )
    return collection, parents


def module_definition() -> ModuleDefinition:
    spec = GeoToolSpec(
        id='lowaltitude.airspace_check',
        name='Low-Altitude Airspace Clearance Check',
        description='Compute metric core/warning airspace protection rings around UAV takeoff sites or corridors and evaluate restricted-zone intersections.',
        input_schema=AirspaceCheckInput.model_json_schema(),
        version='1.0.0',
        output_kind='FeatureCollection',
        output_media_type='application/geo+json',
        localizations={
            'zh-CN': ToolLocalization(
                name='低空空域净空评估',
                description='围绕无人机起降点或航路生成局部 UTM 核心管控圈与预警外环，并核查与禁飞区/障碍面的净空冲突及影响面积。',
                aliases=['低空', '无人机', '空域', '禁飞区', '净空评估', 'uav', 'airspace', 'no-fly zone'],
            )
        },
    )
    reg = Registration(
        spec,
        AirspaceCheckInput,
        execute,
        ('sites', 'restricted_zones'),
        preflight,
        reference_types={'sites': 'geometry', 'restricted_zones': 'geometry'},
        eligibility=lambda primary, secondary: primary is not None,
        eligibility_context=lambda context: context.get('dataset') is not None,
    )
    manifest = GeoModuleSpec(
        id='lowaltitude.airspace',
        name='低空空域安全分析扩展',
        version='1.0.0',
        description='外部插件示例：提供无人机起降点多级空域保护环与禁飞区冲突净空评估工具。',
        source='external',
        tool_ids=[spec.id],
    )
    return ModuleDefinition(manifest, (reg,))

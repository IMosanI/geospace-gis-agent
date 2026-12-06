"""Real QGIS (.qgs, .qgz, portable bundle .zip) import, style mapping, security, and rebind tests."""

import base64
from io import BytesIO
import json
from types import SimpleNamespace
import zipfile

from fastapi.testclient import TestClient
import numpy as np
from pyogrio import raw
from pyproj import CRS, Transformer
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Point

from app import workspace_api
from app.layer_resources import project_availability
from app.main import app
from app.qgis_projects import MAX_QGS_BYTES, QgisImport, import_qgis_xml
from app.registry import ToolError
from app.workspace_store import WorkspaceStore


@pytest.fixture
def api(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        yield client, repo


def _import_zip(client, blob, key="qgis-zip-1", name=None):
    return client.post(
        "/v1/project-packages/import",
        content=blob,
        params={"name": name} if name is not None else None,
        headers={"content-type": "application/zip", "X-Geospace-Request-Key": key},
    )


def _sample_qgs_xml(*, crs_authid="EPSG:3857", wms_url="https://ows.terrestris.de/osm/service"):
    forward = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    xmin, ymin = forward.transform(114.0, 22.2)
    xmax, ymax = forward.transform(114.3, 22.4)
    return f"""<!---->
<qgis version="3.36.0" projectname="ignored-fallback">
  <title>香港流域调查工程</title>
  <projectCrs>
    <spatialrefsys>
      <authid>{crs_authid}</authid>
    </spatialrefsys>
  </projectCrs>
  <mapcanvas name="theMapCanvas">
    <destinationsrs>
      <spatialrefsys><authid>EPSG:3857</authid></spatialrefsys>
    </destinationsrs>
    <extent>
      <xmin>{xmin}</xmin><ymin>{ymin}</ymin><xmax>{xmax}</xmax><ymax>{ymax}</ymax>
    </extent>
  </mapcanvas>
  <layer-tree-group checked="Qt::Checked">
    <custom-order enabled="1">
      <item>lyr_osm</item>
      <item>lyr_pts</item>
      <item>lyr_pg</item>
      <item>lyr_dem</item>
      <item>lyr_wms</item>
    </custom-order>
    <layer-tree-layer id="lyr_osm" name="OpenStreetMap" checked="Qt::Checked"/>
    <layer-tree-group name="监测专题" checked="Qt::Unchecked">
      <layer-tree-layer id="lyr_pts" name="监测站点" checked="Qt::Checked"/>
    </layer-tree-group>
    <layer-tree-layer id="lyr_pg" name="数据库表" checked="Qt::Checked"/>
    <layer-tree-layer id="lyr_dem" name="地形高程" checked="Qt::Checked"/>
    <layer-tree-layer id="lyr_wms" name="在线底图服务" checked="Qt::Checked"/>
  </layer-tree-group>
  <projectlayers>
    <maplayer type="raster">
      <id>lyr_osm</id>
      <layername>OpenStreetMap</layername>
      <provider>wms</provider>
      <datasource>type=xyz&amp;url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&amp;zmax=19&amp;zmin=0</datasource>
    </maplayer>
    <maplayer type="vector">
      <id>lyr_pts</id>
      <layername>监测站点</layername>
      <provider>ogr</provider>
      <datasource>./data/study.gpkg|layername=stations|subset="pop" &gt; 10</datasource>
      <layerOpacity>0.8</layerOpacity>
      <renderer-v2 type="graduatedSymbol" attr="score">
        <classificationMethod id="Quantile"/>
        <colorramp type="gradient" name="Reds">
          <Option type="Map"><Option name="color1" value="255,245,240,255"/></Option>
        </colorramp>
        <ranges>
          <range lower="0" upper="50" symbol="0"/>
          <range lower="50" upper="100" symbol="1"/>
          <range lower="100" upper="200" symbol="2"/>
        </ranges>
        <symbols>
          <symbol name="0" type="marker" alpha="1">
            <layer class="SimpleMarker">
              <Option type="Map">
                <Option name="color" value="220,38,38,255"/>
                <Option name="outline_color" value="255,255,255,255"/>
                <Option name="size" value="6"/>
              </Option>
            </layer>
          </symbol>
        </symbols>
      </renderer-v2>
    </maplayer>
    <maplayer type="vector">
      <id>lyr_pg</id>
      <layername>数据库表</layername>
      <provider>postgres</provider>
      <datasource>dbname='gis' host=db.internal port=5432 user='alice' password=super_secret_pw table="public"."parcels" (geom)</datasource>
      <renderer-v2 type="categorizedSymbol" attr="kind">
        <symbols>
          <symbol name="0" type="fill" alpha="0.9">
            <layer class="SimpleFill">
              <prop k="color" v="16,185,129,255"/>
              <prop k="outline_color" v="6,78,59,255"/>
              <prop k="outline_width" v="2.5"/>
            </layer>
          </symbol>
        </symbols>
      </renderer-v2>
    </maplayer>
    <maplayer type="raster">
      <id>lyr_dem</id>
      <layername>地形高程</layername>
      <provider>gdal</provider>
      <datasource>./rasters/dem.tif</datasource>
      <layerOpacity>0.9</layerOpacity>
      <pipe>
        <rasterrenderer type="singlebandpseudocolor" band="1" classificationMin="10.0" classificationMax="500.0" opacity="1">
          <rastershader>
            <colorrampshader minimumValue="10.0" maximumValue="500.0">
              <colorramp type="gradient" name="terrain"/>
            </colorrampshader>
          </rastershader>
        </rasterrenderer>
      </pipe>
    </maplayer>
    <maplayer type="raster">
      <id>lyr_wms</id>
      <layername>在线底图服务</layername>
      <provider>wms</provider>
      <datasource>crs=EPSG:3857&amp;format=image/png&amp;layers=OSM-WMS&amp;styles=&amp;url={wms_url}</datasource>
    </maplayer>
  </projectlayers>
</qgis>"""


def test_qgs_standalone_import_maps_view_order_styles_wms_and_sanitized_placeholders(api):
    client, repo = api
    response = client.post(
        "/v1/project-packages/qgis",
        json={"request_key": "qgs-http-1", "xml": _sample_qgs_xml(), "filename": "watershed.qgs"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["format"] == "qgis-qgs"
    assert body["summary"] == {"layers": 4, "resources": 1, "missing_resources": 3, "external_resources": 1}
    assert any("分组" in w for w in body["warnings"])
    assert any("super_secret_pw" not in w for w in body["warnings"])

    project = repo.get_project(body["project"]["id"])
    assert project.name == "香港流域调查工程"
    assert project.view.crs == "EPSG:3857"
    assert project.view.basemap == "osm"
    assert project.view.center[0] == pytest.approx(114.15, abs=0.05)
    assert project.view.center[1] == pytest.approx(22.3, abs=0.05)
    assert 9.0 <= project.view.zoom <= 13.0

    # XYZ OSM layer became basemap; remaining 4 preserve topmost-first order
    assert [layer.name for layer in project.layers] == ["监测站点", "数据库表", "地形高程", "在线底图服务"]
    pts, pg, dem, wms_lyr = project.layers
    # Parent group was unchecked -> child becomes hidden
    assert pts.visible is False
    assert pts.style.classification is not None
    assert pts.style.classification.field == "score"
    assert pts.style.classification.method == "quantile"
    assert pts.style.classification.classes == 3
    assert pts.style.classification.palette == "warm"
    assert pts.style.point_color == "#dc2626"
    assert pts.style.point_radius == 6
    assert pts.legacy_source is not None
    assert pts.legacy_source.origin == "qgis"
    assert pts.legacy_source.layer == "stations"

    # Categorized symbol simplified cleanly & DB password sanitized
    assert pg.style.color == "#10b981"
    assert pg.style.outline == "#064e3b"
    assert pg.style.width == 2.5
    assert pg.style.classification is None
    assert "super_secret_pw" not in pg.legacy_source.path
    assert "password=***" in pg.legacy_source.path

    # Raster singlebandpseudocolor mapped
    assert dem.style.raster is not None
    assert dem.style.raster.palette == "terrain"
    assert dem.style.raster.stretch == "manual"
    assert (dem.style.raster.minimum, dem.style.raster.maximum) == (10.0, 500.0)

    # WMS restored disconnected
    statuses = project_availability(repo, project.id)["layers"]
    assert [s["status"] for s in statuses] == ["missing", "missing", "missing", "disconnected"]
    assert statuses[0]["reason"].startswith("QGIS 源文件：")
    assert "stations" in statuses[0]["reason"]


def test_qgs_rebind_with_gdb_zip_clears_missing_state_and_preserves_style(api, tmp_path):
    client, repo = api
    response = client.post(
        "/v1/project-packages/qgis",
        json={"request_key": "qgs-rebind-1", "xml": _sample_qgs_xml(), "name": "可重绑工程"},
    )
    assert response.status_code == 201
    project = response.json()["project"]
    pts = project["layers"][0]

    # Create a real OpenFileGDB .gdb.zip matching the 'score' numeric field
    gdb_dir = tmp_path / "stations.gdb"
    forward = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    p = forward.transform(114.1694, 22.3193)
    raw.write(
        gdb_dir,
        geometry=np.array([Point(*p).wkb], dtype=object),
        field_data=[np.array([88.5], dtype=np.float64)],
        fields=["score"],
        layer="stations",
        driver="OpenFileGDB",
        geometry_type="Point",
        crs=CRS.from_epsg(3857).to_wkt(),
    )
    zbuf = BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as arc:
        for item in sorted(gdb_dir.iterdir()):
            arc.write(item, f"stations.gdb/{item.name}")
    imported = client.post(
        "/v1/files/import",
        json={"filename": "stations.gdb.zip", "content_base64": base64.b64encode(zbuf.getvalue()).decode()},
    )
    assert imported.status_code == 201, imported.text

    rebound = client.post(
        f"/v1/projects/{project['id']}/layers/{pts['id']}/rebind",
        json={
            "revision": project["revision"],
            "expected_resource": pts["resource"],
            "resource": imported.json()["resource"],
        },
    )
    assert rebound.status_code == 200, rebound.text
    assert project_availability(repo, project["id"])["layers"][0]["status"] == "ready"
    assert rebound.json()["layers"][0]["style"]["classification"]["field"] == "score"


def test_qgs_unsupported_crs_fallback_and_idempotency(api):
    client, repo = api
    xml = _sample_qgs_xml(crs_authid="EPSG:999999")
    first = import_qgis_xml(repo, QgisImport(request_key="idem-1", xml=xml, name="工程A"))
    assert first["project"]["view"]["crs"] == "EPSG:3857"
    assert any("不支持" in w for w in first["warnings"])
    second = import_qgis_xml(repo, QgisImport(request_key="idem-1", xml=xml, name="工程A"))
    assert second["reused"] is True
    assert second["project"]["id"] == first["project"]["id"]
    with pytest.raises(ToolError, match="重试标识"):
        import_qgis_xml(repo, QgisImport(request_key="idem-1", xml=xml, name="工程B"))


def test_qgs_security_rejects_doctype_entity_and_oversize(api):
    client, repo = api
    xxe = '<!DOCTYPE qgis [<!ENTITY x "secret">]><qgis version="3.36"><title>&x;</title></qgis>'
    r1 = client.post("/v1/project-packages/qgis", json={"request_key": "xxe-1", "xml": xxe})
    assert r1.status_code == 422
    assert repo.list_projects() == []
    r2 = client.post("/v1/project-packages/qgis", content=b"x" * (MAX_QGS_BYTES + 65 * 1024))
    assert r2.status_code == 413


def test_qgz_direct_import_succeeds(api):
    client, repo = api
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as arc:
        arc.writestr("study.qgs", _sample_qgs_xml().encode("utf-8"))
        arc.writestr("study.qgd", b"sqlite-stub")
    response = _import_zip(client, buf.getvalue(), key="qgz-1", name="QGZ测试")
    assert response.status_code == 201, response.text
    assert response.json()["format"] == "qgis-qgz"
    assert response.json()["project"]["name"] == "QGZ测试"


def _build_portable_qgis_bundle(tmp_path, *, wrap_in_qgz=False):
    forward = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    # 1. Multi-layer GeoPackage (with missing CRS to verify QGS SRS fallback too!)
    gpkg_path = tmp_path / "vector.gpkg"
    pts = [forward.transform(114.15, 22.30), forward.transform(114.16, 22.31)]
    raw.write(
        gpkg_path,
        geometry=np.array([Point(*p).wkb for p in pts], dtype=object),
        field_data=[np.array([10.0, 20.0], dtype=np.float64)],
        fields=["val"],
        layer="sites",
        driver="GPKG",
        geometry_type="Point",
        crs=CRS.from_epsg(3857).to_wkt(),
    )
    # 2. Shapefile with missing value for 'bad_field' to verify classification graceful fallback
    shp_path = tmp_path / "roads.shp"
    raw.write(
        shp_path,
        geometry=np.array([Point(*forward.transform(114.17, 22.32)).wkb], dtype=object),
        field_data=[np.array(["文本"], dtype=object)],
        fields=["label"],
        layer="roads",
        driver="ESRI Shapefile",
        geometry_type="Point",
        crs=CRS.from_epsg(3857).to_wkt(),
    )
    # 3. File Geodatabase directory inside ZIP
    gdb_dir = tmp_path / "parcels.gdb"
    raw.write(
        gdb_dir,
        geometry=np.array([Point(*forward.transform(114.18, 22.33)).wkb], dtype=object),
        field_data=[np.array([5], dtype=np.int32)],
        fields=["rank"],
        layer="blocks",
        driver="OpenFileGDB",
        geometry_type="Point",
        crs=CRS.from_epsg(3857).to_wkt(),
    )
    # 4. GeoTIFF raster (2 bands)
    values = np.array([[[1, 2], [3, 4]], [[5, 6], [7, 8]]], dtype="int16")
    with MemoryFile() as mem:
        with mem.open(
            driver="GTiff", width=2, height=2, count=2, dtype="int16",
            crs="EPSG:3857", transform=from_origin(12700000, 2550000, 100, 100),
        ) as ds:
            ds.write(values)
        tif_bytes = mem.read()

    qgs_xml = """<qgis version="3.38.0">
  <title>可携带QGIS完整包</title>
  <projectCrs><spatialrefsys><authid>EPSG:3857</authid></spatialrefsys></projectCrs>
  <layer-tree-group checked="Qt::Checked">
    <layer-tree-layer id="l_gpkg" name="站点GPKG" checked="Qt::Checked"/>
    <layer-tree-layer id="l_shp" name="道路SHP" checked="Qt::Checked"/>
    <layer-tree-layer id="l_gdb" name="宗地FGDB" checked="Qt::Checked"/>
    <layer-tree-layer id="l_tif" name="多波段栅格" checked="Qt::Checked"/>
    <layer-tree-layer id="l_miss" name="外部未打包图层" checked="Qt::Checked"/>
  </layer-tree-group>
  <projectlayers>
    <maplayer type="vector">
      <id>l_gpkg</id><layername>站点GPKG</layername><provider>ogr</provider>
      <datasource>./data/vector.gpkg|layername=sites</datasource>
      <renderer-v2 type="graduatedSymbol" attr="val">
        <ranges><range lower="0" upper="15" symbol="0"/><range lower="15" upper="30" symbol="1"/></ranges>
      </renderer-v2>
    </maplayer>
    <maplayer type="vector">
      <id>l_shp</id><layername>道路SHP</layername><provider>ogr</provider>
      <datasource>data/roads.shp</datasource>
      <renderer-v2 type="graduatedSymbol" attr="label">
        <ranges><range lower="0" upper="1" symbol="0"/><range lower="1" upper="2" symbol="1"/></ranges>
      </renderer-v2>
    </maplayer>
    <maplayer type="vector">
      <id>l_gdb</id><layername>宗地FGDB</layername><provider>ogr</provider>
      <datasource>./data/parcels.gdb|layername=blocks</datasource>
    </maplayer>
    <maplayer type="raster">
      <id>l_tif</id><layername>多波段栅格</layername><provider>gdal</provider>
      <datasource>./raster/scene.tif</datasource>
      <pipe><rasterrenderer type="multibandcolor" redBand="1" greenBand="2" blueBand="3"/></pipe>
    </maplayer>
    <maplayer type="vector">
      <id>l_miss</id><layername>外部未打包图层</layername><provider>ogr</provider>
      <datasource>../outside_project.geojson</datasource>
    </maplayer>
  </projectlayers>
</qgis>""".encode("utf-8")

    bundle = BytesIO()
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as arc:
        if wrap_in_qgz:
            inner = BytesIO()
            with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as qgz_zip:
                qgz_zip.writestr("project.qgs", qgs_xml)
            arc.writestr("bundle/main.qgz", inner.getvalue())
            prefix = "bundle/"
        else:
            arc.writestr("bundle/main.qgs", qgs_xml)
            prefix = "bundle/"
        arc.write(gpkg_path, prefix + "data/vector.gpkg")
        for part in sorted(tmp_path.glob("roads.*")):
            arc.write(part, prefix + "data/" + part.name)
        for item in sorted(gdb_dir.iterdir()):
            arc.write(item, prefix + "data/parcels.gdb/" + item.name)
        arc.writestr(prefix + "raster/scene.tif", tif_bytes)
    return bundle.getvalue()


@pytest.mark.parametrize("wrap_in_qgz", [False, True])
def test_portable_qgis_bundle_auto_imports_gpkg_shp_gdb_tif_and_degrades_missing(api, tmp_path, wrap_in_qgz):
    client, repo = api
    blob = _build_portable_qgis_bundle(tmp_path, wrap_in_qgz=wrap_in_qgz)
    response = _import_zip(client, blob, key=f"bundle-{wrap_in_qgz}")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["format"] == "qgis-bundle"
    assert body["summary"] == {"layers": 5, "resources": 4, "missing_resources": 1}

    project = repo.get_project(body["project"]["id"])
    statuses = project_availability(repo, project.id)["layers"]
    assert [s["status"] for s in statuses] == ["ready", "ready", "ready", "ready", "missing"]

    gpkg_lyr, shp_lyr, gdb_lyr, tif_lyr, miss_lyr = project.layers
    # GPKG valid graduated classification preserved
    assert gpkg_lyr.style.classification is not None and gpkg_lyr.style.classification.field == "val"
    # SHP had text-only 'label' field -> gracefully cleared classification with warning
    assert shp_lyr.style.classification is None
    assert any("道路SHP" in w for w in body["warnings"])
    # GDB layer imported
    assert repo.store.get_dataset(gdb_lyr.resource.id)[0].provenance["layer"] == "blocks"
    # 2-band TIFF had redBand=1, greenBand=2, blueBand=3 -> gracefully reset to singleband with warning
    assert tif_lyr.style.raster is not None and tif_lyr.style.raster.mode == "single"
    assert any("多波段栅格" in w for w in body["warnings"])
    # Traversal outside bundle never reads host path -> missing placeholder
    assert miss_lyr.legacy_source is not None and miss_lyr.legacy_source.origin == "qgis"


def test_qgis_archive_security_and_non_qgis_zip_unaffected(api):
    client, repo = api
    # Non-QGIS ZIP without manifest.json keeps existing error wording
    plain = BytesIO()
    with zipfile.ZipFile(plain, "w") as arc:
        arc.writestr("readme.txt", b"hello")
    res_plain = _import_zip(client, plain.getvalue(), key="plain-1")
    assert res_plain.status_code == 422
    assert "工程包清单缺失或包含重复成员" in res_plain.json()["detail"]

    # Path traversal inside QGIS ZIP rejected atomically
    evil = BytesIO()
    with zipfile.ZipFile(evil, "w") as arc:
        arc.writestr("main.qgs", _sample_qgs_xml().encode("utf-8"))
        arc.writestr("../escape.txt", b"bad")
    res_evil = _import_zip(client, evil.getvalue(), key="evil-1")
    assert res_evil.status_code == 422
    assert repo.list_projects() == []

    # Symlink inside QGIS ZIP rejected atomically
    sym = BytesIO()
    with zipfile.ZipFile(sym, "w") as arc:
        arc.writestr("main.qgs", _sample_qgs_xml().encode("utf-8"))
        info = zipfile.ZipInfo("link.gpkg")
        info.external_attr = 0o120777 << 16
        arc.writestr(info, b"/etc/passwd")
    res_sym = _import_zip(client, sym.getvalue(), key="sym-1")
    assert res_sym.status_code == 422
    assert repo.list_projects() == []


def test_geospace_to_qgis_portable_zip_export_and_roundtrip_import(api):
    client, repo = api
    from app.wms import WmsConnection, WmsLayer, WmsResource
    from app.workspace_models import LayerCreate, LayerStyle, MapView, ProjectCreate, ProjectUpdate, RasterDisplay, ResourceRef, VectorClassification, WmsDisplay
    from app.workspace_store import now
    from uuid import uuid4

    proj = repo.create_project(ProjectCreate(name="QGIS双向往返"))
    proj = repo.update_project(proj.id, ProjectUpdate(revision=proj.revision, view=MapView(center=(114.17, 22.32), zoom=11, basemap="satellite", crs="EPSG:3857")))
    geo = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"name": "监测A", "score": 10.0}, "geometry": {"type": "Point", "coordinates": [114.17, 22.32]}},
            {"type": "Feature", "properties": {"name": "监测B", "score": 50.0}, "geometry": {"type": "Point", "coordinates": [114.18, 22.33]}},
        ],
    }
    ds = client.post("/v1/datasets", json={"name": "监测点", "geojson": geo}).json()
    repo.add_layer(
        proj.id,
        LayerCreate(
            name="站点分类",
            resource=ResourceRef(kind="dataset", id=ds["id"], version=ds["version"]),
            style=LayerStyle(
                color="#2563eb",
                point_color="#2563eb",
                outline="#ffffff",
                point_radius=6,
                opacity=0.8,
                classification=VectorClassification(field="score", method="quantile", classes=4, palette="warm"),
            ),
        ),
    )

    values = np.arange(9, dtype="float32").reshape(1, 3, 3)
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=3, height=3, count=1, dtype="float32", crs="EPSG:3857", transform=from_origin(12700000, 2550000, 100, 100)) as rds:
            rds.write(values)
        tif_bytes = mem.read()
    ras = client.post("/v1/files/import", json={"filename": "dem.tif", "content_base64": base64.b64encode(tif_bytes).decode()}).json()
    repo.add_layer(
        proj.id,
        LayerCreate(
            name="高程坡度",
            visible=False,
            resource=ResourceRef(kind="raster", id=ras["resource"]["id"], version=ras["resource"]["version"]),
            style=LayerStyle(opacity=0.7, raster=RasterDisplay(mode="single", band=1, palette="terrain", stretch="manual", minimum=0.0, maximum=8.0)),
        ),
    )

    # Include a public WMS layer too
    conn = WmsConnection(
        id=str(uuid4()),
        project_id=proj.id,
        name="Terrestris",
        endpoint="https://ows.terrestris.de/osm/service",
        version="1.3.0",
        created_at=now(),
        active=False,
        layers=[WmsLayer(name="OSM-WMS", title="OSM-WMS", crs=["EPSG:3857"], styles=[])],
    )
    wms_res = WmsResource(
        id=str(uuid4()),
        name="OSM-WMS",
        version="sha256:" + "a" * 64,
        created_at=now(),
        connection_id=conn.id,
        endpoint=conn.endpoint,
        wms_version="1.3.0",
        layer_name="OSM-WMS",
        title="OSM-WMS",
        crs=["EPSG:3857"],
        styles=[],
        provenance={},
    )
    with repo.store._connect() as c:
        c.execute("INSERT INTO gis_wms_connections VALUES (?,?,?)", (conn.id, proj.id, conn.model_dump_json()))
        c.execute("INSERT INTO gis_wms_resources VALUES (?,?,?,?)", (wms_res.id, proj.id, conn.id, wms_res.model_dump_json()))
    repo.add_layer(
        proj.id,
        LayerCreate(
            name="公共WMS",
            resource=ResourceRef(kind="wms", id=wms_res.id, version=wms_res.version),
            style=LayerStyle(wms=WmsDisplay()),
        ),
    )

    exported = client.get(f"/v1/projects/{proj.id}/package", params={"format": "qgis"})
    assert exported.status_code == 200, exported.text
    assert ".qgis.zip" in exported.headers["content-disposition"]
    with zipfile.ZipFile(BytesIO(exported.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith(".qgs") for n in names)
        assert "data/r000.gpkg" in names and "data/r001.tif" in names

    # Full roundtrip import back into GeoSpace
    rt = _import_zip(client, exported.content, key="qgis-rt-1", name="QGIS往返新工程")
    assert rt.status_code == 201, rt.text
    body = rt.json()
    assert body["format"] == "qgis-bundle"
    assert body["summary"] == {"layers": 3, "resources": 3, "missing_resources": 0, "external_resources": 1}
    restored = repo.get_project(body["project"]["id"])
    assert restored.view.basemap == "satellite"
    assert [l.name for l in restored.layers] == ["站点分类", "高程坡度", "公共WMS"]
    assert restored.layers[0].style.classification.field == "score"
    assert restored.layers[0].style.classification.palette == "warm"
    assert restored.layers[1].visible is False
    assert restored.layers[1].style.raster.palette == "terrain"
    assert [s["status"] for s in project_availability(repo, restored.id)["layers"]] == ["ready", "ready", "disconnected"]

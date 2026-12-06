"""Tests for external plugin dynamic discovery and zero-core-edit tool registration."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from app import modules

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_PLUGIN_ROOT = REPO_ROOT / 'examples' / 'plugins'


def test_discover_external_modules_and_isolated_registration():
    found = modules.discover_external_modules([SAMPLE_PLUGIN_ROOT], include_entry_points=False)
    assert len(found) == 1
    ext = found[0]
    assert ext.manifest.id == 'lowaltitude.airspace'
    assert ext.manifest.source == 'external'
    assert ext.manifest.tool_ids == ['lowaltitude.airspace_check']

    manager = modules.ModuleManager({}, {})
    manager.register(ext)
    manager.configure()
    assert 'lowaltitude.airspace_check' in manager.catalog
    assert manager.list_modules()[0].source == 'external'
    assert manager.list_modules()[0].enabled is True


def test_malformed_or_missing_external_plugin_directory_fails_atomically(tmp_path):
    missing = tmp_path / 'does_not_exist'
    with pytest.raises(ValueError, match='does not exist'):
        modules.discover_external_modules([missing], include_entry_points=False)

    bad_dir = tmp_path / 'bad_plugin'
    bad_dir.mkdir()
    (bad_dir / 'geospace_plugin.py').write_text('x = 1\n', encoding='utf-8')
    with pytest.raises(ValueError, match='module_definition'):
        modules.discover_external_modules([tmp_path], include_entry_points=False)


def test_external_plugin_subprocess_lifecycle_search_disable_and_task_execution(tmp_path):
    script = '''
import json
from pathlib import Path
from fastapi.testclient import TestClient
from app import main
from app.store import Store, get_store

store = Store(Path(r"{db_path}"))
main.app.dependency_overrides[get_store] = lambda: store
with TestClient(main.app) as client:
    mods = client.get("/v1/modules").json()["modules"]
    ext_mod = next(m for m in mods if m["id"] == "lowaltitude.airspace")
    assert len(mods) == 13
    assert ext_mod["source"] == "external" and ext_mod["enabled"] is True

    search = client.post("/v1/tools/search", json={{"query": "低空 禁飞区", "limit": 5, "include_compact_schema": True}}).json()
    assert any(t["id"] == "lowaltitude.airspace_check" for t in search["tools"])

    sites_fc = {{
        "type": "FeatureCollection",
        "features": [
            {{"type": "Feature", "geometry": {{"type": "Point", "coordinates": [116.00, 29.00]}}, "properties": {{"name": "Takeoff-A"}}}},
            {{"type": "Feature", "geometry": {{"type": "Point", "coordinates": [116.12, 29.12]}}, "properties": {{"name": "Takeoff-B"}}}},
        ],
    }}
    zones_fc = {{
        "type": "FeatureCollection",
        "features": [
            {{"type": "Feature", "geometry": {{"type": "Polygon", "coordinates": [[[115.998, 28.998], [116.002, 28.998], [116.002, 29.002], [115.998, 29.002], [115.998, 28.998]]]}}, "properties": {{"zone": "NFZ-1"}}}},
        ],
    }}
    ds_sites = client.post("/v1/datasets", json={{"name": "Sites", "geojson": sites_fc}}).json()
    ds_zones = client.post("/v1/datasets", json={{"name": "Zones", "geojson": zones_fc}}).json()
    proj = client.post("/v1/projects", json={{"name": "LowAlt Demo"}}).json()
    client.post(f"/v1/projects/{{proj['id']}}/layers", json={{"name": "Sites", "resource": {{"kind": "dataset", "id": ds_sites["id"], "version": ds_sites["version"]}}}})
    client.post(f"/v1/projects/{{proj['id']}}/layers", json={{"name": "Zones", "resource": {{"kind": "dataset", "id": ds_zones["id"], "version": ds_zones["version"]}}}})

    pf = client.post(
        f"/v1/projects/{{proj['id']}}/tasks/preflight",
        json={{"tool_id": "lowaltitude.airspace_check", "input": {{"sites": {{"layer": "Sites"}}, "restricted_zones": {{"layer": "Zones"}}, "core_radius_m": 500, "warning_radius_m": 1500}}}},
    ).json()
    assert pf["valid"] is True

    task = client.post(
        f"/v1/projects/{{proj['id']}}/tasks",
        json={{
            "request_key": "ext-airspace-1",
            "tool_id": "lowaltitude.airspace_check",
            "input": {{"sites": {{"kind": "dataset", "id": ds_sites["id"]}}, "restricted_zones": {{"kind": "dataset", "id": ds_zones["id"]}}, "core_radius_m": 500, "warning_radius_m": 1500}},
        }},
    ).json()
    done = client.get(f"/v1/projects/{{proj['id']}}/tasks/{{task['id']}}/wait?timeout=30").json()
    assert done["status"] == "succeeded", done
    art = client.get(f"/v1/artifacts/{{done['artifact_id']}}").json()
    assert len(art["features"]) == 4
    rows = art["metadata"]["report"]["rows"]
    takeoff_a_core = next(r for r in rows if r["site_name"] == "Takeoff-A" and r["zone_tier"] == "core")
    takeoff_b_core = next(r for r in rows if r["site_name"] == "Takeoff-B" and r["zone_tier"] == "core")
    assert takeoff_a_core["risk_level"] == "restricted" and takeoff_a_core["conflict_area_m2"] > 0
    assert takeoff_b_core["risk_level"] == "clear" and takeoff_b_core["conflict_area_m2"] == 0
print(json.dumps({{"ok": True, "summary": art["metadata"]["report"]["summary"]}}))
'''.format(db_path=str(tmp_path / 'ext.sqlite3'))

    env = {
        **os.environ,
        'PYTHONPATH': str(REPO_ROOT / 'backend'),
        'GEOSPACE_PLUGIN_DIRS': str(SAMPLE_PLUGIN_ROOT),
    }
    res = subprocess.run([sys.executable, '-c', script], env=env, capture_output=True, text=True, timeout=45)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout.strip().splitlines()[-1])['summary']['site_count'] == 2

    # Disabling external plugin via GEOSPACE_DISABLED_MODULES works cleanly
    disable_check = subprocess.run(
        [sys.executable, '-c', "import json; from app.main import modules, tools; print(json.dumps({'mods': len(modules()['modules']), 'ext_enabled': next(m for m in modules()['modules'] if m.id == 'lowaltitude.airspace').enabled, 'has_tool': any(t.id == 'lowaltitude.airspace_check' for t in tools()['tools'])}))"],
        env={**env, 'GEOSPACE_DISABLED_MODULES': 'lowaltitude.airspace'},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert disable_check.returncode == 0, disable_check.stderr
    disabled_info = json.loads(disable_check.stdout.strip())
    assert disabled_info['mods'] == 13
    assert disabled_info['ext_enabled'] is False
    assert disabled_info['has_tool'] is False

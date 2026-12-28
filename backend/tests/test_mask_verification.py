"""Mask agreement uses spatial evidence, independently of file encoding or totals."""
from base64 import b64decode
from io import BytesIO

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.main import app
from app.model_builder.models import ModelGraph, ModelSave, ModelRunCreate
from app.model_builder.store import ModelRepository
from app.model_builder.verification import compare_masks, read_mask
from app.registry import ToolError
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore
from generate_browser_raster_goldens import attach, source_blob


def mask(values, **options):
    return read_mask(source_blob(values, crs=options.pop('crs', 'EPSG:32650'), **options))


def test_same_counts_at_different_positions_and_nodata_do_not_pass():
    a = mask([[1, 0, -9999], [1, 0, 0]])
    b = mask([[0, 1, 0], [1, -9999, 0]])
    r = compare_masks(a, b, include_difference_tiff=True)
    assert r['status'] == 'mask_mismatch' and not r['exact_match']
    assert r['common_valid'] == 4 and r['validity_diff'] == 2
    assert not r['validity_match'] and not r['foreground_match']
    assert r['label_diff_on_common_valid'] == 2 and r['reference_only'] == r['candidate_only'] == 1
    assert r['foreground_intersection'] == 1 and r['foreground_union'] == 3
    assert r['foreground_iou_common_valid'] == pytest.approx(1/3)
    with Image.open(BytesIO(b64decode(r['difference_png']))) as diff:
        np.testing.assert_array_equal(np.asarray(diff), [[3, 4, 5], [2, 5, 1]])
    with MemoryFile(b64decode(r['difference_tiff'])) as mem, mem.open() as ds:
        assert ds.crs.to_epsg() == 32650 and tuple(ds.transform)[:6] == a.signature.transform
        assert ds.nodata == 0 and ds.tags(1)['class_4'] == 'candidate_only'
        assert ds.colormap(1)[4][:3] == (67, 68, 191)
        np.testing.assert_array_equal(ds.read(1), [[3, 4, 5], [2, 5, 1]])
    same = compare_masks(a, mask([[1, 0, 777], [1, 0, 0]], mask=[[1, 1, 0], [1, 1, 1]]))
    assert same['exact_match'] and same['foreground_iou_common_valid'] == 1
    assert same['validity_diff'] == same['label_diff_on_common_valid'] == 0


@pytest.mark.parametrize('other, options, failed', [
    ([[1, 0]], {'transform': from_origin(420030, 2600000, 30, 30)}, 'affine'),
    ([[1, 0]], {'crs': 'EPSG:32649'}, 'crs'),
    ([[1], [0]], {}, 'dimensions'),
])
def test_same_counts_in_wrong_grid_are_never_resampled(other, options, failed):
    r = compare_masks(mask([[1, 0]]), mask(other, **options), include_difference_tiff=True)
    assert r['status'] == 'grid_mismatch' and not r['exact_match']
    assert [k for k, ok in r['grid_checks'].items() if not ok] == [failed]
    assert not {'difference_png', 'foreground_iou_common_valid', 'validity_diff', 'label_diff_on_common_valid'} & r.keys()
    assert 'difference_tiff' not in r


def test_empty_foreground_and_disjoint_validity_never_fabricate_perfect_iou():
    empty = mask([[0, 0]])
    same = compare_masks(empty, empty)
    assert same['exact_match'] and same['foreground_iou_common_valid'] is None
    disjoint = compare_masks(mask([[-9999, 1]]), mask([[1, -9999]]))
    assert disjoint['status'] == 'no_common_valid' and not disjoint['exact_match']
    assert disjoint['common_valid'] == 0 and disjoint['foreground_iou_common_valid'] is None
    nodata = compare_masks(mask([[1, -9999]]), mask([[1, 0]]))
    assert not nodata['exact_match'] and nodata['foreground_match'] and not nodata['validity_match']
    assert nodata['foreground_iou_common_valid'] == 1


@pytest.mark.parametrize('data,options', [
    ([[[1]], [[0]]], {}), ([[2]], {}), ([[-9999]], {}), ([[np.nan]], {}),
    ([[np.inf]], {}), ([[1]], {'scales': (0.5,)}), ([[0]], {'offsets': (1,)}),
])
def test_only_well_defined_binary_masks_are_accepted(data, options):
    with pytest.raises(ToolError):
        mask(data, **options)


def test_verify_only_scoped_completed_run_and_pinned_reference(isolated_store):
    repo = WorkspaceStore(isolated_store)
    models = ModelRepository(repo)
    pid = repo.create_project(ProjectCreate(name='Mask checks')).id
    other = repo.create_project(ProjectCreate(name='Other project')).id
    _, first = attach(repo, pid, source_blob([[1, 0]]))
    _, second = attach(repo, pid, source_blob([[0, 1]]))
    _, outside = attach(repo, other, source_blob([[0, 1]]))
    graph = ModelGraph.model_validate({'name': 'Frozen mask', 'nodes': [
        {'kind': 'input', 'id': 'in', 'layer_id': first['layer_id']},
        {'kind': 'output', 'id': 'out'}], 'edges': [
        {'id': 'wire', 'source': 'in', 'target': 'out', 'target_port': 'source'}]})
    saved = models.save_model(pid, ModelSave(graph=graph))
    run = models.create_run(pid, ModelRunCreate(model_id=saved.id, revision=1, request_key='once'))
    from app.model_builder.models import MaskVerificationRequest
    from app.model_builder.verification import verify_output
    with pytest.raises(ToolError) as pending:
        verify_output(models, pid, run.id, MaskVerificationRequest(node_id='out'))
    assert pending.value.status_code == 409
    path = f'/v1/projects/{pid}/model-runs/{run.id}'
    def request(item):
        return {'node_id': 'out', 'reference_layer_id': item['layer_id'], 'expected_resource': item['resource']}
    with TestClient(app) as client:
        from app.model_builder.runtime import advance_models
        for _ in range(3):
            advance_models(models)
        assert client.get(path).json()['status'] == 'succeeded'
        route = path+'/verify'
        original = client.post(route, json={'node_id': 'out'}).json()
        assert original['status'] == 'no_reference' and original['exact_match'] is None
        assert client.post(route.replace(pid, other), json=request(outside)).status_code == 404
        assert client.post(route, json=request(outside)).status_code == 404
        assert client.post(route, json=request(first)).status_code == 422
        assert client.post(route, json={'node_id': 'out', 'reference_layer_id': second['layer_id']}).status_code == 422
        assert client.post(route, json={'node_id': 'out', 'reference_path': '/tmp/file.tif'}).status_code == 422
        assert client.post(route, json={'node_id': 'out', 'include_difference_tiff': True}).status_code == 422
        assert client.post(route, json=dict(request(second), node_id='absent')).status_code == 422
        stale = dict(request(second), expected_resource=first['resource'])
        assert client.post(route, json=stale).status_code == 409
        r = client.post(route, json=request(second))
        assert r.is_success, r.text
        assert r.json()['label_diff_on_common_valid'] == 2
        assert r.json()['foreground_iou_common_valid'] == 0
        assert not repo.list_tasks(pid) and len(models.list_runs(pid)) == 1

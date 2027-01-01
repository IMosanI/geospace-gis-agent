"""Strict verification of binary raster outputs. Never reproject or resample."""
import base64
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

import numpy as np
from PIL import Image
from pyproj import CRS
from rasterio.errors import RasterioError
from rasterio.io import MemoryFile
from rasterio.transform import Affine

from ..raster_core import opened
from ..registry import ToolError, resolve_raster
from ..resource_models import RasterRef
from ..workspace_store import version
from .models import MaskSignature, ResearchReference


def definition_digest(graph, resolved, versions):
    """Ignore presentation changes. Include topology, parameters and the actual local inputs."""
    nodes = [n.model_dump(mode='json', exclude={'position', 'label', 'collapsed'}) for n in graph.nodes]
    edges = sorted((e.source, e.target, e.target_port) for e in graph.edges)
    refs = {n.id: resolved[n.id] for n in graph.nodes if n.kind == 'input'}
    return version({'nodes': sorted(nodes, key=lambda n: n['id']), 'edges': edges, 'inputs': refs, 'tools': versions})


def package_reference(graph, compiled, outputs):
    if not outputs:
        return None
    return ResearchReference(outputs=outputs, definition_digest=definition_digest(
        graph, compiled['resolved_inputs'], compiled['tool_versions']))


@dataclass
class BinaryMask:
    signature: MaskSignature
    valid: np.ndarray
    foreground: np.ndarray
    crs: CRS


def _bits_digest(values):
    packed = np.packbits(values, axis=None, bitorder='big')
    return sha256(packed.tobytes()).hexdigest()


def _crs_label(parsed):
    # Authority codes are used only for exact matches. Do not put free-form
    # dataset or user-supplied WKT text in a research package.
    epsg = parsed.to_epsg(min_confidence=100)
    if epsg:
        return f'EPSG:{epsg}'
    return 'WKT-SHA256:' + sha256(parsed.to_wkt().encode('utf-8')).hexdigest()


def read_mask(blob):
    """Read unscaled binary categories under the same resource budget as analysis."""
    from .. import windowed_rasters as tiled
    from ..large_rasters import ManagedRasterFile
    from types import SimpleNamespace
    with opened(blob,allow_large=True) as ds:
        if ds.count != 1:
            raise ToolError('核验需要单波段二值掩膜，请先选取或生成 0/1 掩膜。')
        if ds.scales[0] != 1 or ds.offsets[0] != 0:
            raise ToolError('掩膜有缩放或偏移，请提供未缩放的 0/1 分类结果。')
        if isinstance(blob, ManagedRasterFile):
            local=SimpleNamespace(path=blob.path)
            valid=tiled.scratch(local,ds.shape,bool)
            foreground=tiled.scratch(local,ds.shape,bool)
        else:
            valid,foreground=np.empty(ds.shape,bool),np.empty(ds.shape,bool)
        for win in tiled.windows(ds.width,ds.height):
            data=ds.read(1,masked=True,window=win)
            v=~np.ma.getmaskarray(data)
            if np.any(v & (data.data != 0) & (data.data != 1)):
                raise ToolError('有效像元中含有 0、1 以外的值，请检查二值分类和 NoData 设置。')
            valid[win.toslices()]=v
            foreground[win.toslices()]=v & (data.data==1)
        if not valid.any():
            raise ToolError('掩膜没有有效像元，无法核验。')
        crs = CRS.from_user_input(ds.crs)
        signature = MaskSignature(
            method='binary-mask-v1', crs=_crs_label(crs), width=ds.width, height=ds.height,
            transform=tuple(ds.transform)[:6], pixel_interpretation=ds.tags().get('AREA_OR_POINT', 'Area'),
            valid_count=int(valid.sum()), selected_count=int(foreground.sum()),
            validity_sha256=_bits_digest(valid), foreground_sha256=_bits_digest(foreground))
    return BinaryMask(signature, valid, foreground, crs)


def output_signature(store, raster):
    saved = store.get_raster(raster['id'])
    if not saved or saved[0].version != raster['version']:
        raise ToolError('原始二值掩膜已失效，无法生成空间核验信息。', 409)
    return read_mask(saved[1]).signature


def compare_signatures(reference, candidate):
    checks = {
        'crs': reference.crs == candidate.crs,
        'dimensions': (reference.width, reference.height) == (candidate.width, candidate.height),
        'affine': reference.transform == candidate.transform,
        'pixel_interpretation': reference.pixel_interpretation == candidate.pixel_interpretation,
    }
    info = dict(reference=reference.model_dump(mode='json'), candidate=candidate.model_dump(mode='json'),
                grid_checks=checks)
    if not all(checks.values()):
        return dict(**info, status='grid_mismatch', exact_match=False)
    validity = (reference.validity_sha256 == candidate.validity_sha256
                and reference.valid_count == candidate.valid_count)
    foreground = (reference.foreground_sha256 == candidate.foreground_sha256
                  and reference.selected_count == candidate.selected_count)
    equal = validity and foreground
    return dict(**info, status='equal' if equal else 'mask_mismatch', exact_match=equal,
                validity_match=validity, foreground_match=foreground)


CLASSES = ('both_invalid', 'common_background', 'common_foreground',
           'reference_only', 'candidate_only', 'validity_diff')
PALETTE = [(0, 0, 0), (231, 236, 240), (25, 110, 136),
           (199, 80, 29), (67, 68, 191), (242, 189, 46)]


def _difference_codes(common, both, removed, added, changed_validity):
    ids = np.zeros(common.shape, dtype=np.uint8)
    ids[common] = 1
    ids[both] = 2
    ids[removed] = 3
    ids[added] = 4
    ids[changed_validity] = 5
    return ids


def _difference_preview(ids):
    image = Image.fromarray(ids)
    image.putpalette([c for color in PALETTE for c in color])
    output = BytesIO()
    image.save(output, format='PNG', transparency=0)
    return base64.b64encode(output.getvalue()).decode('ascii')


def _difference_tiff(ids, candidate):
    sig = candidate.signature
    with MemoryFile() as mem:
        with mem.open(driver='GTiff', dtype='uint8', count=1, width=sig.width, height=sig.height,
                      transform=Affine(*sig.transform), crs=candidate.crs.to_wkt(),
                      nodata=0, compress='deflate') as ds:
            ds.write(ids, 1)
            ds.write_colormap(1, dict(enumerate(PALETTE)))
            ds.set_band_description(1, 'Binary mask comparison')
            ds.update_tags(AREA_OR_POINT=sig.pixel_interpretation)
            ds.update_tags(1, **{f'class_{i}': name for i, name in enumerate(CLASSES)})
        return base64.b64encode(mem.read()).decode('ascii')


def compare_masks(reference, candidate, *, include_difference_tiff=False):
    result = compare_signatures(reference.signature, candidate.signature)
    if result['status'] == 'grid_mismatch':
        return result
    common = reference.valid & candidate.valid
    changed = reference.valid ^ candidate.valid
    left, right = reference.foreground, candidate.foreground
    both = common & left & right
    removed, added = common & left & ~right, common & right & ~left
    intersection, loss, gain = int(both.sum()), int(removed.sum()), int(added.sum())
    union = intersection + loss + gain
    if not common.any():
        result['status'] = 'no_common_valid'
    codes = _difference_codes(common, both, removed, added, changed)
    result.update(
        common_valid=int(common.sum()), validity_diff=int(changed.sum()),
        reference_only=loss, candidate_only=gain, label_diff_on_common_valid=loss+gain,
        foreground_intersection=intersection, foreground_union=union,
        foreground_iou_common_valid=intersection/union if union else None,
        difference_classes={str(i): name for i, name in enumerate(CLASSES)},
        difference_png=_difference_preview(codes))
    if include_difference_tiff:
        result['difference_tiff'] = _difference_tiff(codes, candidate)
    return result


def _run_raster(repo, run, output):
    """Resolve the run's actual publication, independent of later layer rebinds."""
    if output.get('task_id'):
        task = repo.get_task(run.project_id, output['task_id'])
        if (task.status != 'succeeded' or task.model_run_id != run.id
                or not task.artifact_id or task.artifact_id != output.get('artifact_id')):
            raise ToolError('找不到本次运行对应的栅格成果。', 409)
        ref = RasterRef(kind='artifact', id=task.artifact_id)
    else:
        # An output node can be wired straight to a project input.
        source = next((e.source for e in run.graph.edges if e.target == output['node_id']), None)
        ref = run.resolved_inputs.get(source)
        if not ref or repo.resource_info(ref, metadata_only=True)['kind'] != 'raster':
            raise ToolError('找不到本次运行使用的输入栅格。', 409)
    return resolve_raster(repo.store, ref)


def verify_output(models, project_id, run_id, request):
    repo = models.repo
    run = models.get_run(project_id, run_id)
    if run.status != 'succeeded':
        raise ToolError('只能核验已成功完成的模型运行。', 409)
    output = next((o for o in run.outputs if o['node_id'] == request.node_id), None)
    if not output or output.get('kind') != 'raster':
        raise ToolError('请选择本次运行中的栅格输出节点。')
    try:
        descriptor, blob, _ = _run_raster(repo, run, output)
        candidate = read_mask(blob)
        info = {'run_id': run.id, 'node_id': request.node_id, 'candidate_version': descriptor.version}
        if request.reference_layer_id is not None:
            layer = next((l for l in repo.get_project(project_id).layers if l.id == request.reference_layer_id), None)
            if not layer:
                raise ToolError('参考图层不属于本工程或已删除。', 404)
            if layer.resource != request.expected_resource:
                raise ToolError('参考图层已变化，请重新选择参考版本。', 409)
            if repo.resource_info(layer.resource, metadata_only=True)['kind'] != 'raster':
                raise ToolError('请选择单波段参考栅格。')
            ref, data, _ = resolve_raster(repo.store, layer.resource)
            if ref.id == descriptor.id:
                raise ToolError('参考与待核验成果指向同一栅格，请选择另一份数据。')
            return {**info, 'source': 'layer', 'reference_layer_id': layer.id,
                    'reference_resource': layer.resource.model_dump(mode='json'),
                    **compare_masks(read_mask(data), candidate, include_difference_tiff=request.include_difference_tiff)}
        archived = run.research_reference
        expected = next((o for o in archived.outputs if o.node_id == request.node_id), None) if archived else None
        info.update(source='package', candidate=candidate.signature.model_dump(mode='json'), exact_match=None)
        if not expected:
            return {**info, 'status': 'no_reference'}
        refs = {k: v.model_dump(mode='json') for k, v in run.resolved_inputs.items()}
        info['definition_matches'] = archived.definition_digest == definition_digest(run.graph, refs, run.tool_versions)
        info['summary'] = expected.model_dump(mode='json', exclude_none=True, exclude={'mask_signature'})
        if expected.mask_signature is None:
            return {**info, 'status': 'summary_only'}
        return {**info, **compare_signatures(expected.mask_signature, candidate.signature)}
    except ToolError:
        raise
    except (OSError, ValueError, RasterioError):
        raise ToolError('无法读取栅格，请确认数据完整、坐标系有效，且未超出分析上限。', 422) from None

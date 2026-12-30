import test from 'node:test';
import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createGeospaceConnection } from '../src/runtime.mjs';
import { createToolset } from '../src/tools.mjs';

const execFileAsync = promisify(execFile);

// Exercise the distributed clients over real process boundaries against the same
// test-only service. A --wait 0 submission must outlive the submitting process.
async function verifyCliAndStdio(connection, workDir, pid, steps) {
  const args = ['--backend-url', connection.origin, '--workspace', workDir];
  const cliBin = fileURLToPath(new URL('../bin/geospace.mjs', import.meta.url));
  const cli = (...command) => execFileAsync(process.execPath, [cliBin, ...args, ...command], { timeout: 65_000 });
  const output = join(workDir, 'reprojected.tif');
  const exportArgs = ['export', pid, 'raster', 'MNDWI_Grid', '--out', output];
  await assert.rejects(cli(...exportArgs, '--target-crss', 'EPSG:3857'), { code: 2 });
  await assert.rejects(readFile(output), { code: 'ENOENT' });
  await cli(...exportArgs, '--target-crs', 'EPSG:3857');
  const crs = await execFileAsync(connection.info().python, [
    '-c', 'import rasterio,sys; print(rasterio.open(sys.argv[1]).crs)', output,
  ]);
  assert.equal(crs.stdout.trim(), 'EPSG:3857');

  const bad = { ...steps[0], input: { ...steps[0].input, band: 9 } };
  const noSamples = { id: 'empty', tool_id: 'raster.otsu', input: { source: { layer: 'MNDWI_Grid' }, value_min: 2 } };
  await assert.rejects(cli('run', pid, bad.tool_id, '--input', JSON.stringify(bad.input), '--dry-run'),
    err => err.code === 2 && JSON.parse(err.stdout).valid === false);
  await assert.rejects(cli('pipeline', pid, '--steps', JSON.stringify([noSamples]), '--no-cache'),
    err => err.code === 1 && JSON.parse(err.stdout).status === 'failed');

  const submit = ['pipeline', pid, '--steps', JSON.stringify(steps), '--wait', '0', '--no-cache', '--request-key', 'live-async'];
  const submitted = JSON.parse((await cli(...submit)).stdout);
  assert.ok(submitted.pipeline_id);
  assert.ok(['running', 'succeeded'].includes(submitted.status));
  assert.equal(JSON.parse((await cli(...submit)).stdout).pipeline_id, submitted.pipeline_id);
  await assert.rejects(cli(...submit, '--name', 'different'), err => JSON.parse(err.stderr).status === 409);

  const mcpBin = fileURLToPath(new URL('../bin/geospace-mcp.mjs', import.meta.url));
  const child = spawn(process.execPath, [mcpBin, ...args], { stdio: ['pipe', 'pipe', 'inherit'] });
  const closed = once(child, 'close');
  const lines = createInterface({ input: child.stdout });
  let id = 0;
  const send = payload => child.stdin.write(JSON.stringify({ jsonrpc: '2.0', ...payload }) + '\n');
  const rpc = async (method, params) => {
    const response = once(lines, 'line', { signal: AbortSignal.timeout(65_000) });
    send({ method, params, id: ++id });
    const msg = JSON.parse((await response)[0]);
    assert.equal(msg.id, id);
    assert.equal(msg.error, undefined);
    return msg.result;
  };
  const call = (name, params) => rpc('tools/call', { name, arguments: { project_id: pid, ...params } });
  try {
    await rpc('initialize', { protocolVersion: '2025-06-18' });
    send({ method: 'notifications/initialized' });
    const result = await call('gis_pipeline', { action: 'status', pipeline_id: submitted.pipeline_id, wait_seconds: 30 });
    assert.equal(result.isError, undefined);
    const receipt = JSON.parse(result.content[0].text);
    assert.equal(receipt.status, 'succeeded');
    assert.deepEqual(receipt.steps.map(s => s.status), ['succeeded', 'succeeded']);
    assert.ok(receipt.steps.every(s => s.task_id && !s.cache_hit));
    const listed = await call('gis_pipeline', { action: 'list' });
    const runs = JSON.parse(listed.content[0].text).pipelines;
    assert.equal(runs.filter(p => p.pipeline_id === submitted.pipeline_id).length, 1);
    for (const [name, params] of [
      ['gis_run', { tool_id: bad.tool_id, input: bad.input, dry_run: true }],
      ['gis_pipeline', { steps: [bad], dry_run: true }],
    ]) {
      const invalid = await call(name, params);
      assert.equal(invalid.isError, true);
      assert.equal(invalid.structuredContent.valid, false);
      assert.ok(invalid.structuredContent.issues.length);
      assert.deepEqual(JSON.parse(invalid.content[0].text), invalid.structuredContent);
    }
    const failed = await call('gis_pipeline', { steps: [noSamples], use_cache: false });
    assert.equal(failed.isError, true);
    assert.equal(failed.structuredContent.status, 'failed');
    assert.equal(failed.structuredContent.failed_step, noSamples.id);
  } finally {
    lines.close();
    child.stdin.end();
    await closed;
  }
}

async function createSyntheticGeoTiff(pythonPath, outPath) {
  const script = `
import numpy as np
import rasterio
from rasterio.transform import from_origin

arr = np.linspace(-0.4, 0.7, 32 * 32, dtype=np.float32).reshape(1, 32, 32)
transform = from_origin(380000.0, 3200320.0, 10.0, 10.0)
with rasterio.open(
    r"${outPath}",
    "w",
    driver="GTiff",
    height=32,
    width=32,
    count=1,
    dtype="float32",
    crs="EPSG:32650",
    transform=transform,
    nodata=-9999.0,
) as dst:
    dst.write(arr)
    dst.set_band_description(1, "MNDWI")
`;
  await execFileAsync(pythonPath, ['-c', script]);
}

test('End-to-end live Python backend workflow: auto-start, import, {layer} shorthand, publish_layer=false, preview PNG, cartography, Model Builder DAG run, and multi-format export/re-import', async () => {
  const workDir = await mkdtemp(join(tmpdir(), 'geospace-live-mcp-'));
  const stateDir = join(workDir, 'state');
  const exportDir = join(workDir, 'exports');

  const connection = await createGeospaceConnection({ stateDir });
  assert.equal(connection.mode, 'source-venv');
  const { byName } = createToolset(connection, { allowedRoots: [workDir] });
  const call = (name, args) => byName.get(name).execute(args, { signal: undefined });

  try {
    // 1. Live readiness check
    const status = (await call('gis_status', {})).data;
    assert.equal(status.state, 'ready');
    assert.equal(status.service.ready, true);

    // 2. Create project + import real GeoJSON + synthetic GeoTIFF
    const project = (await call('gis_projects', { action: 'create', name: 'Live Poyang E2E' })).data;
    const pid = project.id;

    const roi = (
      await call('gis_import', {
        action: 'geojson',
        project_id: pid,
        name: 'SamplePoint',
        geojson: {
          type: 'FeatureCollection',
          features: [
            { type: 'Feature', properties: { name: 'Station A' }, geometry: { type: 'Point', coordinates: [115.77, 28.92] } },
          ],
        },
      })
    ).data;
    assert.equal(roi.layer.name, 'SamplePoint');

    const tifPath = join(workDir, 'mndwi_sample.tif');
    await createSyntheticGeoTiff(connection.info().python, tifPath);
    const rasImport = (
      await call('gis_import', {
        action: 'file',
        project_id: pid,
        file_path: tifPath,
        name: 'MNDWI_Grid',
      })
    ).data;
    assert.equal(rasImport.layer.name, 'MNDWI_Grid');

    // 3. Tool execution using { layer } shorthand + publish_layer=false + downstream chaining
    const ctxBefore = (await call('gis_context', { project_id: pid })).data;
    assert.equal(ctxBefore.layers.length, 2);
    assert.ok(ctxBefore.layers[0].summary);

    // Search with compact_schema + project_fit + minimal example in one call
    const searched = (await call('gis_tools', { action: 'search', query: 'raster.calculator', project_id: pid })).data;
    const calcHit = searched.tools.find(t => t.id === 'raster.calculator');
    assert.ok(calcHit.compact_schema);
    assert.ok(calcHit.compact_schema.example);
    assert.equal(calcHit.project_fit.compatible, true);

    const zhJoin = (await call('gis_tools', { action: 'search', query: '空间连接', project_id: pid })).data;
    assert.equal(zhJoin.tools[0].id, 'vector.spatial_join');

    // Synchronous preflight via dry_run=true catches bad inputs without creating tasks
    const badPreflight = (
      await call('gis_run', {
        project_id: pid,
        tool_id: 'raster.threshold',
        dry_run: true,
        input: { source: { layer: 'MNDWI_Grid' }, band: 9, minimum: 0.0, maximum: 1.0 },
      })
    ).data;
    assert.equal(badPreflight.valid, false);
    assert.equal(badPreflight.issues[0].code, 'band_out_of_range');

    // Automatic 422 preflight enrichment returns did_you_mean cleanly
    await assert.rejects(
      () =>
        call('gis_run', {
          project_id: pid,
          tool_id: 'raster.threshold',
          input: { source: { layer: 'MNDWI_Grid' }, min_value: 0.0, maximum: 1.0 },
        }),
      err => {
        assert.equal(err.preflight?.issues?.some(i => i.did_you_mean === 'minimum'), true);
        return true;
      }
    );

    const bufTask = (
      await call('gis_run', {
        project_id: pid,
        tool_id: 'vector.buffer',
        publish_layer: false,
        output_name: 'Temp_Buffer',
        input: { source: { layer: 'SamplePoint' }, distance: 100, unit: 'm' },
      })
    ).data;
    assert.equal(bufTask.status, 'succeeded');
    assert.equal(bufTask.output_layer_id, null);
    assert.equal(bufTask.output_resource.kind, 'artifact');

    const ctxAfterHidden = (await call('gis_context', { project_id: pid })).data;
    assert.equal(ctxAfterHidden.layers.length, 2); // publish_layer=false suppressed clutter!

    const threshTask = (
      await call('gis_run', {
        project_id: pid,
        tool_id: 'raster.threshold',
        output_name: 'Water_Mask',
        input: { source: { layer: 'MNDWI_Grid' }, minimum: 0.0, maximum: 1.0 },
      })
    ).data;
    assert.equal(threshTask.status, 'succeeded');
    assert.ok(threshTask.output_layer_id);

    const statsTask = (
      await call('gis_run', {
        project_id: pid,
        tool_id: 'raster.stats',
        publish_layer: false,
        output_name: 'Water_Stats',
        input: { source: threshTask.output_resource, band: 1 },
      })
    ).data;
    assert.equal(statsTask.status, 'succeeded');
    assert.ok(statsTask.artifact_summary.metadata.report.rows.length === 2);

    // 4. Preview raster (default unstyled AND after restyling via gis_layer)
    const previewDefault = await call('gis_preview', {
      project_id: pid,
      layer: 'MNDWI_Grid',
      save_path: join(exportDir, 'preview_default.png'),
    });
    assert.equal(previewDefault.images[0].mimeType, 'image/png');
    const pngSig = Buffer.from(previewDefault.images[0].data, 'base64').subarray(0, 4);
    assert.deepEqual([...pngSig], [0x89, 0x50, 0x4e, 0x47]);

    await call('gis_layer', {
      project_id: pid,
      action: 'update',
      layer: 'MNDWI_Grid',
      style: { raster: { palette: 'viridis', stretch: 'percentile' } },
    });
    const previewStyled = await call('gis_preview', { project_id: pid, layer: 'MNDWI_Grid' });
    assert.ok(previewStyled.data.legend);

    // 5. Thematic raster cartography & native MCP image block inspection
    let mapTask = (
      await call('gis_run', {
        project_id: pid,
        tool_id: 'map.raster',
        publish_layer: false,
        output_name: 'Water_Map',
        input: {
          source: { layer: 'Water_Mask' },
          categorical: true,
          category_labels: { '0': 'Non-Water', '1': 'Water' },
          title: 'Water Mask',
          preset: 'thumbnail',
          fmt: 'png',
        },
      })
    ).data;
    // The first render may be building a font cache in the isolated state directory.
    if (['queued', 'running'].includes(mapTask.status)) {
      mapTask = (await call('gis_task', {project_id:pid, action:'wait', task_id:mapTask.id, wait_seconds:90})).data;
    }
    assert.equal(mapTask.status, 'succeeded');

    const mapResult = await call('gis_result', {
      project_id: pid,
      task_id: mapTask.id,
      save_map_path: join(exportDir, 'map_out.png'),
    });
    assert.equal(mapResult.images.length, 1);
    assert.equal(mapResult.images[0].mimeType, 'image/png');

    const publication = (await call('gis_run', {
      project_id: pid, tool_id: 'map.raster', publish_layer: false,
      input: {source: {layer:'Water_Mask'}, layout_style:'publication', categorical:true,
        category_labels:{'0':'Land','1':'Water'}, legend_loc:'outside bottom',
        preset:'print', figsize:[85/25.4,80/25.4], dpi:150, title:'', fmt:'pdf'},
    })).data;
    assert.equal(publication.status, 'succeeded');
    const sheet = {preset:'six',shared:true,panels:Array.from({length:6},(_,i)=>({
      kind:'map',asset:publication.artifact_id,title:'Test '+(i+1),
    }))};
    assert.equal((await call('gis_figure_preview',sheet)).images[0].mimeType,'image/png');
    assert.equal((await call('gis_figure_check',sheet)).data.layout_ok,true);
    const output_path = join(exportDir,'six.pdf');
    await call('gis_figure_export',{...sheet,output_path});
    assert.equal((await readFile(output_path)).subarray(0,4).toString(),'%PDF');
    await assert.rejects(call('gis_figure_export',{...sheet,output_path}),{code:'EEXIST'});
    await assert.rejects(call('gis_figure_export',{...sheet,output_path:join(workDir,'..','outside.pdf')}),/outside allowed/);

    // 6. Build, save, and execute a 3-node Model Builder DAG headlessly
    const savedModel = (
      await call('gis_model', {
        project_id: pid,
        action: 'save',
        graph: {
          version: 1,
          name: 'Headless Water Extract',
          nodes: [
            { id: 'in-1', kind: 'input', layer: 'MNDWI_Grid' },
            { id: 'op-1', kind: 'tool', tool_id: 'raster.threshold', parameters: { minimum: 0.1, maximum: 1.0 } },
            { id: 'out-1', kind: 'output', label: 'Model_Water' },
          ],
          edges: [
            { id: 'e-1', source: 'in-1', target: 'op-1', target_port: 'source' },
            { id: 'e-2', source: 'op-1', target: 'out-1', target_port: 'source' },
          ],
        },
      })
    ).data;
    assert.equal(savedModel.saved, true);
    assert.deepEqual(savedModel.validation.input_review.expected_inputs, savedModel.model.saved_inputs);

    const modelRun = (
      await call('gis_model', {
        project_id: pid,
        action: 'run',
        model_id: savedModel.model.id,
        wait_seconds: 60,
      })
    ).data;
    assert.equal(modelRun.status, 'succeeded');
    assert.equal(modelRun.outputs.length, 1);
    const verify = { project_id: pid, action: 'run_verify', run_id: modelRun.id, node_id: 'out-1' };
    const noPackage = (await call('gis_model', verify)).data;
    assert.equal(noPackage.status, 'no_reference');
    assert.equal(noPackage.exact_match, null);
    const comparison = await call('gis_model', { ...verify, reference_layer: 'Water_Mask' });
    assert.equal(comparison.images[0].mimeType, 'image/png');
    assert.ok(comparison.data.common_valid > 0);
    assert.equal(comparison.data.difference_png, undefined);
    const difference = join(workDir, 'review-diff.tif');
    const verifyCli = [fileURLToPath(new URL('../bin/geospace.mjs', import.meta.url)),
      '--backend-url', connection.origin, '--workspace', workDir, 'model', pid, 'run-verify', modelRun.id,
      '--node-id', 'out-1', '--reference-layer', 'Water_Mask', '--out', difference];
    const report = JSON.parse((await execFileAsync(process.execPath, verifyCli)).stdout);
    assert.equal(report.difference_path, difference);
    assert.equal(report.label_diff_on_common_valid, comparison.data.label_diff_on_common_valid);
    assert.ok((await readFile(difference)).length > 100);
    await assert.rejects(execFileAsync(process.execPath, verifyCli), /EEXIST/);

    // 7. Export all 5 formats + re-import project package
    const exRas = (await call('gis_export', { kind: 'raster', project_id: pid, layer: 'Water_Mask', output_path: join(exportDir, 'mask.tif') })).data;
    assert.ok(exRas.bytes > 100);

    const exVec = (await call('gis_export', { kind: 'vector', project_id: pid, layer: 'SamplePoint', output_path: join(exportDir, 'sample.geojson') })).data;
    assert.equal(exVec.feature_count, 1);

    const exCsv = (await call('gis_export', { kind: 'report_csv', project_id: pid, task_id: statsTask.id, output_path: join(exportDir, 'stats.csv') })).data;
    const csvText = await readFile(exCsv.output_path, 'utf8');
    assert.equal(csvText.startsWith('\uFEFF'), true);

    const pkgPath = join(exportDir, 'project.geospace.zip');
    const exPkg = (await call('gis_export', { kind: 'project_package', project_id: pid, output_path: pkgPath })).data;
    assert.ok(exPkg.bytes > 100);

    const reimported = (await call('gis_import', { action: 'package', file_path: pkgPath, name: 'Restored Lake' })).data;
    assert.equal(reimported.project.name, 'Restored Lake');
    assert.ok(reimported.project.layers.length >= 3);

    // 8. Single-call declarative gis_pipeline (dry_run + real execution + deterministic cache reuse)
    const pipeSteps = [
      { id: 'mask', tool_id: 'raster.threshold', input: { source: { layer: 'MNDWI_Grid' }, minimum: 0.0, maximum: 1.0 }, output_name: 'PipeMask' },
      { id: 'stat', tool_id: 'raster.stats', input: { source: { step: 'mask' }, band: 1 }, output_name: 'PipeStat' },
    ];
    const pipeDry = (await call('gis_pipeline', { project_id: pid, dry_run: true, steps: pipeSteps })).data;
    assert.equal(pipeDry.valid, true);
    const pipeRun = (await call('gis_pipeline', { project_id: pid, name: 'Live Pipe', steps: pipeSteps })).data;
    assert.equal(pipeRun.status, 'succeeded');
    assert.equal(pipeRun.steps[0].cache_hit, true); // MNDWI_Grid threshold (0..1) hits previous task cache!
    assert.equal(pipeRun.steps[1].summary.report.rows.length, 2);
    await verifyCliAndStdio(connection, workDir, pid, pipeSteps);

    // 9. Multi-format conversion (gis_convert + gis_export + vector.rasterize)
    const fmtCatalog = (await call('gis_convert', { action: 'formats' })).data;
    assert.ok(fmtCatalog.export.vector.gpkg && fmtCatalog.export.raster.cog);

    const localGj = join(exportDir, 'local_pt.geojson');
    await writeFile(
      localGj,
      JSON.stringify({
        type: 'FeatureCollection',
        features: [
          { type: 'Feature', geometry: { type: 'Point', coordinates: [115.75, 28.92] }, properties: { site: 'P1', val: 12 } },
        ],
      })
    );
    const localGpkg = join(exportDir, 'local_pt.gpkg');
    const convGpkg = (
      await call('gis_convert', { input_path: localGj, output_path: localGpkg, target_crs: 'EPSG:4547' })
    ).data;
    assert.equal(convGpkg.converted, true);
    assert.ok((await readFile(localGpkg)).subarray(0, 15).toString('ascii') === 'SQLite format 3');

    const localShpZip = join(exportDir, 'local_pt_shp.zip');
    const convShp = (
      await call('gis_convert', {
        input_path: localGj,
        output_path: localShpZip,
        format: 'shapefile',
        target_crs: 'EPSG:32650',
      })
    ).data;
    assert.equal(convShp.converted, true);
    assert.deepEqual([...(await readFile(localShpZip)).subarray(0, 2)], [0x50, 0x4b]); // PK zip signature

    const cogPath = join(exportDir, 'water_cog.tif');
    const expCog = (
      await call('gis_export', {
        kind: 'raster',
        project_id: pid,
        layer: 'Water_Mask',
        output_path: cogPath,
        format: 'cog',
        compress: 'lzw',
      })
    ).data;
    assert.equal(expCog.format, 'cog');
    assert.ok(expCog.bytes > 100);

    const ascPath = join(exportDir, 'water.asc');
    const expAsc = (
      await call('gis_export', {
        kind: 'raster',
        project_id: pid,
        layer: 'Water_Mask',
        output_path: ascPath,
      })
    ).data;
    assert.equal(expAsc.format, 'asc');
    assert.match(await readFile(ascPath, 'utf8'), /^ncols/im);

    const rastTask = (
      await call('gis_run', {
        project_id: pid,
        tool_id: 'vector.rasterize',
        publish_layer: false,
        output_name: 'Points_Rasterized',
        input: {
          source: { layer: 'SamplePoint' },
          reference: { layer: 'Water_Mask' },
          burn_value: 1,
          fill_value: 0,
          all_touched: true,
        },
      })
    ).data;
    assert.equal(rastTask.status, 'succeeded');
    assert.equal(rastTask.artifact_summary.metadata.burned_feature_count, 1);

    // A rebind keeps both the layer ID and the saved model revision. Exercise
    // the real CLI and MCP against this same project, including a stale receipt.
    const path = '/v1/projects/'+pid;
    const projectNow = await connection.api.data({ path });
    const source = projectNow.layers.find(l => l.id === rasImport.layer.id);
    const replacement = projectNow.layers.find(l => l.name === 'Water_Mask');
    const fixedGraph = structuredClone(savedModel.model.graph);
    fixedGraph.nodes = fixedGraph.nodes.filter(n => n.id !== 'in-1');
    fixedGraph.edges = fixedGraph.edges.filter(e => e.source !== 'in-1');
    fixedGraph.nodes.find(n => n.id === 'op-1').parameters.source = source.resource;
    const fixed = (await call('gis_model', { project_id: pid, action: 'save', graph: fixedGraph })).data;
    const fixedArgs = { project_id: pid, model_id: fixed.model.id, action: 'run', wait_seconds: 30 };
    const pending = (await call('gis_model', fixedArgs)).data;
    assert.equal(pending.submitted, false);
    assert.equal(pending.needs_review, true);
    assert.equal(pending.validation.warnings[0].code, 'fixed_resource_input');
    assert.equal(pending.validation.input_review.expected_inputs, undefined);
    assert.equal((await call('gis_model', { ...fixedArgs,
      input_review: pending.validation.input_review })).data.status, 'succeeded');
    const revisionAfterRun = (await connection.api.data({ path })).revision;
    await connection.api.data({ method: 'POST', path: path+'/layers/'+source.id+'/rebind',
      body: { revision: revisionAfterRun, expected_resource: source.resource, resource: replacement.resource } });
    const args = { project_id: pid, model_id: savedModel.model.id, action: 'run', wait_seconds: 0 };
    const held = (await call('gis_model', args)).data;
    assert.equal(held.needs_review, true);
    assert.equal(held.submitted, false);
    assert.equal(held.changed_inputs[0].node_id, 'in-1');
    await assert.rejects(call('gis_model', { ...args, input_review: savedModel.validation.input_review }), /409/);
    const refreshed = (await call('gis_model', { ...args, action: 'validate' })).data;
    assert.deepEqual(refreshed.input_review, held.validation.input_review);
    const receiptPath = join(workDir, 'review.json');
    await writeFile(receiptPath, JSON.stringify(refreshed));
    const cli = fileURLToPath(new URL('../bin/geospace.mjs', import.meta.url));
    const cmd = [cli, '--backend-url', connection.origin, 'model', pid, 'run', args.model_id, '--wait', '30'];
    await assert.rejects(execFileAsync(process.execPath, cmd), err => err.code === 2 && JSON.parse(err.stdout).needs_review);
    const approved = JSON.parse((await execFileAsync(process.execPath, [...cmd, '--input-review', '@'+receiptPath,
      '--request-key', 'reviewed-model'])).stdout);
    assert.equal(approved.status, 'succeeded');
    assert.deepEqual(approved.resolved_inputs['in-1'], replacement.resource);
    const retried = await call('gis_model', { ...args, input_review: refreshed.input_review, request_key: 'reviewed-model' });
    assert.equal(retried.data.id, approved.id);
  } finally {
    await connection.close();
    await rm(workDir, { recursive: true, force: true });
  }
});

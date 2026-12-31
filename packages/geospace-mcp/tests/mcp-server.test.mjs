import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { spawn } from 'node:child_process';
import { PassThrough } from 'node:stream';
import { mkdtemp, rm, writeFile, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createGeospaceConnection } from '../src/runtime.mjs';
import { createMcpServer } from '../src/mcp-server.mjs';

const TINY_PNG_BASE64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const TINY_TIFF_BYTES = Buffer.from([0x49, 0x49, 0x2a, 0x00, 0x08, 0x00, 0x00, 0x00]);

function createMockBackend() {
  const calls = [];
  let projectRev = 2;
  let layerVisible = true;
  let layerStyle = { color: '#c98a45', opacity: 1, outline: '#e2c8a8', width: 1, point_radius: 5, raster: null };
  let taskPollCount = 0;
  let chunkedUploadCount = 0;

  const projectBase = () => ({
    id: 'proj-1',
    name: 'Mock Lake',
    revision: projectRev,
    view: { center: [116, 29], zoom: 9, basemap: 'osm', crs: 'EPSG:3857', mode: '2d', terrain_source: 'auto', vertical_exaggeration: 3, bearing: 0, pitch: 0 },
    layers: [
      {
        id: 'lyr-ras',
        project_id: 'proj-1',
        name: 'MNDWI',
        visible: layerVisible,
        style: layerStyle,
        resource: { kind: 'raster', id: 'ras-1', version: 'v1' },
      },
      {
        id: 'lyr-vec',
        project_id: 'proj-1',
        name: 'ROI',
        visible: true,
        style: { color: '#ff0000', opacity: 0.5, outline: '#ffffff', width: 1, point_radius: 5 },
        resource: { kind: 'dataset', id: 'ds-1', version: 'v1' },
      },
    ],
  });

  const server = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const rawBody = Buffer.concat(chunks);
    const url = new URL(req.url, 'http://127.0.0.1');
    const jsonBody =
      req.headers['content-type']?.includes('json') && rawBody.length ? JSON.parse(rawBody.toString('utf8')) : null;
    calls.push({ method: req.method, path: url.pathname + url.search, body: jsonBody });

    const json = (status, data) => {
      res.writeHead(status, { 'content-type': 'application/json' });
      res.end(JSON.stringify(data));
    };

    if (url.pathname === '/v1/system/status') {
      return json(200, {
        service: 'geospace-gis',
        service_version: '0.1.0',
        protocol_version: 1,
        ready: true,
        features: ['projects', 'persistent_tasks', 'model_builder', 'tool_search', 'system_status', 'project_sources', 'project_references'],
      });
    }
    if (url.pathname === '/v1/projects' && req.method === 'GET') return json(200, { projects: [projectBase()] });
    if (url.pathname === '/v1/projects/proj-1' && req.method === 'GET') return json(200, projectBase());
    if (url.pathname === '/v1/projects/proj-1' && req.method === 'PATCH') {
      if (jsonBody.revision !== projectRev) return json(409, { detail: 'project changed; reload before editing' });
      projectRev += 1;
      const p = projectBase();
      if (jsonBody.view) p.view = jsonBody.view;
      return json(200, p);
    }
    if (url.pathname === '/v1/projects/proj-1/context') {
      const p = projectBase();
      p.layers[0].descriptor = { id: 'ras-1', name: 'MNDWI', crs: 'EPSG:4326', bounds: [115.8, 28.8, 116.5, 29.4], width: 100, height: 100, count: 1 };
      p.layers[1].descriptor = { id: 'ds-1', name: 'ROI', crs: 'EPSG:4326', bounds: [115.9, 28.9, 116.4, 29.3], feature_count: 1 };
      p.layers[0].availability = 'ready';
      p.layers[0].kind = 'raster';
      p.layers[1].availability = 'ready';
      p.layers[1].kind = 'vector';
      return json(200, p);
    }
    if (url.pathname === '/v1/projects/proj-1/models' && req.method === 'GET') return json(200, { models: [] });
    if (url.pathname === '/v1/projects/proj-1/tasks' && req.method === 'GET') return json(200, { tasks: [] });
    if (url.pathname === '/v1/projects/proj-1/layers/lyr-ras' && req.method === 'PATCH') {
      if (jsonBody.revision !== projectRev) return json(409, { detail: 'project changed; reload before editing' });
      projectRev += 1;
      if (jsonBody.visible !== undefined) layerVisible = jsonBody.visible;
      if (jsonBody.style) layerStyle = jsonBody.style;
      return json(200, projectBase());
    }
    if (url.pathname === '/v1/projects/proj-1/layers/lyr-ras/content') {
      return json(200, {
        kind: 'raster',
        descriptor: { id: 'ras-1', name: 'MNDWI', crs: 'EPSG:4326', width: 100, height: 100, count: 1, role: 'generic' },
        preview_url: layerStyle.raster ? '/v1/projects/proj-1/layers/lyr-ras/preview.png' : '/v1/rasters/ras-1/preview.png',
        bounds: [115.8, 28.8, 116.5, 29.4],
        preview_raster_style: layerStyle.raster,
        preview_style_version: layerStyle.raster ? 'a'.repeat(64) : null,
        download_url: '/v1/rasters/ras-1/download.tif',
      });
    }
    if (url.pathname === '/v1/projects/proj-1/layers/lyr-ras/preview.png' || url.pathname === '/v1/rasters/ras-1/preview.png') {
      res.writeHead(200, {
        'content-type': 'image/png',
        'x-geospace-raster-legend': JSON.stringify({ palette: 'viridis', min: -0.5, max: 0.8 }),
      });
      return res.end(Buffer.from(TINY_PNG_BASE64, 'base64'));
    }
    if (url.pathname === '/v1/projects/proj-1/tasks' && req.method === 'POST') {
      taskPollCount = 0;
      if (jsonBody.tool_id === 'python.run') {
        return json(202, { id: 'task-py', project_id: 'proj-1', status: 'queued', request: jsonBody, publish_layer: true });
      }
      return json(202, { id: 'task-1', project_id: 'proj-1', status: 'running', request: jsonBody, publish_layer: jsonBody.publish_layer });
    }
    if (url.pathname === '/v1/projects/proj-1/tasks/task-1') {
      taskPollCount += 1;
      if (taskPollCount < 2) {
        return json(200, { id: 'task-1', project_id: 'proj-1', status: 'running', request: { tool_id: 'raster.threshold' } });
      }
      return json(200, {
        id: 'task-1',
        project_id: 'proj-1',
        status: 'succeeded',
        artifact_id: 'art-map-1',
        output_layer_id: null,
        publish_layer: false,
        request: { tool_id: 'map.raster' },
      });
    }
    if (url.pathname === '/v1/artifacts/art-map-1') {
      return json(200, {
        type: 'MapLayout',
        title: 'Mock Map',
        format: 'png',
        metadata: { report: { columns: ['class', 'area_km2'], rows: [{ class: 1, area_km2: 42.5 }] } },
      });
    }
    if (url.pathname === '/v1/artifacts/art-map-1/assets/map.png') {
      res.writeHead(200, { 'content-type': 'image/png' });
      return res.end(Buffer.from(TINY_PNG_BASE64, 'base64'));
    }
    if (url.pathname === '/v1/files/import') {
      return json(201, {
        kind: 'dataset',
        descriptor: { id: 'ds-shp', name: jsonBody.name || 'shp', version: 'v1' },
        resource: { kind: 'dataset', id: 'ds-shp', version: 'v1' },
      });
    }
    if (url.pathname === '/v1/files/uploads' && req.method === 'POST') {
      chunkedUploadCount = 0;
      return json(201, { id: '0'.repeat(32), offset: 0, chunk_size: 4, size: jsonBody.size });
    }
    if (url.pathname === `/v1/files/uploads/${'0'.repeat(32)}/chunks`) {
      chunkedUploadCount += 1;
      return json(200, { id: '0'.repeat(32), offset: jsonBody.offset + 4 });
    }
    if (url.pathname === `/v1/files/uploads/${'0'.repeat(32)}/finalize`) {
      return json(201, {
        kind: 'raster',
        descriptor: { id: 'ras-chunked', name: jsonBody.name || 'chunked', version: 'v1' },
        resource: { kind: 'raster', id: 'ras-chunked', version: 'v1' },
        chunks_received: chunkedUploadCount,
      });
    }
    if (url.pathname === '/v1/projects/proj-1/layers' && req.method === 'POST') {
      projectRev += 1;
      const p = projectBase();
      p.layers.push({ id: 'lyr-new', project_id: 'proj-1', name: jsonBody.name, visible: true, resource: jsonBody.resource });
      return json(201, p);
    }
    if (url.pathname === '/v1/formats' && req.method === 'GET') {
      return json(200, {
        import: { vector: ['.geojson', '.gpkg', '.zip'], raster: ['.tif', '.asc'], table: ['.csv'] },
        export: {
          vector: { gpkg: { extension: '.gpkg' }, shapefile: { extension: '.zip' } },
          raster: { gtiff: { extension: '.tif' }, cog: { extension: '.tif' } },
        },
      });
    }
    if (url.pathname === '/v1/files/convert' && req.method === 'POST') {
      res.writeHead(200, { 'content-type': 'application/geopackage+sqlite3', 'x-geospace-export-format': jsonBody.format });
      return res.end(Buffer.from('SQLite format 3\x00mock-gpkg'));
    }
    if (url.pathname === '/v1/projects/proj-1/layers/lyr-vec/export' && req.method === 'POST') {
      res.writeHead(200, { 'content-type': 'application/geopackage+sqlite3', 'x-geospace-export-format': jsonBody.format });
      return res.end(Buffer.from('SQLite format 3\x00layer-gpkg'));
    }
    return json(404, { detail: `Unhandled ${req.method} ${url.pathname}` });
  });

  return new Promise(resolve => {
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      resolve({ server, origin: `http://127.0.0.1:${port}`, calls });
    });
  });
}

function sendNdjson(stream, msg) {
  stream.write(`${JSON.stringify(msg)}\n`);
}

async function readResponses(stream, count) {
  const messages = [];
  let buf = '';
  return new Promise((resolve, reject) => {
    const onData = chunk => {
      buf += chunk.toString('utf8');
      for (;;) {
        const idx = buf.indexOf('\n');
        if (idx === -1) break;
        const line = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 1);
        if (!line) continue;
        messages.push(JSON.parse(line));
        if (messages.length >= count) {
          stream.off('data', onData);
          resolve(messages);
          return;
        }
      }
    };
    stream.on('data', onData);
    stream.once('error', reject);
  });
}

test('MCP server handles initialize, tools/list, resources, prompts, multimodal image blocks, progress, and errors', async () => {
  const mock = await createMockBackend();
  const workDir = await mkdtemp(join(tmpdir(), 'geospace-mcp-test-'));
  const conn = await createGeospaceConnection({ backendUrl: mock.origin });
  const server = createMcpServer(conn, { allowedRoots: [workDir] });
  const input = new PassThrough();
  const output = new PassThrough();
  const handle = server.attach(input, output);

  try {
    // 1. initialize + ping + tools/list
    const p1 = readResponses(output, 3);
    sendNdjson(input, { jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', clientInfo: { name: 'test', version: '1' } } });
    sendNdjson(input, { jsonrpc: '2.0', method: 'notifications/initialized' });
    sendNdjson(input, { jsonrpc: '2.0', id: 2, method: 'ping' });
    sendNdjson(input, { jsonrpc: '2.0', id: 3, method: 'tools/list' });
    const initList = await p1;
    const initRes = initList.find(m => m.id === 1);
    const pingRes = initList.find(m => m.id === 2);
    const listRes = initList.find(m => m.id === 3);
    assert.equal(initRes.result.protocolVersion, '2025-03-26');
    assert.equal(initRes.result.serverInfo.name, 'geospace-mcp');
    assert.deepEqual(pingRes.result, {});
    assert.equal(listRes.result.tools.length, 44);
    assert.ok(listRes.result.tools.some(t => t.name === 'gis_library'));
    assert.ok(listRes.result.tools.some(t => t.name === 'gis_vector'));
    assert.ok(listRes.result.tools.some(t => t.name === 'gis_preview'));
    assert.ok(listRes.result.tools.some(t => t.name === 'gis_export'));
    assert.ok(listRes.result.tools.some(t => t.name === 'gis_pipeline'));
    assert.ok(listRes.result.tools.some(t => t.name === 'gis_convert'));

    // 2. resources & prompts
    const p2 = readResponses(output, 4);
    sendNdjson(input, { jsonrpc: '2.0', id: 4, method: 'resources/list' });
    sendNdjson(input, { jsonrpc: '2.0', id: 5, method: 'resources/read', params: { uri: 'geospace://skill/geoagent' } });
    sendNdjson(input, { jsonrpc: '2.0', id: 6, method: 'prompts/list' });
    sendNdjson(input, { jsonrpc: '2.0', id: 7, method: 'prompts/get', params: { name: 'geospace-analysis', arguments: { goal: 'Water mapping' } } });
    const p2List = await p2;
    const rList = p2List.find(m => m.id === 4);
    const rRead = p2List.find(m => m.id === 5);
    const prList = p2List.find(m => m.id === 6);
    const prGet = p2List.find(m => m.id === 7);
    assert.equal(rList.result.resources.length, 3);
    assert.match(rRead.result.contents[0].text, /GeoAgent/);
    assert.equal(prList.result.prompts.length, 2);
    assert.match(prGet.result.messages[0].content.text, /Water mapping/);

    // 3. gis_run with { layer } shorthand + publish_layer=false + progress notifications
    const p3 = readResponses(output, 3); // 2 progress notifications + 1 result
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 8,
      method: 'tools/call',
      params: {
        name: 'gis_run',
        arguments: {
          project_id: 'proj-1',
          tool_id: 'map.raster',
          publish_layer: false,
          input: { source: { layer: 'MNDWI' }, overlays: [{ layer: 'ROI' }] },
        },
        _meta: { progressToken: 'tok-1' },
      },
    });
    const runMessages = await p3;
    const finalRun = runMessages.find(m => m.id === 8);
    assert.equal(finalRun.result.isError, undefined);
    const runData = JSON.parse(finalRun.result.content[0].text);
    assert.equal(runData.status, 'succeeded');
    assert.deepEqual(runData.output_resource, { kind: 'artifact', id: 'art-map-1' });
    const taskPost = mock.calls.find(c => c.method === 'POST' && c.path === '/v1/projects/proj-1/tasks');
    assert.equal(taskPost.body.publish_layer, false);
    assert.deepEqual(taskPost.body.input.source, { kind: 'raster', id: 'ras-1', version:'v1' });
    assert.deepEqual(taskPost.body.input.overlays, [{ kind: 'dataset', id: 'ds-1', version:'v1' }]);

    // 4. gis_layer update style then gis_preview returns native MCP image content block & legend
    const p4a = readResponses(output, 1);
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 90,
      method: 'tools/call',
      params: { name: 'gis_layer', arguments: { project_id: 'proj-1', action: 'update', layer: 'MNDWI', style: { raster: { palette: 'viridis' } } } },
    });
    const [updRes] = await p4a;
    assert.equal(updRes.result.isError, undefined);

    const p4b = readResponses(output, 1);
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 9,
      method: 'tools/call',
      params: { name: 'gis_preview', arguments: { project_id: 'proj-1', layer: 'MNDWI' } },
    });
    const [prevRes] = await p4b;
    assert.equal(prevRes.result.content.length, 2);
    assert.equal(prevRes.result.content[1].type, 'image');
    assert.equal(prevRes.result.content[1].mimeType, 'image/png');
    assert.equal(prevRes.result.content[1].data, TINY_PNG_BASE64);
    assert.equal(JSON.parse(prevRes.result.content[0].text).legend.palette, 'viridis');

    // 5. gis_result returns native MCP image block & saves map file
    const mapOut = join(workDir, 'map.png');
    const p5 = readResponses(output, 1);
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 10,
      method: 'tools/call',
      params: { name: 'gis_result', arguments: { project_id: 'proj-1', task_id: 'task-1', save_map_path: mapOut } },
    });
    const [resMsg] = await p5;
    assert.equal(resMsg.result.content[1].type, 'image');
    assert.equal((await readFile(mapOut)).length, Buffer.from(TINY_PNG_BASE64, 'base64').length);

    // 6. Browser implementation rejected & workspace restriction works
    const p6 = readResponses(output, 2);
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 11,
      method: 'tools/call',
      params: {
        name: 'gis_run',
        arguments: { project_id: 'proj-1', tool_id: 'raster.otsu', implementation_id: 'browser-js', input: {} },
      },
    });
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 12,
      method: 'tools/call',
      params: {
        name: 'gis_import',
        arguments: { action: 'file', project_id: 'proj-1', file_path: '/etc/passwd' },
      },
    });
    const p6List = await p6;
    const browserErr = p6List.find(m => m.id === 11);
    const pathErr = p6List.find(m => m.id === 12);
    assert.equal(browserErr.result.isError, true);
    assert.match(browserErr.result.content[0].text, /headless/);
    assert.equal(pathErr.result.isError, true);
    assert.match(pathErr.result.content[0].text, /outside allowed workspace/);

    // 7. Shapefile auto sidecar bundling + chunked TIFF upload
    await writeFile(join(workDir, 'basin.shp'), Buffer.from('shp-bytes'));
    await writeFile(join(workDir, 'basin.dbf'), Buffer.from('dbf-bytes'));
    await writeFile(join(workDir, 'basin.prj'), Buffer.from('GEOGCS["WGS 84"]'));
    await writeFile(join(workDir, 'big.tif'), TINY_TIFF_BYTES);

    const p7 = readResponses(output, 2);
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 13,
      method: 'tools/call',
      params: { name: 'gis_import', arguments: { action: 'file', project_id: 'proj-1', file_path: join(workDir, 'basin.shp'), name: 'Basin' } },
    });
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 14,
      method: 'tools/call',
      params: { name: 'gis_import', arguments: { action: 'file', project_id: 'proj-1', file_path: join(workDir, 'big.tif'), name: 'BigRas', use_chunked: true } },
    });
    const p7List = await p7;
    const shpRes = p7List.find(m => m.id === 13);
    const chunkRes = p7List.find(m => m.id === 14);
    assert.equal(shpRes.result.isError, undefined);
    const shpPost = mock.calls.find(c => c.method === 'POST' && c.path === '/v1/files/import');
    assert.equal(shpPost.body.filename, 'basin.zip');
    assert.equal(shpPost.body.components.length, 3);
    assert.equal(JSON.parse(chunkRes.result.content[0].text).chunks_received, 2);

    // 8. gis_convert (formats + stateless file conversion) & gis_export multi-format conversion
    const sampleGeoJson = join(workDir, 'sample.geojson');
    await writeFile(sampleGeoJson, JSON.stringify({ type: 'FeatureCollection', features: [] }));
    const convertedGpkg = join(workDir, 'converted.gpkg');
    const exportedGpkg = join(workDir, 'exported_layer.gpkg');

    const p8 = readResponses(output, 3);
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 15,
      method: 'tools/call',
      params: { name: 'gis_convert', arguments: { action: 'formats' } },
    });
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 16,
      method: 'tools/call',
      params: {
        name: 'gis_convert',
        arguments: { input_path: sampleGeoJson, output_path: convertedGpkg, target_crs: 'EPSG:4547' },
      },
    });
    sendNdjson(input, {
      jsonrpc: '2.0',
      id: 17,
      method: 'tools/call',
      params: {
        name: 'gis_export',
        arguments: { kind: 'vector', project_id: 'proj-1', layer: 'ROI', output_path: exportedGpkg, format: 'gpkg', target_crs: 'EPSG:4547' },
      },
    });
    const p8List = await p8;
    const fmtRes = p8List.find(m => m.id === 15);
    const convRes = p8List.find(m => m.id === 16);
    const expRes = p8List.find(m => m.id === 17);
    assert.ok(JSON.parse(fmtRes.result.content[0].text).export.vector.gpkg);
    assert.equal(JSON.parse(convRes.result.content[0].text).converted, true);
    assert.equal(JSON.parse(expRes.result.content[0].text).format, 'gpkg');
    assert.match((await readFile(convertedGpkg)).toString('utf8'), /SQLite format 3/);
    assert.match((await readFile(exportedGpkg)).toString('utf8'), /layer-gpkg/);
  } finally {
    await handle.close();
    await rm(workDir, { recursive: true, force: true });
    await new Promise(r => mock.server.close(r));
  }
});

test('MCP binary supports LSP Content-Length framing cleanly over stdio', async () => {
  const mock = await createMockBackend();
  const child = spawn(
    process.execPath,
    [new URL('../bin/geospace-mcp.mjs', import.meta.url).pathname, '--backend-url', mock.origin],
    { stdio: ['pipe', 'pipe', 'pipe'] }
  );

  try {
    const req = JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05' } });
    child.stdin.write(`Content-Length: ${Buffer.byteLength(req, 'utf8')}\r\n\r\n${req}`);

    const reply = await new Promise((resolve, reject) => {
      let buf = Buffer.alloc(0);
      child.stdout.on('data', chunk => {
        buf = Buffer.concat([buf, chunk]);
        const sep = buf.indexOf('\r\n\r\n');
        if (sep !== -1) {
          const len = Number(/Content-Length:\s*(\d+)/i.exec(buf.subarray(0, sep).toString('ascii'))[1]);
          if (buf.length >= sep + 4 + len) {
            resolve(JSON.parse(buf.subarray(sep + 4, sep + 4 + len).toString('utf8')));
          }
        }
      });
      child.once('error', reject);
    });
    assert.equal(reply.result.protocolVersion, '2024-11-05');
    assert.equal(reply.result.serverInfo.name, 'geospace-mcp');
  } finally {
    child.stdin.end();
    await new Promise(r => child.once('close', r));
    await new Promise(r => mock.server.close(r));
  }
});

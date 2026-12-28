import { readFile } from 'node:fs/promises';
import { createGeospaceConnection } from './runtime.mjs';
import { createToolset } from './tools.mjs';
import { formatToolError, ToolInputError, toolExitCode } from './references.mjs';
import { parseCommandArgs } from './cli-options.mjs';

const HELP = `GeoSpace Headless CLI — Native GIS Automation without Browser UI

Usage:
  geospace [global options] <command> [args...]

Global Options:
  --backend-url <url>     Loopback GIS backend URL (else auto-manages bundled or .venv backend)
  --state-dir <dir>       Data directory for auto-managed backend (default: ~/.geospace/state)
  --runtime-root <dir>    Bundled runtime root directory
  --python <path>         Python interpreter path for backend
  --workspace <dir>       Restrict local file import/export paths to directory (repeatable)
  --compact               Print compact single-line JSON output
  -v, --version           Print version
  -h, --help              Show this help

Commands:
  status
  projects list | create <name> | get <project_id> | update <project_id> [--name <n>] [--view <json>]
  context <project_id> [--full] [--no-models] [--no-tasks] [--resource-status]
  tools search [query] [--project <id>] [--no-schema] [--limit N] | schema <tool_id> | crs [query] [--kind geographic|projected] | crs-info <EPSG:code>
  providers arcpy | qgis | qgis-algo [id] [--search q] | python <project_id>
  source <project_id> <action> [--json <json>]
  import <project_id> <file_path> [--name <n>] [--source-crs EPSG:xxxx] [--repair] [--chunked] [--target-crs EPSG:xxxx] [--resolution n] [--resampling nearest|bilinear|cubic] [--inspect-only] [--no-add]
  import-geojson <project_id> <name> <geojson_file_or_json>
  import-package <zip_path> [--name <n>] [--request-key <key>]
  layer <project_id> get|update|delete|show|hide|only|reorder|fit|content ...
  edit <project_id> <action> [--layer <id_or_name>] [--json <json>]
  run <project_id> <tool_id> [--input <json> | --input-file <path>] [--output-name <n>] [--no-publish] [--no-cache] [--dry-run] [--impl <id>] [--wait <sec>]
  pipeline <project_id> (--steps <json> | --steps-file <path>) [--request-key <key>] [--name <n>] [--dry-run] [--no-cache] [--wait <sec>]
  pipeline <project_id> list | status <pipeline_id> [--wait 0..60] | cancel <pipeline_id>
  task <project_id> list|status|wait|cancel|diagnostics|events [task_id] [--search <q>] [--status <s>] [--wait <sec>]
  result <project_id> <task_id> [--save-map <path>]
  preview <project_id> <layer_id_or_name> [--out <png_path>] [--band N]
  export <project_id> raster|vector|map|report-csv|package <target> --out <path> [--format <fmt>] [--target-crs EPSG:xxxx] [--bands 1,2,3] [--dtype uint8|float32] [--compress deflate|lzw] [--stretch none|minmax|percentile] [--encoding UTF-8|GBK]
  convert formats | <input_path> <output_path> [--format <fmt>] [--source-crs EPSG:xxxx] [--target-crs EPSG:xxxx] [--bands 1,2,3] [--dtype ...] [--compress ...] [--stretch ...] | --project <pid> --layer <name_or_id> <output_path> [flags]
  model <project_id> catalog|list|read|validate|save|delete|run|run-status|run-wait|run-cancel|runs ...
  model <project_id> run <model_id> [--input-review @validation.json] [--revision <n>] [--request-key <key>] [--wait <sec>]
  model <project_id> run-verify <run_id> --node-id <output_id> [--reference-layer <name_or_id> [--out <difference.tif>]]
  call <tool_name> [<json_args> | -]

Exit codes:
  0  Success or accepted request. Check status before consuming asynchronous results.
  1  Execution error or failed task.
  2  Invalid options, input, or preflight.
`;

async function readStdinText() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  return Buffer.concat(chunks).toString('utf8');
}

async function parseJsonInput(raw) {
  if (!raw) return {};
  if (raw === '-') return JSON.parse(await readStdinText());
  if (raw.startsWith('@')) return JSON.parse(await readFile(raw.slice(1), 'utf8'));
  return JSON.parse(raw);
}

function parseArgv(argv) {
  const global = { allowedRoots: [], compact: false };
  const tokens = [...argv];
  while (tokens.length > 0) {
    const cur = tokens[0];
    if (['--backend-url', '--state-dir', '--runtime-root', '--python', '--workspace'].includes(cur)
        && (!tokens[1]?.trim() || tokens[1].startsWith('--'))) {
      throw new ToolInputError(`${cur} requires a value`);
    }
    if (cur === '--help' || cur === '-h') {
      global.help = true;
      tokens.shift();
    } else if (cur === '--version' || cur === '-v') {
      global.version = true;
      tokens.shift();
    } else if (cur === '--compact') {
      global.compact = true;
      tokens.shift();
    } else if (cur === '--backend-url') {
      tokens.shift();
      global.backendUrl = tokens.shift();
    } else if (cur === '--state-dir') {
      tokens.shift();
      global.stateDir = tokens.shift();
    } else if (cur === '--runtime-root') {
      tokens.shift();
      global.runtimeRoot = tokens.shift();
    } else if (cur === '--python') {
      tokens.shift();
      global.python = tokens.shift();
    } else if (cur === '--workspace') {
      tokens.shift();
      global.allowedRoots.push(tokens.shift());
    } else {
      break;
    }
  }
  return { global, tokens };
}

async function dispatchCliCommand(cmd, { positional, flags }, { byName }) {

  const runTool = async (name, args) => {
    const tool = byName.get(name);
    if (!tool) throw new ToolInputError(`Unknown tool: ${name}`);
    const { data } = await tool.execute(args, { signal: undefined });
    return { data, code: toolExitCode(data, args?.action) };
  };

  if (cmd === 'status') return runTool('gis_status', {});

  if (cmd === 'call') {
    const toolName = positional[0];
    if (!toolName) throw new ToolInputError('Usage: geospace call <tool_name> [<json_args> | -]');
    const argSource = flags.json || flags.input || positional[1];
    const parsedArgs = flags['input-file']
      ? JSON.parse(await readFile(flags['input-file'], 'utf8'))
      : await parseJsonInput(argSource);
    return runTool(toolName, parsedArgs);
  }

  if (cmd === 'projects') {
    const sub = positional[0] || 'list';
    if (sub === 'list') return runTool('gis_projects', { action: 'list' });
    if (sub === 'create') return runTool('gis_projects', { action: 'create', name: positional[1] || flags.name });
    if (sub === 'get') return runTool('gis_projects', { action: 'get', project_id: positional[1] });
    if (sub === 'update') {
      return runTool('gis_projects', {
        action: 'update',
        project_id: positional[1],
        ...(flags.name ? { name: flags.name } : {}),
        ...(flags.view ? { view: await parseJsonInput(flags.view) } : {}),
        ...(flags.revision ? { revision: Number(flags.revision) } : {}),
      });
    }
    throw new ToolInputError(`Unknown projects subcommand: ${sub}`);
  }

  if (cmd === 'context') {
    return runTool('gis_context', {
      project_id: positional[0],
      detail: flags.full ? 'full' : 'summary',
      include_models: !flags['no-models'],
      include_recent_tasks: !flags['no-tasks'],
      include_resource_status: Boolean(flags['resource-status']),
    });
  }

  if (cmd === 'tools') {
    const sub = positional[0] || 'search';
    if (sub === 'schema') return runTool('gis_tools', { action: 'schema', tool_id: positional[1] });
    if (sub === 'crs-info') return runTool('gis_tools', { action: 'crs_info', epsg: positional[1] });
    if (sub === 'crs') {
      return runTool('gis_tools', {
        action: 'crs_search',
        query: positional[1] || flags.query || '',
        ...(flags.kind ? { kind: flags.kind } : {}),
        ...(flags.limit ? { limit: Number(flags.limit) } : {}),
      });
    }
    const query = sub === 'search' ? positional.slice(1).join(' ') : positional.join(' ');
    return runTool('gis_tools', {
      action: 'search',
      query: query || flags.query || '',
      ...(flags.project ? { project_id: flags.project } : {}),
      include_compact_schema: !flags['no-schema'],
      ...(flags.limit ? { limit: Number(flags.limit) } : {}),
    });
  }

  if (cmd === 'providers') {
    const sub = positional[0];
    if (sub === 'arcpy') return runTool('gis_providers', { action: 'arcpy_status' });
    if (sub === 'qgis') return runTool('gis_providers', { action: 'qgis_status' });
    if (sub === 'qgis-algo') {
      return runTool('gis_providers', {
        action: 'qgis_algorithms',
        ...(positional[1] ? { algorithm_id: positional[1] } : {}),
        ...(flags.search ? { search: flags.search } : {}),
      });
    }
    if (sub === 'python') return runTool('gis_providers', { action: 'python_env', project_id: positional[1] });
    throw new ToolInputError(`Unknown providers subcommand: ${sub}`);
  }

  if (cmd === 'source') {
    const [project_id, action] = positional;
    const extra = flags.json ? await parseJsonInput(flags.json) : {};
    return runTool('gis_source', { project_id, action, ...extra });
  }

  if (cmd === 'import') {
    const [project_id, file_path] = positional;
    return runTool('gis_import', {
      action: flags['inspect-only'] ? 'inspect_file' : 'file',
      project_id,
      file_path,
      ...(flags.name ? { name: flags.name } : {}),
      ...(flags['source-crs'] ? { source_crs: flags['source-crs'] } : {}),
      ...(flags.repair ? { repair_geometry: true } : {}),
      ...(flags['target-crs'] ? {target_crs:flags['target-crs']} : {}),
      ...(flags.resolution ? {resolution:Number(flags.resolution)} : {}),
      ...(flags.resampling ? {resampling:flags.resampling} : {}),
      ...(flags.chunked ? { use_chunked: true } : {}),
      ...(flags['no-add'] ? { add_to_project: false } : {}),
    });
  }

  if (cmd === 'import-geojson') {
    const [project_id, name, source] = positional;
    if (!source) throw new ToolInputError('Usage: geospace import-geojson <project_id> <name> <geojson_file_or_json>');
    let geojson;
    if (source.trim().startsWith('{')) geojson = JSON.parse(source);
    else geojson = JSON.parse(await readFile(source, 'utf8'));
    return runTool('gis_import', { action: 'geojson', project_id, name, geojson });
  }

  if (cmd === 'import-package') {
    return runTool('gis_import', {
      action: 'package',
      file_path: positional[0],
      ...(flags.name ? { name: flags.name } : {}),
      ...(flags['request-key'] ? { request_key: flags['request-key'] } : {}),
    });
  }

  if (cmd === 'layer') {
    const [project_id, sub, target] = positional;
    if (sub === 'show' || sub === 'hide') {
      return runTool('gis_layer', { project_id, action: 'update', layer: target, visible: sub === 'show' });
    }
    if (sub === 'only') {
      const list = positional.slice(2);
      return runTool('gis_layer', { project_id, action: 'set_visibility', only_visible: list });
    }
    if (sub === 'fit') return runTool('gis_layer', { project_id, action: 'fit_view', layer: target });
    if (sub === 'reorder') {
      const styleOrMove = flags['move-to'];
      if (styleOrMove) {
        return runTool('gis_layer', { project_id, action: 'reorder', layer: target, move_to: styleOrMove });
      }
      return runTool('gis_layer', { project_id, action: 'reorder', order: positional.slice(2) });
    }
    if (sub === 'update') {
      return runTool('gis_layer', {
        project_id,
        action: 'update',
        layer: target,
        ...(flags.name ? { name: flags.name } : {}),
        ...(flags.visible !== undefined ? { visible: flags.visible !== 'false' } : {}),
        ...(flags.style ? { style: await parseJsonInput(flags.style) } : {}),
      });
    }
    if (['get', 'delete', 'content'].includes(sub)) {
      return runTool('gis_layer', {
        project_id,
        action: sub,
        layer: target,
        ...(flags.limit ? { limit: Number(flags.limit) } : {}),
        ...(flags.offset ? { offset: Number(flags.offset) } : {}),
        ...(flags['include-geometry'] ? { include_geometry: true } : {}),
      });
    }
    throw new ToolInputError(`Unknown layer subcommand: ${sub}`);
  }

  if (cmd === 'edit') {
    const [project_id, action] = positional;
    if (!action) throw new ToolInputError('Usage: geospace edit <project_id> <action>');
    const payload = flags.json ? await parseJsonInput(flags.json) : undefined;
    return runTool('gis_edit', {
      project_id,
      action: action.replaceAll('-', '_'),
      ...(flags.layer ? { layer: flags.layer } : {}),
      ...(flags['layer-id'] ? { layer_id: flags['layer-id'] } : {}),
      ...(payload ? { payload } : {}),
    });
  }

  if (cmd === 'run') {
    const [project_id, tool_id] = positional;
    const input = flags['input-file']
      ? JSON.parse(await readFile(flags['input-file'], 'utf8'))
      : await parseJsonInput(flags.input || positional[2]);
    return runTool('gis_run', {
      project_id,
      tool_id,
      input,
      ...(flags['request-key'] ? { request_key: flags['request-key'] } : {}),
      ...(flags['output-name'] ? { output_name: flags['output-name'] } : {}),
      ...(flags['no-publish'] ? { publish_layer: false } : {}),
      use_cache: !flags['no-cache'],
      dry_run: Boolean(flags['dry-run']),
      ...(flags.impl ? { implementation_id: flags.impl } : {}),
      ...(flags.wait ? { wait_seconds: Number(flags.wait) } : {}),
    });
  }

  if (cmd === 'pipeline') {
    const [project_id, action, pipeline_id] = positional;
    if (['list', 'status', 'cancel'].includes(action)) {
      if (positional.length !== (action === 'list' ? 2 : 3)) {
        throw new ToolInputError('Usage: geospace pipeline <project_id> list | status <pipeline_id> [--wait 0..60] | cancel <pipeline_id>');
      }
      return runTool('gis_pipeline', {
        project_id, action,
        ...(pipeline_id ? { pipeline_id } : {}),
        ...(flags.wait ? { wait_seconds: Number(flags.wait) } : {}),
      });
    }
    if (positional.length > (flags.steps || flags['steps-file'] ? 1 : 2)) throw new ToolInputError('Unexpected pipeline argument');
    const rawSteps = flags['steps-file']
      ? JSON.parse(await readFile(flags['steps-file'], 'utf8'))
      : await parseJsonInput(flags.steps || positional[1]);
    const steps = Array.isArray(rawSteps) ? rawSteps : rawSteps?.steps;
    return runTool('gis_pipeline', {
      project_id,
      ...(flags['request-key'] ? { request_key: flags['request-key'] } : {}),
      ...(flags.name ? { name: flags.name } : {}),
      use_cache: !flags['no-cache'],
      dry_run: Boolean(flags['dry-run']),
      ...(flags.wait ? { wait_seconds: Number(flags.wait) } : {}),
      steps,
    });
  }

  if (cmd === 'task') {
    const [project_id, sub = 'list', task_id] = positional;
    return runTool('gis_task', {
      project_id,
      action: sub,
      ...(task_id ? { task_id } : {}),
      ...(flags.search ? { search: flags.search } : {}),
      ...(flags.status ? { status: flags.status } : {}),
      ...(flags.wait ? { wait_seconds: Number(flags.wait) } : {}),
    });
  }

  if (cmd === 'result') {
    const [project_id, task_id] = positional;
    return runTool('gis_result', {
      project_id,
      task_id,
      include_image: Boolean(flags['save-map']),
      ...(flags['save-map'] ? { save_map_path: flags['save-map'] } : {}),
    });
  }

  if (cmd === 'preview') {
    const [project_id, target] = positional;
    return runTool('gis_preview', {
      ...(project_id === '-' ? { raster_id: target } : { project_id, layer: target }),
      include_image: false,
      ...(flags.band ? { band: Number(flags.band) } : {}),
      ...(flags.out ? { save_path: flags.out } : {}),
    });
  }

  if (cmd === 'export') {
    const [project_id, rawKind, target] = positional;
    const kind = rawKind === 'report-csv' ? 'report_csv' : rawKind === 'package' ? 'project_package' : rawKind;
    const args = {
      kind,
      output_path: flags.out,
      ...(project_id !== '-' ? { project_id } : {}),
      ...(flags.format ? { format: flags.format } : {}),
      ...(flags['target-crs'] ? { target_crs: flags['target-crs'] } : {}),
      ...(flags['layer-name'] ? { layer_name: flags['layer-name'] } : {}),
      ...(flags.encoding ? { encoding: flags.encoding } : {}),
      ...(flags.resampling ? { resampling: flags.resampling } : {}),
      ...(flags['binary-mask-to-continuous'] ? { binary_mask_to_continuous: true } : {}),
      ...(flags.bands ? { bands: String(flags.bands).split(',').map(v => Number(v.trim())) } : {}),
      ...(flags.dtype ? { dtype: flags.dtype } : {}),
      ...(flags.compress ? { compress: flags.compress } : {}),
      ...(flags.nodata !== undefined ? { nodata: Number(flags.nodata) } : {}),
      ...(flags.stretch ? { stretch: flags.stretch } : {}),
    };
    if (kind === 'raster' || kind === 'vector') {
      if (flags.task) args.task_id = flags.task;
      else if (flags.artifact) args.artifact_id = flags.artifact;
      else if (flags.raster) args.raster_id = flags.raster;
      else if (flags.dataset) args.dataset_id = flags.dataset;
      else args.layer = target;
    } else if (kind === 'map' || kind === 'report_csv') {
      if (flags.artifact) args.artifact_id = flags.artifact;
      else args.task_id = target;
    }
    return runTool('gis_export', args);
  }

  if (cmd === 'convert') {
    if (positional[0] === 'formats') {
      return runTool('gis_convert', { action: 'formats' });
    }
    const common = {
      ...(flags.format ? { format: flags.format } : {}),
      ...(flags['source-crs'] ? { source_crs: flags['source-crs'] } : {}),
      ...(flags.override ? { override_source_crs: true } : {}),
      ...(flags.repair ? { repair_geometry: true } : {}),
      ...(flags['source-layer'] ? { source_layer: flags['source-layer'] } : {}),
      ...(flags['target-crs'] ? { target_crs: flags['target-crs'] } : {}),
      ...(flags['layer-name'] ? { layer_name: flags['layer-name'] } : {}),
      ...(flags.encoding ? { encoding: flags.encoding } : {}),
      ...(flags.resampling ? { resampling: flags.resampling } : {}),
      ...(flags['binary-mask-to-continuous'] ? { binary_mask_to_continuous: true } : {}),
      ...(flags.bands ? { bands: String(flags.bands).split(',').map(v => Number(v.trim())) } : {}),
      ...(flags.dtype ? { dtype: flags.dtype } : {}),
      ...(flags.compress ? { compress: flags.compress } : {}),
      ...(flags.nodata !== undefined ? { nodata: Number(flags.nodata) } : {}),
      ...(flags.stretch ? { stretch: flags.stretch } : {}),
    };
    if (flags.project || flags.dataset || flags.raster || flags.artifact || flags.task) {
      return runTool('gis_convert', {
        action: 'convert',
        ...(flags.project ? { project_id: flags.project } : {}),
        ...(flags.layer ? { layer: flags.layer } : {}),
        ...(flags['layer-id'] ? { layer_id: flags['layer-id'] } : {}),
        ...(flags.dataset ? { dataset_id: flags.dataset } : {}),
        ...(flags.raster ? { raster_id: flags.raster } : {}),
        ...(flags.artifact ? { artifact_id: flags.artifact } : {}),
        ...(flags.task ? { task_id: flags.task } : {}),
        output_path: flags.out || positional[0],
        ...common,
      });
    }
    return runTool('gis_convert', {
      action: 'convert',
      input_path: positional[0],
      output_path: flags.out || positional[1],
      ...common,
    });
  }

  if (cmd === 'model') {
    const [project_id, rawSub, target] = positional;
    const actionMap = {
      'run-status': 'run_status',
      'run-wait': 'run_wait',
      'run-cancel': 'run_cancel',
      'run-verify': 'run_verify',
      runs: 'list_runs',
    };
    const action = actionMap[rawSub] || rawSub;
    const review = flags['input-review'] ? await parseJsonInput(flags['input-review']) : undefined;
    const graph = flags['graph-file']
      ? JSON.parse(await readFile(flags['graph-file'], 'utf8'))
      : flags.graph
        ? await parseJsonInput(flags.graph)
        : undefined;
    return runTool('gis_model', {
      project_id,
      action,
      ...(action === 'run_status' || action === 'run_wait' || action === 'run_cancel' || action === 'run_verify'
        ? { run_id: target }
        : target
          ? { model_id: target }
          : {}),
      ...(flags.revision ? { revision: Number(flags.revision) } : {}),
      ...(flags.wait ? { wait_seconds: Number(flags.wait) } : {}),
      ...(graph ? { graph } : {}),
      ...(flags['node-id'] ? { node_id: flags['node-id'] } : {}),
      ...(flags['reference-layer'] ? { reference_layer: flags['reference-layer'] } : {}),
      ...(flags.out ? { difference_path: flags.out } : {}),
      ...(review !== undefined ? { input_review: review?.validation?.input_review ?? review?.input_review ?? review } : {}),
      ...(flags['request-key'] ? { request_key: flags['request-key'] } : {}),
    });
  }

  throw new ToolInputError(`Unknown command "${cmd}". Run "geospace --help" for usage.`);
}

/**
 * Run the GeoSpace CLI against argv and write JSON results to stdout/stderr.
 */
export async function runCli(argv = process.argv.slice(2), { stdout = process.stdout, stderr = process.stderr } = {}) {
  let connection;
  try {
    const { global, tokens } = parseArgv(argv);
    if (global.help || (!global.version && tokens.length === 0)) {
      stdout.write(HELP);
      return 0;
    }
    if (global.version) {
      stdout.write('geospace 0.1.0\n');
      return 0;
    }

    const [cmd, ...rest] = tokens;
    const parsed = parseCommandArgs(cmd, rest);
    const envRoots = (process.env.GEOSPACE_ALLOWED_PATHS || '')
      .split(',')
      .map(s => s.trim())
      .filter(Boolean);
    connection = await createGeospaceConnection({
      backendUrl: global.backendUrl,
      stateDir: global.stateDir,
      runtimeRoot: global.runtimeRoot,
      python: global.python,
    });

    const toolset = createToolset(connection, {
      allowedRoots: [...global.allowedRoots, ...envRoots],
    });
    const result = await dispatchCliCommand(cmd, parsed, toolset);
    const out = global.compact ? JSON.stringify(result.data) : JSON.stringify(result.data, null, 2);
    stdout.write(`${out}\n`);
    return result.code;
  } catch (err) {
    const formatted = formatToolError(err instanceof SyntaxError ? new ToolInputError(err.message) : err);
    stderr.write(`${JSON.stringify(formatted, null, 2)}\n`);
    return formatted.error_kind === 'validation' ? 2 : 1;
  } finally {
    await connection?.close();
  }
}

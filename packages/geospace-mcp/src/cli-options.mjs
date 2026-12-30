import { ToolInputError } from './references.mjs';

const simpleFlags = {
  status: '',
  call: 'json input input-file',
  context: 'full no-models no-tasks resource-status',
  source: 'json',
  import: 'name source-crs repair target-crs resolution resampling chunked no-add inspect-only',
  'import-geojson': '',
  'import-package': 'name request-key',
  edit: 'json layer layer-id',
  run: 'input input-file output-name no-publish no-cache dry-run impl wait request-key',
  result: 'save-map',
  preview: 'band out',
};
const rasterOptions = 'resampling bands dtype compress nodata stretch binary-mask-to-continuous';
const switches = new Set([
  'full', 'no-models', 'no-tasks', 'resource-status', 'no-schema', 'repair', 'chunked',
  'no-add', 'inspect-only', 'include-geometry', 'no-publish', 'no-cache', 'dry-run', 'override', 'binary-mask-to-continuous',
]);

// Resolve the action after tokenizing. Options may precede their positional arguments.
function flagsFor(command, [first, second], flags) {
  if (Object.hasOwn(simpleFlags, command)) return simpleFlags[command];
  switch (command) {
    case 'projects':
      if (first === 'update') return 'name view revision';
      return first === 'create' ? 'name' : '';
    case 'tools':
      if (first === 'schema' || first === 'crs-info') return '';
      return first === 'crs' ? 'query kind limit' : 'query project no-schema limit';
    case 'providers': return first === 'qgis-algo' ? 'search' : '';
    case 'layer':
      if (second === 'update') return 'name visible style';
      if (second === 'reorder') return 'move-to';
      if (second === 'content') return 'limit offset include-geometry';
      return '';
    case 'pipeline':
      if (second === 'status') return 'wait';
      if (second === 'cancel' || second === 'list') return '';
      return 'steps steps-file name no-cache dry-run wait request-key';
    case 'task':
      if (!second || second === 'list') return 'search status';
      return second === 'wait' ? 'wait' : '';
    case 'export':
      if (second === 'raster') return 'out format target-crs task raster artifact ' + rasterOptions;
      if (second === 'vector') return 'out format target-crs task dataset artifact layer-name encoding';
      if (second === 'map') return 'out artifact format';
      if (second === 'report-csv' || second === 'report_csv') return 'out artifact';
      return 'out';
    case 'convert':
      if (first === 'formats') return '';
      return 'out format target-crs layer-name encoding ' + rasterOptions +
        (flags.project || flags.dataset || flags.raster || flags.artifact || flags.task
          ? ' project layer layer-id dataset raster artifact task'
          : ' source-crs override repair source-layer');
    case 'model':
      if (second === 'validate') return 'graph graph-file';
      if (second === 'save') return 'graph graph-file revision';
      if (second === 'delete') return 'revision';
      if (second === 'run') return 'wait revision input-review request-key';
      if (second === 'run-verify' || second === 'run_verify') return 'node-id reference-layer out';
      return second === 'run-wait' || second === 'run_wait' ? 'wait' : '';
    default: throw new ToolInputError(`Unknown command "${command}". Run "geospace --help" for usage.`);
  }
}

function editDistance(key, option) {
  if (Math.abs(key.length - option.length) > 2) return Infinity;
  let row = Array.from({ length: option.length + 1 }, (_, i) => i);
  for (let i = 0; i < key.length; i++) {
    const next = [i + 1];
    for (let j = 0; j < option.length; j++) {
      next.push(Math.min(row[j + 1] + 1, next[j] + 1, row[j] + (key[i] === option[j] ? 0 : 1)));
    }
    row = next;
  }
  return row[option.length];
}

function validateFlags(cmd, positional, flags) {
  const allowed = flagsFor(cmd, positional, flags).split(' ').filter(Boolean);
  for (const [key, value] of Object.entries(flags)) {
    if (!allowed.includes(key)) {
      const nearest = allowed.map(opt => [opt, editDistance(key, opt)]).sort((a,b) => a[1] - b[1])[0];
      const hint = nearest && nearest[1] <= 2 ? ` Did you mean --${nearest[0]}?` : '';
      throw new ToolInputError(`Unknown option --${key} for ${cmd}.${hint}`);
    }
    if (switches.has(key)) continue;
    if (typeof value !== 'string' || !value.trim()) throw new ToolInputError(`--${key} requires a value`);
    const num = Number(value);
    const bad = () => { throw new ToolInputError(`Invalid value for --${key}`); };
    if (key === 'wait') {
      if (!Number.isFinite(num) || num < (cmd === 'task' ? 1 : 0) || num > 300) bad();
      if (cmd === 'pipeline' && (!Number.isInteger(num) || num > 60)) bad();
    }
    if (['revision', 'limit', 'offset', 'band'].includes(key) &&
        (!Number.isSafeInteger(num) || num < (key === 'offset' ? 0 : 1))) bad();
    if (key === 'resolution' && !(Number.isFinite(num) && num > 0)) bad();
    if (key === 'nodata' && !Number.isFinite(num)) bad();
    if (key === 'bands' && value.split(',').some(v => !Number.isSafeInteger(Number(v)) || Number(v) < 1)) bad();
    if (key === 'resampling' && !['nearest', 'bilinear', 'cubic'].includes(value) && !(cmd !== 'import' && value === 'average')) bad();
    if (key === 'visible' && value !== 'true' && value !== 'false') bad();
  }
  const exclusiveGroups = [
    ['input', 'input-file', 'json'], ['graph', 'graph-file'], ['steps', 'steps-file'],
    ['raster', 'dataset', 'artifact', 'task', 'layer', 'layer-id'],
  ];
  for (const group of exclusiveGroups) {
    const present = group.filter(key => Object.hasOwn(flags, key));
    if (present.length > 1) throw new ToolInputError('Conflicting options: --' + present.join(', --'));
  }
}

export function parseCommandArgs(cmd, tokens) {
  const positional = [];
  const flags = Object.create(null);
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (t === '--') {
      positional.push(...tokens.slice(i + 1));
      break;
    }
    if (!t.startsWith('--')) {
      positional.push(t);
      continue;
    }
    const eq = t.indexOf('=');
    const key = t.slice(2, eq === -1 ? undefined : eq);
    if (Object.hasOwn(flags, key)) throw new ToolInputError(`Duplicate option --${key}`);
    if (switches.has(key)) {
      if (eq !== -1) throw new ToolInputError(`--${key} takes no value`);
      flags[key] = true;
    } else if (eq !== -1) {
      flags[key] = t.slice(eq + 1);
    } else if (key === 'visible' && !['true', 'false'].includes(tokens[i + 1])) {
      flags[key] = 'true';
    } else {
      flags[key] = tokens[i + 1] !== undefined && !tokens[i + 1].startsWith('--') ? tokens[++i] : undefined;
    }
  }
  validateFlags(cmd, positional, flags);
  return { positional, flags };
}

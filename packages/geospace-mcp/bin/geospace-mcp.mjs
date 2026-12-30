#!/usr/bin/env node
import { createGeospaceConnection } from '../src/runtime.mjs';
import { createMcpServer } from '../src/mcp-server.mjs';

function parseArgs(argv) {
  const opts = { allowedRoots: [] };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') opts.help = true;
    else if (arg === '--version' || arg === '-v') opts.version = true;
    else if (arg === '--backend-url') opts.backendUrl = argv[++i];
    else if (arg === '--web-url') {
      opts.webUrl = argv[++i];
      if (!opts.webUrl) throw new Error('--web-url requires a loopback HTTP origin');
    }
    else if (arg === '--state-dir') opts.stateDir = argv[++i];
    else if (arg === '--runtime-root') opts.runtimeRoot = argv[++i];
    else if (arg === '--python') opts.python = argv[++i];
    else if (arg === '--qgis') opts.qgisExecutable = argv[++i];
    else if (arg === '--workspace') opts.allowedRoots.push(argv[++i]);
    else throw new Error(`Unknown option: ${arg}`);
  }
  return opts;
}

const HELP = `GeoSpace MCP Server (stdio JSON-RPC 2.0)

Usage:
  geospace-mcp [options]

Options:
  --backend-url <url>     Connect to an already running loopback GeoSpace GIS service (e.g. http://127.0.0.1:8768)
  --web-url <url>         Discover the active GIS backend via the local Web app before each request
  --state-dir <dir>       Data directory for auto-managed GeoSpace backend (default: ~/.geospace/state)
  --runtime-root <dir>    Bundled GIS runtime directory containing manifest.json
  --python <path>         Explicit Python interpreter path for repo backend (.venv/bin/python)
  --qgis <path>           Explicit QGIS executable path
  --workspace <dir>       Restrict local file import/export paths to this directory (repeatable)
  -v, --version           Print version
  -h, --help              Show this help
`;

async function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (err) {
    process.stderr.write(`${err.message}\n\n${HELP}`);
    process.exit(2);
  }

  if (opts.help) {
    process.stdout.write(HELP);
    return;
  }
  if (opts.version) {
    process.stdout.write('geospace-mcp 0.1.0\n');
    return;
  }

  const envRoots = (process.env.GEOSPACE_ALLOWED_PATHS || '')
    .split(',')
    .map(s => s.trim())
    .filter(Boolean);
  const allowedRoots = [...opts.allowedRoots, ...envRoots];

  const connection = await createGeospaceConnection({
    backendUrl: opts.backendUrl,
    webUrl: opts.webUrl,
    stateDir: opts.stateDir,
    runtimeRoot: opts.runtimeRoot,
    python: opts.python,
    qgisExecutable: opts.qgisExecutable,
  });

  const server = createMcpServer(connection, { allowedRoots });
  const handle = server.attach(process.stdin, process.stdout);
  process.stderr.write(`[geospace-mcp] ready (mode=${connection.mode}, origin=${connection.origin})\n`);

  const shutdown = async () => {
    await handle.close();
    process.exit(0);
  };
  process.on('SIGINT', () => void shutdown());
  process.on('SIGTERM', () => void shutdown());
}

main().catch(err => {
  process.stderr.write(`[geospace-mcp] fatal: ${err.message}\n`);
  process.exit(1);
});

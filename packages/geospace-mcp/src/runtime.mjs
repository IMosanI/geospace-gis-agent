import { access, mkdir, open, realpath } from 'node:fs/promises';
import { createServer } from 'node:net';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { homedir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import {
  backendOrigin,
  clientFor,
  createManagedRuntime,
  resolveRuntimeRoot,
} from '../../gis-core/server.mjs';

const REPO_ROOT = resolve(new URL('../../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'));
const delay = ms => new Promise(r => setTimeout(r, ms));

async function fileExists(targetPath) {
  try {
    await access(targetPath);
    return true;
  } catch {
    return false;
  }
}

async function freeLoopbackPort() {
  const server = createServer();
  await new Promise((accept, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', accept);
  });
  const { port } = server.address();
  await new Promise((accept, reject) => server.close(err => (err ? reject(err) : accept())));
  return port;
}

async function createSourceVenvRuntime({ dataDirectory, pythonPath, qgisExecutable, startupTimeout = 45000 }) {
  const directory = resolve(dataDirectory);
  const logPath = join(directory, '.service', 'mcp-backend.log');
  const backendDir = join(REPO_ROOT, 'backend');
  const pythonCandidates = [
    pythonPath,
    process.env.GEOSPACE_PYTHON,
    join(REPO_ROOT, '.venv', 'bin', 'python'),
    join(REPO_ROOT, '.venv', 'Scripts', 'python.exe'),
  ].filter(Boolean);

  let selectedPython = null;
  for (const candidate of pythonCandidates) {
    if (await fileExists(candidate)) {
      selectedPython = candidate;
      break;
    }
  }
  const backendMain = join(backendDir, 'app', 'managed_service.py');
  if (!selectedPython || !(await fileExists(backendMain))) {
    throw new Error(
      'Unable to locate a bundled GIS runtime or repository .venv Python backend. ' +
      'Provide --backend-url, --runtime-root, --python, or start the GeoSpace backend service first.'
    );
  }

  const port = await freeLoopbackPort();
  const origin = `http://127.0.0.1:${port}`;
  let state = 'stopped';
  let message = '';
  let child = null;
  let boot = null;
  let controller = null;
  let closed = null;
  let stopping = null;

  const info = () => ({
    mode: 'source-venv',
    state,
    origin,
    python: selectedPython,
    backend_dir: backendDir,
    data_directory: directory,
    log_path: logPath,
    pid: child?.pid ?? null,
    message,
  });

  async function stop() {
    if (stopping) return stopping;
    if (!child) {
      controller?.abort();
      state = 'stopped';
      return;
    }
    state = 'stopping';
    controller?.abort();
    const owned = child;
    stopping = (async () => {
      try {
        owned.stdin?.end('stop\n');
      } catch {
        // Ignore broken pipe during teardown.
      }
      const timer = setTimeout(() => {
        if (owned.exitCode === null && owned.signalCode === null) {
          owned.kill('SIGTERM');
        }
      }, 8000);
      const killTimer = setTimeout(() => {
        if (owned.exitCode === null && owned.signalCode === null) {
          owned.kill('SIGKILL');
        }
      }, 12000);
      try {
        await closed;
      } finally {
        clearTimeout(timer);
        clearTimeout(killTimer);
        child = null;
        state = 'stopped';
        stopping = null;
      }
    })();
    return stopping;
  }

  function start() {
    if (boot && ['starting', 'ready'].includes(state)) return boot;
    boot = (async () => {
      if (stopping) await stopping;
      state = 'starting';
      message = 'Starting GeoSpace GIS backend from repository .venv...';
      controller = new AbortController();
      const instance = randomUUID();
      try {
        await mkdir(join(directory, '.service'), { recursive: true });
        const logHandle = await open(logPath, 'a');
        const env = {
          ...process.env,
          GEOSPACE_STATE_DIR: directory,
          GEOSPACE_SERVICE_INSTANCE_ID: instance,
          PYTHONDONTWRITEBYTECODE: '1',
          PYTHONNOUSERSITE: '1',
        };
        if (qgisExecutable) env.GEOSPACE_QGIS_EXECUTABLE = qgisExecutable;
        for (const key of ['PYTHONHOME', 'PYTHONPATH', 'GDAL_DATA', 'GDAL_DRIVER_PATH', 'PROJ_LIB', 'PROJ_DATA']) {
          delete env[key];
        }
        try {
          child = spawn(
            selectedPython,
            ['-X', 'utf8', '-B', '-s', '-m', 'app.managed_service', '--port', String(port), '--state-dir', directory, '--instance', instance],
            {
              cwd: backendDir,
              env,
              windowsHide: true,
              stdio: ['pipe', 'ignore', logHandle.fd],
            }
          );
        } finally {
          await logHandle.close();
        }
        let spawnError = null;
        child.stdin?.on('error', () => {});
        child.once('error', err => {
          spawnError = err;
        });
        closed = new Promise(accept => {
          child.once('close', (code, sig) => {
            if (state === 'ready') {
              state = 'failed';
              message = `GIS backend exited unexpectedly (code=${code}, signal=${sig}). See ${logPath}`;
            }
            accept();
          });
        });

        const owned = child;
        const deadline = Date.now() + startupTimeout;
        while (Date.now() < deadline) {
          controller.signal.throwIfAborted();
          if (spawnError || owned.exitCode !== null || owned.signalCode !== null) {
            throw new Error(
              `GeoSpace backend failed to start (${spawnError?.message || `exit ${owned.exitCode ?? owned.signalCode}`}). ` +
              `Check ${logPath} or ensure another instance is not locking ${directory}.`
            );
          }
          try {
            const response = await fetch(`${origin}/v1/system/status`, {
              signal: AbortSignal.any([controller.signal, AbortSignal.timeout(Math.max(1, Math.min(1500, deadline - Date.now())))]),
              redirect: 'error',
            });
            if (response.ok) {
              const status = await response.json();
              if (status.service !== 'geospace-gis' || status.runtime?.instance_id !== instance || status.runtime?.pid !== owned.pid) {
                throw new Error('GeoSpace backend identity mismatch during startup.');
              }
              if (status.ready) {
                state = 'ready';
                message = 'GeoSpace GIS backend ready (source-venv).';
                return;
              }
            }
            if (!response.ok) await response.body?.cancel();
          } catch (err) {
            if (err.message.includes('GeoSpace backend')) throw err;
          }
          await Promise.race([closed, delay(Math.min(150, Math.max(0, deadline - Date.now())))]);
        }
        throw new Error(`Timed out waiting for GeoSpace backend startup after ${startupTimeout}ms. See ${logPath}`);
      } catch (err) {
        const reason = err.name === 'AbortError' ? 'GeoSpace backend startup cancelled.' : err.message;
        await stop();
        state = 'failed';
        message = reason;
        throw new Error(reason);
      }
    })();
    boot.catch(() => {});
    return boot;
  }

  return {
    origin,
    info,
    start,
    stop,
    async ready(signal) {
      signal?.throwIfAborted();
      await start();
      signal?.throwIfAborted();
    },
  };
}

/**
 * Create a lazy-initialized connection to GeoSpace backend (external URL, bundled runtime, or repo .venv).
 */
export async function createGeospaceConnection(options = {}) {
  const backendUrl = options.backendUrl || process.env.GEOSPACE_BACKEND_URL || '';
  const stateDir = resolve(options.stateDir || process.env.GEOSPACE_STATE_DIR || join(homedir(), '.geospace', 'state'));
  const explicitRuntimeRoot = options.runtimeRoot || process.env.GEOSPACE_RUNTIME_ROOT || undefined;
  const qgisExecutable = options.qgisExecutable || process.env.GEOSPACE_QGIS_EXECUTABLE || undefined;
  const pythonPath = options.python || process.env.GEOSPACE_PYTHON || undefined;
  const startupTimeout = options.startupTimeout ?? 45000;

  let mode;
  let origin;
  let runtime = null;

  if (options.webUrl && options.backendUrl) throw new Error('Choose --web-url or --backend-url');
  const web = options.webUrl && backendOrigin(options.webUrl);
  if (web) {
    mode = 'web';
  } else if (backendUrl) {
    mode = 'external';
    origin = backendOrigin(backendUrl);
  } else {
    const candidateRuntimeRoot = await resolveRuntimeRoot(explicitRuntimeRoot);
    const hasBundled = await fileExists(join(candidateRuntimeRoot, 'manifest.json'));
    if (hasBundled || explicitRuntimeRoot) {
      mode = 'bundled';
      runtime = await createManagedRuntime({
        dataDirectory: stateDir,
        qgisExecutable,
        runtimeRoot: explicitRuntimeRoot || candidateRuntimeRoot,
        startupTimeout,
      });
      origin = runtime.origin;
    } else {
      mode = 'source-venv';
      runtime = await createSourceVenvRuntime({
        dataDirectory: stateDir,
        pythonPath,
        qgisExecutable,
        startupTimeout,
      });
      origin = runtime.origin;
    }
  }

  const ensureReady = async signal => {
    if (runtime) await runtime.ready(signal);
    if (web) {
      const timeout = AbortSignal.timeout(6000);
      try {
        const response = await fetch(web + '/api/geospace/status', {
          signal: signal ? AbortSignal.any([signal, timeout]) : timeout, redirect: 'error',
        });
        if (!response.ok) throw new Error('HTTP ' + response.status);
        const status = await response.json();
        if (status.state !== 'ready' || status.service?.service !== 'geospace-gis' ||
            !status.service.ready || !status.backend_origin) throw new Error('GIS service is not ready');
        origin = backendOrigin(status.backend_origin);
        return origin;
      } catch (err) {
        signal?.throwIfAborted();
        throw new Error('GeoSpace Web ' + web + ' unavailable. Start the Web app and retry. ' + err.message);
      }
    }
    return origin;
  };

  // Rediscover before dispatch. Never replay a write after a transport failure.
  const dispatch = method => async (input, signal) => clientFor(await ensureReady(signal))[method](input, signal);
  const api = web ? {
    get origin() { return origin; },
    reply: dispatch('reply'), data: dispatch('data'), stream: dispatch('stream'), prepare: ensureReady,
  } : clientFor(origin, {
    beforeCall: runtime ? (_call, signal) => ensureReady(signal) : undefined,
  });

  async function rawFetch(path, init = {}) {
    if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//') || path.includes('..') || path.includes('\\')) {
      throw new Error('Invalid raw GIS service path');
    }
    const target = await ensureReady(init.signal);
    return fetch(`${target}${path}`, {
      ...init,
      redirect: 'error',
    });
  }

  function info() {
    if (runtime) return runtime.info();
    return {
      mode,
      state: 'configured',
      origin,
      data_directory: null,
    };
  }

  async function close() {
    if (runtime) await runtime.stop();
  }

  return {
    mode,
    get origin() { return origin ?? web; },
    stateDir,
    api,
    rawFetch,
    ensureReady,
    info,
    close,
  };
}

function isInsideRoot(target, root) {
  const rel = relative(root, target);
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

/**
 * Validate and resolve a local filesystem path against optional allowed workspace roots.
 */
export async function resolveLocalPath(rawPath, { allowedRoots = [], mustExist = false } = {}) {
  if (typeof rawPath !== 'string' || !rawPath.trim() || rawPath.includes('\0')) {
    throw new Error('file path must be a non-empty string without NUL characters');
  }
  const resolved = resolve(rawPath.trim());
  const roots = (allowedRoots || []).filter(Boolean).map(r => resolve(r));

  if (mustExist && !(await fileExists(resolved))) {
    throw new Error(`File not found: ${resolved}`);
  }

  if (roots.length > 0) {
    const resolvedRoots = await Promise.all(
      roots.map(async r => ((await fileExists(r)) ? realpath(r) : r))
    );
    let checkTarget = resolved;
    if (await fileExists(resolved)) {
      checkTarget = await realpath(resolved);
    } else {
      let probe = dirname(resolved);
      while (!(await fileExists(probe)) && probe !== dirname(probe)) {
        probe = dirname(probe);
      }
      if (await fileExists(probe)) {
        const realProbe = await realpath(probe);
        checkTarget = join(realProbe, relative(probe, resolved));
      }
    }
    if (!resolvedRoots.some(root => isInsideRoot(checkTarget, root))) {
      throw new Error(`Path "${resolved}" is outside allowed workspace roots (${roots.join(', ')})`);
    }
  }

  return resolved;
}

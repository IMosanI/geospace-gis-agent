import { mkdir } from 'node:fs/promises';
import { createServer } from 'node:net';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { dirname } from 'node:path';

async function freeLoopbackPort() {
  const srv = createServer();
  await new Promise((resolveDone, reject) => {
    srv.once('error', reject);
    srv.listen(0, '127.0.0.1', resolveDone);
  });
  const port = srv.address().port;
  await new Promise((resolveDone, reject) => {
    srv.close((err) => (err ? reject(err) : resolveDone()));
  });
  return port;
}

const delay = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * Start the repository Python GIS backend in developer mode via app.managed_service.
 * Inherits stdin pipe lifetime so the Python server exits cleanly if Electron stops or crashes.
 */
export async function startDevPythonBackend({
  python,
  backendDir,
  dataDir,
  qgisExecutable,
  startupTimeout = 30000,
}) {
  await mkdir(dataDir, { recursive: true });
  const port = await freeLoopbackPort();
  const origin = `http://127.0.0.1:${port}`;
  const instanceId = randomUUID();
  const env = {
    ...process.env,
    PYTHONPATH: backendDir,
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONUNBUFFERED: '1',
  };
  if (qgisExecutable) {
    env.GEOSPACE_QGIS_EXECUTABLE = qgisExecutable;
  }

  let logTail = '';
  const appendLog = (chunk) => {
    logTail = (logTail + chunk.toString('utf8')).slice(-4096);
  };

  const child = spawn(
    python,
    [
      '-X',
      'utf8',
      '-B',
      '-m',
      'app.managed_service',
      '--port',
      String(port),
      '--state-dir',
      dataDir,
      '--instance',
      instanceId,
    ],
    {
      cwd: dirname(backendDir),
      env,
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'pipe'],
    },
  );

  child.stdout?.on('data', appendLog);
  child.stderr?.on('data', appendLog);
  child.stdin?.on('error', () => {});

  let spawnError = null;
  child.once('error', (err) => {
    spawnError = err;
  });

  const exited = new Promise((resolveExit) => {
    child.once('exit', () => resolveExit());
  });

  let stopping = null;
  async function stop() {
    if (stopping) return stopping;
    stopping = (async () => {
      try {
        child.stdin?.end('stop\n');
      } catch {
        // ignore closed stdin
      }
      const timer = setTimeout(() => {
        if (child.exitCode === null && child.signalCode === null) {
          child.kill('SIGTERM');
        }
      }, 4000);
      const hardTimer = setTimeout(() => {
        if (child.exitCode === null && child.signalCode === null) {
          child.kill('SIGKILL');
        }
      }, 9000);
      try {
        await exited;
      } finally {
        clearTimeout(timer);
        clearTimeout(hardTimer);
      }
    })();
    return stopping;
  }

  const deadline = Date.now() + startupTimeout;
  while (Date.now() < deadline) {
    if (spawnError) {
      await stop();
      throw new Error(`无法启动开发期 Python GIS 服务: ${spawnError.message}`);
    }
    if (child.exitCode !== null || child.signalCode !== null) {
      await stop();
      throw new Error(`开发期 Python GIS 服务提前退出 (${child.exitCode ?? child.signalCode})。\n${logTail}`);
    }
    try {
      const response = await fetch(`${origin}/v1/system/status`, {
        signal: AbortSignal.timeout(1500),
        redirect: 'error',
      });
      if (response.ok) {
        const status = await response.json();
        if (status.service === 'geospace-gis' && status.runtime?.instance_id === instanceId) {
          return { origin, port, instanceId, stop };
        }
      }
      await response.body?.cancel();
    } catch {
      // Wait for uvicorn bind
    }
    await delay(150);
  }

  await stop();
  throw new Error(`开发期 Python GIS 服务启动超时 (${startupTimeout} ms)。\n${logTail}`);
}

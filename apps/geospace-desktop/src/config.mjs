import { access } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';

/**
 * Resolve runtime, web bundle, and developer backend configuration for Electron.
 * Kept pure (no electron import) so configuration & security rules test headlessly.
 */
export function resolveDesktopConfig({
  isPackaged = false,
  appRoot = resolve(import.meta.dirname, '..'),
  resourcesPath = '',
  repoRoot = resolve(appRoot, '../..'),
  env = process.env,
  home = homedir(),
  platform = process.platform,
  arch = process.arch,
} = {}) {
  const devUrlRaw = (env.GEOSPACE_DEV_URL || '').trim();
  let devUrl = null;
  if (devUrlRaw) {
    let parsed;
    try {
      parsed = new URL(devUrlRaw);
    } catch {
      throw new Error('GEOSPACE_DEV_URL 必须为有效 URL');
    }
    if (!['http:', 'https:'].includes(parsed.protocol)) {
      throw new Error('GEOSPACE_DEV_URL 仅支持 http/https 协议');
    }
    devUrl = parsed.toString();
  }

  const homeDir = resolve(env.GEOSPACE_HOME || join(home, '.geospace', 'standalone'));
  const host = (env.GEOSPACE_HOST || '127.0.0.1').trim() || '127.0.0.1';
  const portRaw = env.GEOSPACE_PORT;
  let port = 0;
  if (portRaw !== undefined && String(portRaw).trim() !== '') {
    const parsedPort = Number(portRaw);
    if (!Number.isInteger(parsedPort) || parsedPort < 0 || parsedPort > 65535) {
      throw new Error('GEOSPACE_PORT 必须为 0-65535 的整数');
    }
    port = parsedPort;
  }

  const accessToken = env.GEOSPACE_ACCESS_TOKEN ? String(env.GEOSPACE_ACCESS_TOKEN).trim() || null : null;
  const backendUrl = env.GEOSPACE_BACKEND_URL ? String(env.GEOSPACE_BACKEND_URL).trim() || null : null;
  const qgisExecutable = env.GEOSPACE_QGIS_EXECUTABLE ? String(env.GEOSPACE_QGIS_EXECUTABLE).trim() || undefined : undefined;
  const modelConfigPath = env.GEOSPACE_MODEL_CONFIG ? resolve(env.GEOSPACE_MODEL_CONFIG) : undefined;

  const webAppRoot = isPackaged
    ? resolve(resourcesPath, 'web-app')
    : resolve(appRoot, '../geospace-web');
  const webServerEntry = join(webAppRoot, 'dist', 'server.mjs');
  const publicRoot = join(webAppRoot, 'dist', 'public');

  const platformTag = `${platform}-${arch}`;
  const runtimeCandidates = [
    env.GEOSPACE_RUNTIME_ROOT ? resolve(env.GEOSPACE_RUNTIME_ROOT) : null,
    isPackaged && resourcesPath ? join(resourcesPath, 'runtimes', platformTag) : null,
    join(home, '.geospace', 'runtimes', platformTag),
    !isPackaged ? join(repoRoot, 'plugins', 'dsh-geospace', 'dist', 'runtime', platformTag) : null,
  ].filter(Boolean);

  return {
    isPackaged,
    appRoot: resolve(appRoot),
    repoRoot: resolve(repoRoot),
    platformTag,
    devUrl,
    homeDir,
    host,
    port,
    accessToken,
    backendUrl,
    qgisExecutable,
    modelConfigPath,
    webAppRoot,
    webServerEntry,
    publicRoot,
    runtimeCandidates,
  };
}

export async function pickExistingRuntime(candidates) {
  for (const candidate of candidates || []) {
    try {
      await access(join(candidate, 'manifest.json'));
      return candidate;
    } catch {
      // Try next runtime candidate
    }
  }
  return null;
}

export function detectDevBackend(repoRoot, platform = process.platform) {
  const python = join(
    resolve(repoRoot),
    '.venv',
    platform === 'win32' ? 'Scripts' : 'bin',
    platform === 'win32' ? 'python.exe' : 'python',
  );
  const backendDir = join(resolve(repoRoot), 'backend');
  const entryFile = join(backendDir, 'app', 'main.py');
  if (existsSync(python) && existsSync(entryFile)) {
    return { python, backendDir };
  }
  return null;
}

export function isAllowedExternalUrl(rawUrl) {
  try {
    const parsed = new URL(String(rawUrl || ''));
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

export function isAllowedWindowUrl(rawUrl, appOrigin) {
  const text = String(rawUrl || '');
  if (text.startsWith('data:text/html')) return true;
  if (!appOrigin) return false;
  try {
    return new URL(text).origin === new URL(appOrigin).origin;
  } catch {
    return false;
  }
}

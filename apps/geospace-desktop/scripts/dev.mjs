import { access } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { spawn } from 'node:child_process';

const require = createRequire(import.meta.url);
const desktopRoot = resolve(import.meta.dirname, '..');
const webRoot = resolve(desktopRoot, '../geospace-web');
const rebuild = process.argv.includes('--rebuild');
const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';

async function needsBuild() {
  if (rebuild) return true;
  try {
    await access(join(webRoot, 'dist', 'server.mjs'));
    await access(join(webRoot, 'dist', 'public', 'app.js'));
    return false;
  } catch {
    return true;
  }
}

function runSyncLike(cmd, args, cwd) {
  return new Promise((resolveDone, reject) => {
    const child = spawn(cmd, args, {
      cwd,
      stdio: 'inherit',
      shell: process.platform === 'win32',
      windowsHide: false,
    });
    child.once('error', reject);
    child.once('exit', (code) => {
      if (code === 0) resolveDone();
      else reject(new Error(`${cmd} ${args.join(' ')} exited with code ${code}`));
    });
  });
}

if (await needsBuild()) {
  console.log('[geospace-desktop] Building apps/geospace-web bundle...');
  await runSyncLike(npmCmd, ['run', 'build'], webRoot);
}

const electronExecutable = require('electron');
const passArgs = process.argv.slice(2).filter((arg) => arg !== '--rebuild');
const child = spawn(electronExecutable, [desktopRoot, ...passArgs], {
  cwd: desktopRoot,
  stdio: 'inherit',
  env: { ...process.env },
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    if (child.exitCode === null && child.signalCode === null) {
      child.kill(signal);
    }
  });
}

child.once('exit', (code, signal) => {
  if (signal) process.exit(1);
  process.exit(code ?? 0);
});

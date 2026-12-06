import { access, cp, mkdir, rm, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { spawn } from 'node:child_process';

const desktopRoot = resolve(import.meta.dirname, '..');
const webRoot = resolve(desktopRoot, '../geospace-web');
const stageRoot = join(desktopRoot, 'stage');
const stageWeb = join(stageRoot, 'web-app');
const stageRuntimes = join(stageRoot, 'runtimes');
const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';

function parseRuntimeArg(argv) {
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--runtime' && argv[i + 1]) return resolve(argv[i + 1]);
    if (argv[i].startsWith('--runtime=')) return resolve(argv[i].slice('--runtime='.length));
  }
  return process.env.GEOSPACE_STAGE_RUNTIME ? resolve(process.env.GEOSPACE_STAGE_RUNTIME) : null;
}

function runCommand(cmd, args, cwd) {
  return new Promise((resolveDone, reject) => {
    const child = spawn(cmd, args, {
      cwd,
      stdio: 'inherit',
      shell: process.platform === 'win32',
      windowsHide: true,
    });
    child.once('error', reject);
    child.once('exit', (code) => {
      if (code === 0) resolveDone();
      else reject(new Error(`${cmd} ${args.join(' ')} exited with code ${code}`));
    });
  });
}

await runCommand(npmCmd, ['run', 'build'], webRoot);

await rm(stageRoot, { recursive: true, force: true });
await mkdir(stageWeb, { recursive: true });
await mkdir(stageRuntimes, { recursive: true });

for (const name of ['dist', 'package.json', 'package-lock.json', 'model.example.json', 'THIRD_PARTY_NOTICES.md']) {
  try {
    await access(join(webRoot, name));
    await cp(join(webRoot, name), join(stageWeb, name), { recursive: true });
  } catch {
    if (['dist', 'package.json', 'package-lock.json'].includes(name)) {
      throw new Error(`Required web build artifact missing: ${name}`);
    }
  }
}

console.log('[geospace-desktop] Installing production dependencies into stage/web-app...');
try {
  await runCommand(npmCmd, ['ci', '--omit=dev', '--offline', '--ignore-scripts', '--no-audit', '--no-fund'], stageWeb);
} catch {
  await runCommand(npmCmd, ['ci', '--omit=dev', '--ignore-scripts', '--no-audit', '--no-fund'], stageWeb);
}

const explicitRuntime = parseRuntimeArg(process.argv.slice(2));
if (explicitRuntime) {
  const manifest = JSON.parse(await (await import('node:fs/promises')).readFile(join(explicitRuntime, 'manifest.json'), 'utf8'));
  const targetDir = join(stageRuntimes, manifest.platform);
  console.log(`[geospace-desktop] Staging GIS runtime (${manifest.platform}) from ${explicitRuntime}...`);
  await cp(explicitRuntime, targetDir, { recursive: true });
} else {
  await writeFile(join(stageRuntimes, '.keep'), 'Optional platform runtimes (<platform>-<arch>/manifest.json) live here when bundled.\n');
}

console.log('[geospace-desktop] Staged web-app and runtimes cleanly under stage/');

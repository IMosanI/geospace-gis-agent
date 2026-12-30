import { existsSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import {
  app,
  BrowserWindow,
  Menu,
  clipboard,
  dialog,
  ipcMain,
  nativeTheme,
  shell,
} from 'electron';
import {
  detectDevBackend,
  isAllowedExternalUrl,
  isAllowedWindowUrl,
  normalizeThemeSource,
  pickExistingRuntime,
  readDesktopThemeSource,
  resolveDesktopConfig,
  themeBackgroundColor,
  writeDesktopThemeSource,
} from './config.mjs';
import { startDevPythonBackend } from './dev-backend.mjs';
import { shapeSiblings } from './shapefile.mjs';

const appRoot = resolve(import.meta.dirname, '..');
const preloadPath = join(import.meta.dirname, 'preload.cjs');
const iconPath = join(appRoot, 'assets', 'icon.png');
const desktopPkg = JSON.parse(readFileSync(join(appRoot, 'package.json'), 'utf8'));

if (!app.requestSingleInstanceLock()) {
  app.quit();
  process.exit(0);
}

let mainWindow = null;
let webApp = null;
let devBackend = null;
let targetOrigin = null;
let currentConfig = null;
let currentThemeSource = 'system';
let currentTheme = 'dark';
let shuttingDown = false;
let cleanedUp = false;

function resolveEffectiveTheme(source) {
  if (source === 'light' || source === 'dark') return source;
  return nativeTheme.shouldUseDarkColors ? 'dark' : 'light';
}

function applyDesktopTheme(
  sourceInput,
  { persist = true, notifyRenderers = false, rebuildMenu = true } = {},
) {
  const normalized = normalizeThemeSource(sourceInput);
  if (!normalized) return { theme: currentTheme, source: currentThemeSource };
  currentThemeSource = normalized;
  nativeTheme.themeSource = normalized;
  currentTheme = resolveEffectiveTheme(normalized);
  if (persist && currentConfig?.homeDir) {
    try {
      writeDesktopThemeSource(currentConfig.homeDir, currentThemeSource);
    } catch (err) {
      console.warn('[geospace-desktop] Failed to persist theme preference:', err);
    }
  }
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed()) {
      win.setBackgroundColor(themeBackgroundColor(currentTheme));
    }
  }
  if (rebuildMenu) {
    buildAppMenu();
  }
  if (notifyRenderers) {
    for (const win of BrowserWindow.getAllWindows()) {
      if (!win.isDestroyed()) {
        win.webContents.send('geospace:theme-changed', {
          theme: currentTheme,
          source: currentThemeSource,
        });
      }
    }
  }
  return { theme: currentTheme, source: currentThemeSource };
}

function escapeHtml(text) {
  return String(text || '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function splashDataUrl(theme = currentTheme) {
  const isLight = theme === 'light';
  const bg = isLight ? '#ffffff' : '#0f131a';
  const fg = isLight ? '#0f172a' : '#e2e8f0';
  const ringBorder = isLight ? '#e2e8f0' : '#1e293b';
  const accent = isLight ? '#0284c7' : '#38bdf8';
  const muted = isLight ? '#475569' : '#94a3b8';
  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><style>
    html,body{margin:0;height:100%;background:${bg};color:${fg};font-family:system-ui,-apple-system,sans-serif;display:grid;place-items:center}
    .box{display:grid;justify-items:center;gap:14px;text-align:center}
    .ring{width:46px;height:46px;border-radius:50%;border:3px solid ${ringBorder};border-top-color:${accent};animation:spin .9s linear infinite}
    @keyframes spin{to{transform:rotate(360deg)}}
    h1{margin:0;font-size:18px;font-weight:600;letter-spacing:.3px}
    p{margin:0;font-size:13px;color:${muted}}
  </style></head><body><div class="box"><div class="ring"></div><h1>GeoSpace GIS 工作台</h1><p>正在初始化本地空间分析内核与工作台…</p></div></body></html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

function errorDataUrl(message, theme = currentTheme) {
  const isLight = theme === 'light';
  const bg = isLight ? '#ffffff' : '#0f131a';
  const fg = isLight ? '#0f172a' : '#e2e8f0';
  const cardBg = isLight ? '#f8fafc' : '#171e2b';
  const cardBorder = isLight ? '#cbd5e1' : '#2b3547';
  const heading = isLight ? '#dc2626' : '#f87171';
  const preBg = isLight ? '#f1f5f9' : '#0b0f16';
  const preBorder = isLight ? '#cbd5e1' : '#253042';
  const preFg = isLight ? '#1e293b' : '#cbd5e1';
  const muted = isLight ? '#475569' : '#94a3b8';
  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><style>
    html,body{margin:0;height:100%;background:${bg};color:${fg};font-family:system-ui,-apple-system,sans-serif;display:grid;place-items:center;padding:24px;box-sizing:border-box}
    main{max-width:660px;width:100%;background:${cardBg};border:1px solid ${cardBorder};border-radius:12px;padding:24px}
    h1{margin:0 0 10px;font-size:18px;color:${heading}}
    pre{margin:12px 0 0;padding:12px;background:${preBg};border:1px solid ${preBorder};border-radius:8px;white-space:pre-wrap;word-break:break-word;font-size:12px;color:${preFg};max-height:280px;overflow:auto}
    p{margin:0;font-size:13px;color:${muted};line-height:1.6}
  </style></head><body><main><h1>GeoSpace 桌面端启动失败</h1><p>请检查终端日志、Web 打包产物或本地 GIS 运行时路径。</p><pre>${escapeHtml(message)}</pre></main></body></html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

function attachSecurityHandlers(win) {
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (targetOrigin && isAllowedWindowUrl(url, targetOrigin) && !url.startsWith('data:')) {
      return {
        action: 'allow',
        overrideBrowserWindowOptions: {
          width: 1120,
          height: 760,
          backgroundColor: themeBackgroundColor(currentTheme),
          icon: existsSync(iconPath) ? iconPath : undefined,
          webPreferences: {
            preload: preloadPath,
            contextIsolation: true,
            nodeIntegration: false,
            sandbox: true,
            webSecurity: true,
          },
        },
      };
    }
    if (isAllowedExternalUrl(url)) {
      void shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  win.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedWindowUrl(url, targetOrigin)) {
      event.preventDefault();
      if (isAllowedExternalUrl(url)) {
        void shell.openExternal(url);
      }
    }
  });
}

function createWindow(urlToLoad) {
  const win = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 960,
    minHeight: 620,
    title: 'GeoSpace GIS',
    backgroundColor: themeBackgroundColor(currentTheme),
    icon: existsSync(iconPath) ? iconPath : undefined,
    show: false,
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      spellcheck: false,
    },
  });

  attachSecurityHandlers(win);
  win.once('ready-to-show', () => {
    win.show();
  });
  void win.loadURL(urlToLoad);
  return win;
}

function buildAppMenu() {
  const openUrlInWindow = (url) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      void mainWindow.loadURL(url);
    } else if (url) {
      mainWindow = createWindow(url);
    }
  };

  const template = [
    {
      label: '文件',
      submenu: [
        {
          label: '新建工作台窗口',
          accelerator: 'CmdOrCtrl+Shift+N',
          click: () => {
            if (targetOrigin) createWindow(targetOrigin);
          },
        },
        {
          label: '打开数据与配置目录',
          click: () => {
            if (currentConfig?.homeDir) void shell.openPath(currentConfig.homeDir);
          },
        },
        { type: 'separator' },
        { role: 'quit', label: '退出 GeoSpace' },
      ],
    },
    {
      label: '编辑',
      submenu: [
        { role: 'undo', label: '撤销' },
        { role: 'redo', label: '重做' },
        { type: 'separator' },
        { role: 'cut', label: '剪切' },
        { role: 'copy', label: '复制' },
        { role: 'paste', label: '粘贴' },
        { role: 'selectAll', label: '全选' },
      ],
    },
    {
      label: '视图',
      submenu: [
        {
          label: '回到工作台首页',
          click: () => {
            if (targetOrigin) openUrlInWindow(targetOrigin);
          },
        },
        { role: 'reload', label: '刷新页面' },
        { role: 'forceReload', label: '强制刷新' },
        { type: 'separator' },
        { role: 'resetZoom', label: '重置缩放' },
        { role: 'zoomIn', label: '放大视图' },
        { role: 'zoomOut', label: '缩小视图' },
        { type: 'separator' },
        {
          label: '界面主题',
          submenu: [
            {
              label: '浅色模式',
              type: 'radio',
              checked: currentThemeSource === 'light',
              click: () => {
                applyDesktopTheme('light', { persist: true, notifyRenderers: true });
              },
            },
            {
              label: '暗色模式',
              type: 'radio',
              checked: currentThemeSource === 'dark',
              click: () => {
                applyDesktopTheme('dark', { persist: true, notifyRenderers: true });
              },
            },
            {
              label: '跟随系统',
              type: 'radio',
              checked: currentThemeSource === 'system',
              click: () => {
                applyDesktopTheme('system', { persist: true, notifyRenderers: true });
              },
            },
            { type: 'separator' },
            {
              label: '切换浅色 / 暗色',
              accelerator: 'CmdOrCtrl+Shift+L',
              click: () => {
                applyDesktopTheme(currentTheme === 'light' ? 'dark' : 'light', {
                  persist: true,
                  notifyRenderers: true,
                });
              },
            },
          ],
        },
        { type: 'separator' },
        { role: 'toggleDevTools', label: '切换开发者工具' },
        { role: 'togglefullscreen', label: '全屏切换' },
      ],
    },
    {
      label: '窗口与连接',
      submenu: [
        {
          label: '在系统浏览器中打开',
          enabled: Boolean(targetOrigin),
          click: () => {
            if (targetOrigin && isAllowedExternalUrl(targetOrigin)) {
              void shell.openExternal(targetOrigin);
            }
          },
        },
        {
          label: '复制本机服务地址',
          enabled: Boolean(targetOrigin),
          click: () => {
            if (targetOrigin) clipboard.writeText(targetOrigin);
          },
        },
        { type: 'separator' },
        { role: 'minimize', label: '最小化' },
        { role: 'close', label: '关闭窗口' },
      ],
    },
    {
      label: '帮助',
      submenu: [
        {
          label: '关于 GeoSpace Desktop',
          click: () => {
            void dialog.showMessageBox(mainWindow ?? undefined, {
              type: 'info',
              title: '关于 GeoSpace',
              message: `GeoSpace GIS Desktop v${desktopPkg.version}`,
              detail: [
                `Electron: ${process.versions.electron}`,
                `Node.js: ${process.versions.node}`,
                `Chromium: ${process.versions.chrome}`,
                `数据目录: ${currentConfig?.homeDir || ''}`,
                `本地服务: ${targetOrigin || '未启动'}`,
              ].join('\n'),
            });
          },
        },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

async function bootBackendAndWeb(config) {
  if (config.devUrl) {
    targetOrigin = config.devUrl;
    return config.devUrl;
  }

  if (!existsSync(config.webServerEntry)) {
    throw new Error(
      `未找到独立 Web 服务构建产物：${config.webServerEntry}\n` +
        '请先在仓库运行: npm run dev:rebuild --prefix apps/geospace-desktop',
    );
  }

  let effectiveBackendUrl = config.backendUrl;
  let chosenRuntimeRoot = null;

  if (!effectiveBackendUrl) {
    chosenRuntimeRoot = await pickExistingRuntime(config.runtimeCandidates);
    if (!chosenRuntimeRoot && !config.isPackaged) {
      const devPy = detectDevBackend(config.repoRoot);
      if (devPy) {
        devBackend = await startDevPythonBackend({
          ...devPy,
          dataDir: join(config.homeDir, 'gis-data'),
          qgisExecutable: config.qgisExecutable,
        });
        effectiveBackendUrl = devBackend.origin;
      }
    }
  }

  const { startApp } = await import(pathToFileURL(config.webServerEntry).href);
  webApp = await startApp({
    port: config.port,
    host: config.host,
    accessToken: config.accessToken,
    home: config.homeDir,
    runtimeRoot: chosenRuntimeRoot || config.runtimeCandidates[0],
    backendUrl: effectiveBackendUrl || undefined,
    publicRoot: config.publicRoot,
    qgisExecutable: config.qgisExecutable,
    modelConfigPath: config.modelConfigPath,
  });

  targetOrigin = webApp.origin;
  return webApp.origin;
}

async function cleanup() {
  if (cleanedUp) return;
  cleanedUp = true;
  await Promise.allSettled([
    webApp ? webApp.close() : Promise.resolve(),
    devBackend ? devBackend.stop() : Promise.resolve(),
  ]);
}

app.on('second-instance', () => {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.focus();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0 && targetOrigin) {
    mainWindow = createWindow(targetOrigin);
  }
});

app.on('before-quit', (event) => {
  if (cleanedUp || shuttingDown) return;
  shuttingDown = true;
  event.preventDefault();
  void cleanup().finally(() => {
    app.exit(0);
  });
});

ipcMain.handle('geospace:shape-siblings', async (event, path) => {
  if (!targetOrigin || event.senderFrame !== event.sender.mainFrame ||
      new URL(event.senderFrame.url).origin !== new URL(targetOrigin).origin) return [];
  return shapeSiblings(path);
});

ipcMain.handle('geospace:open-external', async (_event, url) => {
  if (!isAllowedExternalUrl(url)) return false;
  await shell.openExternal(url);
  return true;
});

ipcMain.handle('geospace:desktop-info', () => ({
  version: desktopPkg.version,
  isPackaged: app.isPackaged,
  origin: targetOrigin,
  homeDir: currentConfig?.homeDir || null,
  devBackendOrigin: devBackend?.origin || null,
  theme: currentTheme,
  themeSource: currentThemeSource,
}));

ipcMain.on('geospace:get-theme-sync', (event) => {
  event.returnValue = currentTheme;
});

ipcMain.handle('geospace:get-theme-source', () => ({
  theme: currentTheme,
  source: currentThemeSource,
}));

ipcMain.handle('geospace:set-theme', (_event, theme) =>
  applyDesktopTheme(theme, { persist: true, notifyRenderers: true }),
);

nativeTheme.on('updated', () => {
  if (currentThemeSource !== 'system') return;
  const next = resolveEffectiveTheme('system');
  if (next === currentTheme) return;
  currentTheme = next;
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed()) {
      win.setBackgroundColor(themeBackgroundColor(currentTheme));
      win.webContents.send('geospace:theme-changed', {
        theme: currentTheme,
        source: 'system',
      });
    }
  }
  buildAppMenu();
});

async function startDesktop() {
  currentConfig = resolveDesktopConfig({
    isPackaged: app.isPackaged,
    appRoot,
    resourcesPath: process.resourcesPath || '',
  });

  const savedSource = readDesktopThemeSource(currentConfig.homeDir);
  applyDesktopTheme(savedSource, {
    persist: false,
    notifyRenderers: false,
    rebuildMenu: false,
  });

  buildAppMenu();
  mainWindow = createWindow(splashDataUrl(currentTheme));

  try {
    const readyUrl = await bootBackendAndWeb(currentConfig);
    buildAppMenu();
    if (mainWindow && !mainWindow.isDestroyed()) {
      await mainWindow.loadURL(readyUrl);
    }
  } catch (err) {
    const msg = err instanceof Error ? err.stack || err.message : String(err);
    console.error('[geospace-desktop] Startup failed:', msg);
    if (mainWindow && !mainWindow.isDestroyed()) {
      await mainWindow.loadURL(errorDataUrl(msg, currentTheme));
      mainWindow.show();
    }
  }
}

// Register Chromium lifecycle callback synchronously; top-level await in ESM
// suspends module evaluation before Electron fires app 'ready'.
void app.whenReady().then(startDesktop).catch((err) => {
  console.error('[geospace-desktop] app.whenReady failed:', err);
  app.quit();
});

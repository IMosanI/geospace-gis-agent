const { contextBridge, ipcRenderer, webUtils } = require('electron');

contextBridge.exposeInMainWorld('geospaceDesktop', {
  isDesktop: true,
  shapeSiblings: (file) => {
    const path = webUtils.getPathForFile(file);
    return path ? ipcRenderer.invoke('geospace:shape-siblings', path) : Promise.resolve([]);
  },
  platform: process.platform,
  versions: {
    electron: process.versions.electron,
    node: process.versions.node,
    chrome: process.versions.chrome,
  },
  openExternal: (url) => ipcRenderer.invoke('geospace:open-external', url),
  getDesktopInfo: () => ipcRenderer.invoke('geospace:desktop-info'),
  getTheme: () => ipcRenderer.sendSync('geospace:get-theme-sync'),
  getThemeSource: () => ipcRenderer.invoke('geospace:get-theme-source'),
  setTheme: (theme) => ipcRenderer.invoke('geospace:set-theme', theme),
  onThemeChanged: (callback) => {
    if (typeof callback !== 'function') return () => {};
    const listener = (_event, payload) => callback(payload);
    ipcRenderer.on('geospace:theme-changed', listener);
    return () => ipcRenderer.removeListener('geospace:theme-changed', listener);
  },
});

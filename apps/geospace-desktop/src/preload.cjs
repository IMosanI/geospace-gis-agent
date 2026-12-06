const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('geospaceDesktop', {
  isDesktop: true,
  platform: process.platform,
  versions: {
    electron: process.versions.electron,
    node: process.versions.node,
    chrome: process.versions.chrome,
  },
  openExternal: (url) => ipcRenderer.invoke('geospace:open-external', url),
  getDesktopInfo: () => ipcRenderer.invoke('geospace:desktop-info'),
});

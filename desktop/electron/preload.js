const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("goldenEyeDesktop", {
  appInfo: () => ipcRenderer.invoke("app-info"),
});

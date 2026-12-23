const { app, BrowserWindow, ipcMain, shell } = require("electron");
const { spawn } = require("node:child_process");
const http = require("node:http");
const path = require("node:path");

const DEV_URL = "http://127.0.0.1:5173";
const API_PORT = Number(process.env.GOLDEN_EYE_DESKTOP_PORT || "8000");
const API_URL = `http://127.0.0.1:${API_PORT}`;
let backendProcess = null;

function backendExecutable() {
  if (!app.isPackaged) {
    return null;
  }
  return path.join(process.resourcesPath, "backend", "GoldenEye.exe");
}

function startBackend() {
  let executable;
  let args;
  let cwd;
  if (app.isPackaged) {
    executable = backendExecutable();
    args = ["--port", String(API_PORT), "--no-browser"];
    cwd = path.dirname(executable);
  } else {
    const projectRoot = path.resolve(__dirname, "..", "..");
    executable = path.join(projectRoot, ".venv", "Scripts", "python.exe");
    args = [
      "-m",
      "uvicorn",
      "backend.api.app:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(API_PORT),
    ];
    cwd = projectRoot;
  }
  backendProcess = spawn(executable, args, {
    cwd,
    windowsHide: true,
    stdio: "ignore",
  });
  backendProcess.on("exit", (code) => {
    if (!app.isQuiting && code !== 0) {
      const window = BrowserWindow.getAllWindows()[0];
      window?.webContents.send("backend-exit", code);
    }
  });
}

function waitForBackend(timeoutMs = 15000) {
  const startedAt = Date.now();
  return new Promise((resolve, reject) => {
    const probe = () => {
      const request = http.get(`${API_URL}/api/health`, (response) => {
        response.resume();
        if (response.statusCode === 200) {
          resolve();
          return;
        }
        retry();
      });
      request.on("error", retry);
    };
    const retry = () => {
      if (Date.now() - startedAt >= timeoutMs) {
        reject(new Error("GoldenEye backend did not become ready"));
        return;
      }
      setTimeout(probe, 250);
    };
    probe();
  });
}

async function createWindow() {
  const window = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 390,
    minHeight: 700,
    autoHideMenuBar: true,
    backgroundColor: "#090b0e",
    title: "GoldenEye Trading Dashboard",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, "preload.js"),
    },
  });

  window.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://127.0.0.1:") || url.startsWith("https://")) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  try {
    await waitForBackend();
    await window.loadURL(app.isPackaged ? API_URL : DEV_URL);
  } catch (error) {
    await window.loadURL(
      `data:text/html;charset=utf-8,${encodeURIComponent(
        `<main style="font-family:sans-serif;background:#090b0e;color:#f0f1f2;height:100vh;display:grid;place-items:center">
          <section><h1>GoldenEye could not start</h1><p>${error.message}</p></section>
        </main>`,
      )}`,
    );
  }
}

ipcMain.handle("app-info", () => ({
  packaged: app.isPackaged,
  apiUrl: API_URL,
}));

app.whenReady().then(async () => {
  startBackend();
  await createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      void createWindow();
    }
  });
});

app.on("before-quit", () => {
  app.isQuiting = true;
  if (backendProcess && !backendProcess.killed) {
    backendProcess.kill();
  }
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});

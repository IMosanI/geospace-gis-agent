# GeoSpace Desktop (Electron)

GeoSpace 的独立桌面客户端封装，内置 Chromium（支持 WebGL2 3D 球面、WASM 浏览器栅格运算、文件流式上传/下载）和 Node.js 运行时，直接托管 [apps/geospace-web](../geospace-web/README.md) 与本地 Python GIS 引擎。

## 开发模式启动（热迭代）

前置条件（在仓库根目录执行过一次）：
- Python 开发环境 `.venv` 与 Node 依赖（`packages/gis-core`、`apps/geospace-web`）已就绪；
- 本目录安装 Electron 开发依赖：

```bash
# 如需国内镜像加速下载 Electron 二进制，可导出：
export ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/
export ELECTRON_BUILDER_BINARIES_MIRROR=https://npmmirror.com/mirrors/electron-builder-binaries/

npm install --prefix apps/geospace-desktop
```

日常启动桌面窗口：

```bash
# 仅在产物缺失时自动构建 web-app 并拉起 Electron；自动复用本机 .venv 中的 Python GIS 服务
npm run dev --prefix apps/geospace-desktop

# 强制重建 web-app 并重启桌面窗口
npm run dev:rebuild --prefix apps/geospace-desktop
```

### 常用环境变量

- `GEOSPACE_DEV_URL=http://127.0.0.1:18780/`：挂载已有外置开发服务器，调试 UI 更快。
- `GEOSPACE_BACKEND_URL=http://127.0.0.1:8768`：连接已手动启动的 Python GIS 后端（如热重载的 uvicorn）。
- `GEOSPACE_RUNTIME_ROOT=<目录>`：显式指定解包后的 `runtimes/<platform>`（含 `manifest.json`）。
- `GEOSPACE_HOME=<目录>`：自定义数据目录（默认 `~/.geospace/standalone`）。
- `GEOSPACE_PORT=18780`：固定监听端口（默认 `0` 随机空闲端口，避免与并行开发的 Web 实例冲突）。

## 运行测试与本机 Electron 验证

```bash
# 运行纯 Node / 真实开发后端集成测试（适用于无头 WSL / CI 与桌面系统）
npm test --prefix apps/geospace-desktop

# 验证 Electron 内置 Node 运行时启动 web-app（需本机具备 Electron GUI 动态库）
npm run verify:electron --prefix apps/geospace-desktop
```

### WSL2 / Windows 跨环境注意事项

- 若 `npm install` 因 npm 11 默认策略未自动执行 `electron` 下载脚本，可运行 `node apps/geospace-desktop/node_modules/electron/install.js`（搭配 `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`）。
- `node_modules/electron` 包含对应操作系统的原生二进制：在 WSL 下安装会拉取 Linux 版 `electron`，直接从 Windows 宿主启动 `.exe` 时请在 Windows 下单独执行 `npm ci`；若直接在 WSLg 桌面环境启动 Linux 版窗口，需确保已安装系统库 `libnss3`、`libnspr4`、`libgbm1`、`libasound2t64` 与 `libgtk-3-0`。

## 打包发布（electron-builder）

```bash
# 先整理独立网页宿主与生产依赖到 stage/，再打解压目录预览包（out/）
npm run pack --prefix apps/geospace-desktop

# 可选：携带平台 GIS Runtime 一并打安装包（示例：Windows x64）
GEOSPACE_STAGE_RUNTIME=plugins/dsh-geospace/dist/runtime/win32-x64 npm run dist:win --prefix apps/geospace-desktop
```

> 默认不捆绑未传入的 GIS 运行时；未内置运行时时，桌面端会按 `~/.geospace/runtimes/<platform>` → 外部 `GEOSPACE_BACKEND_URL` →（仅源码开发期）仓库 `.venv` 顺序查找或自动启动后端，从而让安装包与 200 MB+ GIS 引擎保持解耦升级。

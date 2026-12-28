# 从源码运行与验证

以下命令从 Git 仓库根目录运行。示例使用 Linux 或 WSL 的相对路径，Windows 原生环境请将 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`。

## 先找代码

| 改动 | 所属目录 |
|---|---|
| 地图、属性表、分析表单、浏览器执行、共用网关与 Agent 工具 | [packages/gis-core](../packages/gis-core/README.md)。两个宿主通过公共入口加载共享核心。 |
| AI 原生 MCP Server 与无头 CLI | [packages/geospace-mcp](../packages/geospace-mcp/README.md)（Node.js 24+ 无第三方依赖） |
| 独立 Web 启动、会话、聊天推送 | [apps/geospace-web](../apps/geospace-web/README.md) |
| Electron 桌面外壳、打包与本地 Dev 启动 | [apps/geospace-desktop](../apps/geospace-desktop/README.md) |
| DSH 原生组件、会话和插件生命周期 | [plugins/dsh-geospace](../plugins/dsh-geospace/README.md) |
| 工程持久化、工具注册、GIS 服务、模型编译与运行 | [backend/app](../backend/app/) · [模块注册](../backend/app/builtin_modules/) · [模型构建器](../backend/app/model_builder/) |
| 数据协议和外部接入 | [协议](../protocols/README.md) · [桌面适配器](../integrations/desktop/README.md) · [Earth Engine](../integrations/earthengine/README.md) |

## 跑起独立 Web

使用 Node.js 24+ 和 Python 3.12+。推荐从仓库根目录运行一条命令：

```bash
python3 scripts/dev_web.py --setup
```

在 Windows 原生环境可用 `py -3.12 scripts/dev_web.py --setup`。脚本依次安装锁定依赖、构建独立 Web、准备 Python 虚拟环境，并启动两个只监听本机的服务。启动后会打印 Web 地址、移动工作台地址、工具数和数据目录，Ctrl+C 停止两项本次启动的服务。

- 后续启动：`python3 scripts/dev_web.py`（修改源码或升级后再带 `--setup` 重新安装并构建）。
- 只安装与构建：`python3 scripts/dev_web.py --setup-only`。
- 本地启动自检：`python3 scripts/dev_web.py --check`（检查健康状态、工具目录、Web 构建产物与 GIS 网关连接后停止，不代表全部 GIS 工具通过测试）。
- npm 默认使用官方 registry；若网络需要国内镜像，可在安装时使用 `--registry https://registry.npmmirror.com`。锁定文件使用官方地址和固定 integrity，npm 按配置选择镜像，不需要修改版本或手工改锁文件。
- Web 默认端口 18780，GIS 默认 8768。冲突时指定 `--web-port 18781 --gis-port 8769`，脚本不会关闭其他进程。数据默认保存在仓库内 .state/dev-web（不进入 Git），也可指定 `--data-dir`。不要让运行中的两个 GIS 服务共享该目录。
- 此启动入口只监听回环地址。如果要在受信任的局域网内连接手机，请使用[独立 Web 手机连接说明](../apps/geospace-web/README.md#手机连接)的显式启动方式；不要把本机单用户服务直接公开到互联网。

### 手动启动（用于开发、调试及局域网模式）

在第一个终端构建工作台、安装开发依赖并启动本地 GIS 服务。

```bash
npm ci --prefix packages/gis-core
npm ci --prefix apps/geospace-web
npm run build --prefix apps/geospace-web
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
PYTHONPATH=backend .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8768
```

另开终端，从仓库根目录启动 Web，打开终端显示的本机地址，默认端口为 18780。

```bash
GEOSPACE_BACKEND_URL=http://127.0.0.1:8768 npm run dev --prefix apps/geospace-web
```

## 按改动选择本地检查

| 影响范围 | 检查命令（从仓库根目录） |
|---|---|
| Python GIS 服务或工具 | `PYTHONPATH=backend .venv/bin/python -m pytest -q backend/tests` |
| 后端领域模型 | `PYTHONPATH=backend .venv/bin/python scripts/generate_client_contracts.py --check` |
| 共享工作台 | `npm run typecheck --prefix packages/gis-core` 和 `npm test --prefix packages/gis-core`，再验证两个宿主 |
| MCP Server 与 CLI | `npm test --prefix packages/geospace-mcp` |
| DSH 插件 | 在 `plugins/dsh-geospace` 运行 `npm ci`、`npm test`、`npm run build`、`node scripts/verify-release.mjs` |
| 独立 Web | 在 `apps/geospace-web` 运行 `npm ci`、`npm test`、`npm run build`、`node scripts/verify-release.mjs` |
| 源码一键启动 | `python3 -m unittest discover -s scripts/tests`；构建后运行 `python3 scripts/dev_web.py --check` |
| 仅文档 | 核对示例和本地链接，确认移动过的文档和图片仍可找到，运行 `git diff --check` |

## 一项改动如何留档

一个可独立验证的行为改动，通常用一次提交交付实现、必要的回归和对应指南。提交正文写明验证结果。面向用户的操作更新工作台指南，安装变化更新所属宿主 README，值得跨版本查找的变化在[主题索引](changes.md)增加一项。

只有需要长期复核的数据、兼容边界或设计取舍才单独存档。安装包、原始日志及本机验收材料保留在交付目录。Git 已记录每次提交与改动文件，旧的上传台账和进度表到归档版本为止。

## 准备 Windows x64 匹配预览双包（维护者）

预览双包与公开发行分开处理。先提交将要打包的源码（版本必须可追溯），再运行：

```bash
python3 scripts/prepare_windows_preview.py
```

脚本构建 Web、运行脱离仓库的 Web 宿主发行检查、使用锁定官方发行物和校验值组装 Windows x64 GIS 运行时，分别打包并输出精确提交、版本、平台、字节数、SHA-256 的 `windows-preview.json`，及配套 `verify_windows_preview.ps1`。可用 `--output` 指定一个新目录，`--runtime-cache` 重用已校验下载，`--registry` 配置 npm 镜像，已安装依赖和 npm 缓存可用时可指定 `--skip-deps`。默认不发布且不覆盖旧包。跨平台组装及 ZIP 检查成功不等于 Windows 原生运行通过；清洁 Windows x64 启动和重开见 [预览包试用说明](../apps/geospace-web/README.md#匹配-x64-源码预览包试用)。

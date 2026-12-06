# 从源码运行与验证

本机源码在 WSL `/home/mosan/geospace`，Windows 对应 `\\wsl.localhost\Ubuntu\home\mosan\geospace`。`E:\geospace` 保存交付包与验收资料。以下命令从 Git 仓库根目录运行。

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

使用 Node.js 24+。在第一个终端构建工作台、安装开发依赖并启动本地 GIS 服务。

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
| 仅文档 | 核对示例和本地链接，确认移动过的文档和图片仍可找到，运行 `git diff --check` |

## 一项改动如何留档

一个可独立验证的行为改动，通常用一次提交交付实现、必要的回归和对应指南。提交正文写明验证结果。面向用户的操作更新工作台指南，安装变化更新所属宿主 README，值得跨版本查找的变化在[主题索引](changes.md)增加一项。

只有需要长期复核的数据、兼容边界或设计取舍才单独存档。安装包、原始日志及本机验收材料保留在交付目录。Git 已记录每次提交与改动文件，旧的上传台账和进度表到归档版本为止。

# GeoSpace GIS Agent

**源码开发预览**。安装 Node.js 24+ 和 Python 3.12+ 后，从仓库根目录运行：

```bash
python3 scripts/dev_web.py --setup
```

Windows 可用 `py -3.12 scripts/dev_web.py --setup`。打开终端显示的本机地址（默认 `http://127.0.0.1:18780/`），新建教学工程即可在没有模型密钥和自备数据时完成一次空间分析。后续启动省略 `--setup`；安装与网络排查见[开发指南](docs/development.md)。源码压缩包不包含可直接运行的 GIS 环境。发行包步骤仅适用于已取得同批应用与运行包的用户。

GeoSpace 是在本机管理图层、编辑要素和执行空间分析的 GIS 工作台。可以直接使用独立 Web，也可以在 DSH 中打开同一套工作台。两者都能手动运行工具，也能让助手生成模型草稿，审查后再运行。

| 我想做什么 | 从这里开始 |
|---|---|
| 手机采集、USB 连接或局域网配对 | [独立 Web 连接说明](apps/geospace-web/README.md#手机连接) · [Android 客户端](apps/geospace-android/README.md) |
| 已取得发行包，安装并打开工作台 | [Electron 桌面端](apps/geospace-desktop/README.md) · [独立 Web 安装](apps/geospace-web/README.md)（Node.js 24+）或 [DSH 插件安装](plugins/dsh-geospace/README.md) |
| 让 AI 助手/CLI 原生无头调用 GeoSpace | [MCP Server 与无头 CLI](packages/geospace-mcp/README.md)（`geospace-mcp` / `geospace`） |
| 导入数据、选择要素、编辑属性、运行分析 | [工作台使用指南](docs/README.md) |
| 从 QGIS 或 ArcGIS Pro 发送图层并回载成果 | [桌面适配器](integrations/desktop/README.md) |
| 从源码运行、找模块、做本地检查 | [开发指南](docs/development.md) |
| 查一个功能何时交付、看原始验收 | [按主题查提交](docs/changes.md) · [历史文档索引](docs/archive/README.md) |

安装时，应用包和 Python GIS 运行包分别选择。运行包按**服务所在机器**的系统和架构选择，工程数据独立保存。启动后打开“工程 → GIS 服务检查”可确认服务版本和数据目录。在同一台机器上使用两个宿主时，可以让它们连接同一个已启动的 GIS 服务。

## 上传前检查

后端领域模型生成共享 TypeScript 契约。修改模型后运行 `PYTHONPATH=backend .venv/bin/python scripts/generate_client_contracts.py`。上传前按改动范围在本地核对生成结果，并执行相关类型检查、共享回归、宿主兼容与发行启动验证。GitHub 的 Project checks 和 Standalone GIS Web 保持停用。[本地检查命令](docs/development.md)

# GeoSpace GIS Agent

GeoSpace 是本机 GIS 分析工作台：在同一工程中管理图层、与助手对话、审查分析模型并执行 GIS 工具，成果与任务持久保存在独立的 Python GIS 服务中。

主入口是独立 GeoSpace Web；DSH 插件与 QGIS/ArcGIS Pro 适配器复用同一服务。AI 生成的模型先保存为草稿，由用户审查运行。

## 当前结构

| 目录 | 责任 |
|---|---|
| [apps/geospace-web](apps/geospace-web/README.md) | 独立 Web、聊天、HTTP 与 Agent 会话装配 |
| [packages/gis-core](packages/gis-core/README.md) | 共享工作台、浏览器 GIS、客户端/网关、Agent 工具及构建接口 |
| [plugins/dsh-geospace](plugins/dsh-geospace/README.md) | DSH 会话、插槽、原生对话和组件生命周期适配 |
| backend/app | 工程/资源、持久任务、GIS 引擎适配和模型调度 |
| [integrations/desktop](integrations/desktop/README.md) | QGIS/ArcGIS Pro 快照、助手入口和成果回载 |

源码位于 WSL `/home/mosan/geospace`；Windows 可通过 `\\wsl.localhost\Ubuntu\home\mosan\geospace` 访问。E 盘保留交付镜像与研究资料，源码与依赖放在 WSL ext4 文件系统。

## 使用与开发

发行包安装、模型配置与 GIS 运行包选择见[独立 Web 说明](apps/geospace-web/README.md)。应用需要 Node.js 24+，平台 GIS 运行包提供 Python 环境；工程、图层和聊天使用独立用户数据目录，应用升级保留数据。

源码开发先安装共享包，再构建所需宿主：

```bash
cd /home/mosan/geospace
npm ci --prefix packages/gis-core
npm ci --prefix apps/geospace-web
npm run build --prefix apps/geospace-web
```

可连接已有回环 GIS 服务，也可按发行说明设置 `GEOSPACE_RUNTIME_ROOT` 使用对应平台运行包。自行启动后端与开发 Web：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
PYTHONPATH=backend .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8768
```

在另一个终端进入仓库根目录：

```bash
GEOSPACE_BACKEND_URL=http://127.0.0.1:8768 npm run dev --prefix apps/geospace-web
```

默认 Web 地址为 `http://127.0.0.1:18780`。主模型配置和密钥环境变量按独立 Web 说明设置；未配置模型时可使用手动 GIS 工具。

## 引擎与接入范围

| 接入 | 范围 |
|---|---|
| 内置 Python GIS | 矢量、栅格、遥感、InSAR 成果与制图；不要求安装 QGIS |
| 浏览器执行 | 小规模、版本化契约内的矢量/栅格工具；显式工作台执行与服务回退 |
| QGIS | 可选安装引擎；固定米制缓冲与受参数契约约束的 Processing 接入 |
| ArcPy | 已许可本机 Pro 环境中的四项固定实现，见[桌面接入说明](integrations/desktop/README.md) |
| PostGIS / GeoServer | 可选外部服务；工程连接、快照/查询、WMS 与人工发布管理 |
| Earth Engine | 可选项目与本机授权；当前支持范围见[配置与边界](apps/geospace-web/README.md) |
| DSH 插件 | 复用共享核心；保留 0.2.0-rc.2 / 0.2.1-rc.2 / 0.2.1-rc.3 契约回归 |

当前应用为本机单用户服务。桌面宿主和跨平台实机范围按对应验收记录追踪，通用算法目录不等同所有算法均已验收。

插件 0.1.38 起与 Python GIS 运行包分开发行，Web 与插件默认查找用户目录 `.geospace/runtimes/平台`，也可连接同一个已有 GIS 服务。QGIS 支持检测本机安装并验证、保存 Processing 路径。

当前有 84 项注册工具、88 个工具箱入口。点核密度、道路阻力与累计成本距离见 [原始数据分析说明](docs/核密度与道路成本分析-2026-11-10.md)。CSV 坐标点导入、自然断点分级与治理单元统计见 [实操工具补齐](docs/CSV点导入与分级治理工具-2026-11-10.md)。统一栅格网格支持目标 CRS、精确范围、像元大小和面积平均；栅格计算器支持多个命名图层，QGIS 对齐支持不同源 CRS，见 [统一网格与多图层计算](docs/统一栅格网格与多图层计算-2026-11-10.md)。点线面制表与空间汇总范围见 [空间汇总说明](docs/点线制表与空间汇总-2026-11-09.md)，其余缺口见 [ArcGIS 基础分析工具对照](docs/ArcGIS基础分析工具对照与补齐-2026-11-08.md)。

## 近期改进与验证

- [Codex 内置浏览器地图实机验收与编辑工具栏修复](docs/地图实机验收与编辑工具栏修复-2026-11-15.md)。
- [多输入模型连线、标准化与加权评价、地图选择和编辑](docs/多输入模型与地图要素操作-2026-11-15.md)。
- [统一栅格网格、多图层计算与 QGIS 跨坐标系对齐](docs/统一栅格网格与多图层计算-2026-11-10.md)。
- [工具/模型引擎一致性与 Windows 任务取消](docs/引擎规则与Windows任务取消修复-2026-11-04.md)。
- [共享核心提取与双宿主回归](docs/共享核心提取与双宿主回归-2026-11-04.md)。
- [自适应刷新、聊天增量、协议类型、任务诊断与模型并行](docs/刷新推送与后续优先项-2026-11-04.md)。
- [常用操作入口、空工程引导、任务与成果面板及窄窗口布局](docs/工作台易用性改进-2026-11-05.md)。
- [插件与运行包拆分、QGIS 环境路径和首批 Web 工具扩展](docs/插件运行包拆分与QGIS接入-2026-11-06.md)。

后端领域模型生成共享 TypeScript 契约；修改模型后运行 `PYTHONPATH=backend .venv/bin/python scripts/generate_client_contracts.py`。CI 核对生成结果并执行类型检查、共享回归、宿主兼容与发行启动验证。

```bash
PYTHONPATH=backend .venv/bin/python -m pytest -q backend/tests
npm run typecheck --prefix packages/gis-core
npm test --prefix packages/gis-core
npm test --prefix apps/geospace-web
```

历史阶段进度、旧 Web 启动说明与早期限制已保存在 [README 历史归档](docs/README历史说明-2026-11-04.md)，研究计划与原始验收记录继续保留在 docs。

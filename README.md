<p align="center">
  <img src="docs/assets/geospace-showcase.svg" alt="GeoSpace GIS Agent — Local-first, reviewable AI, reproducible workflows" width="100%">
</p>

<h1 align="center">GeoSpace GIS Agent</h1>
<p align="center"><strong>用自然语言处理 GIS 工程，跨设备协作，按原始分辨率分析 DEM 和遥感影像</strong><br>Local-first GIS workbench · Full-resolution raster analysis · Reproducible AI workflows</p>
<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#核心能力">核心能力</a> ·
  <a href="#本地大栅格分析">DEM 与大栅格</a> ·
  <a href="docs/architecture.md">系统架构</a> ·
  <a href="docs/showcase.md">演示与验收</a> ·
  <a href="docs/README.md">使用指南</a>
</p>

> **开发预览 / Development preview** — 独立 Web 源码可运行，Windows x64 匹配预览包已完成交叉构建；当前不代表正式公开发行。平台与测试边界见[验收说明](docs/showcase.md#验收状态与边界)。

## 项目定位

**GeoSpace 是一套本地优先的跨平台 GIS 工作台。** 用自然语言描述工程目标，Agent 可以查找数据、核对坐标系、调用分析工具，接着把结果制成专题图并保存到工程。你可以在 Web、桌面和移动端打开同一工程，用 Codex 通过 MCP 调用 GIS 工具，也可以接入 QGIS 和 ArcGIS Pro。每一步都能回到图层、参数和任务记录中核对。

### 从一句话到一份分析结果

在工程中加入居民点、站点、道路和核对表后，可以这样描述任务。

> 按村落编号把 Excel 核对表连接到居民点。先列出重复编号和没匹配上的记录，等我确认后，再比较三个站点的 15 分钟路网覆盖范围，分别标出超时和无法到达的居民点，生成专题图。

<p align="center">
  <a href="docs/assets/geo-agent/composer-plus.png"><img src="docs/assets/geo-agent/composer-plus.png" alt="从加号菜单导入数据或引用工程资源" width="49%"></a>
  <a href="docs/evidence/2026-12-31-project-suite/README.md"><img src="docs/evidence/2026-12-31-project-suite/project.png" alt="在亮色地图工作台核对峨眉山三站联合方案" width="49%"></a>
</p>

点输入框左下角的 **＋** 导入文件，输入 `@` 引用图层或成果，用 `/` 查看命令。选择 **仅计划** 可以先看处理步骤。思考强度和上下文窗口集中在 **模型配置** 中。[查看输入示例](docs/assets/geo-agent/composer-draft.png)

[峨眉山三站联合方案实测](docs/evidence/2026-12-31-project-suite/README.md)分步验证了表格连接、路网分析和制图。按案例设定的模拟车速和接入条件，354 个居民点中有 207 个在 15 分钟内可达。[查看专题图](docs/evidence/2026-12-31-project-suite/access.png) · [查看预检与导出测试](docs/evidence/2026-12-31-workflows/README.md)

### 获取公开数据与复算研究成果

例如，输入「帮我获取赣州市的区县边界，先核对行政层级，再加入工程」。Agent 会按地名检索候选区域，预览要素和来源。加入工程后，可以把边界连接到 QGIS Processing 分区统计，比较不同年份的遥感指标，再用学术制图工作室排版。

<p align="center">
  <a href="docs/assets/geo-agent/README.md"><img src="docs/assets/geo-agent/vector-roads.png" alt="在 GeoSpace Agent 预览并导入赣州城区道路" width="49%"></a>
  <a href="docs/evidence/ganzhou-processing/README.md"><img src="docs/evidence/ganzhou-processing/studio.png" alt="已运行的赣州区县分区统计模型" width="49%"></a>
</p>

左图为赣州城区样区的公开道路数据，来源为 [© OpenStreetMap contributors · ODbL](https://www.openstreetmap.org/copyright)。右图为独立的赣州 RSEI 研究工程，使用该工程原有的县界和遥感数据。

[对话工作台演示](docs/assets/geo-agent/README.md) · [三维场景与地形分析](docs/assets/scene-3d/README.md) · [赣州区县统计与复算](docs/evidence/ganzhou-processing/README.md) · [学术图版示例](docs/evidence/ganzhou-rsei/plates/README.md)

## 核心能力

| 能力 | 关键设计 |
|---|---|
| **工程资源管理** | 管理选入工程的文件与目录副本，预览 Excel 和 CSV，核对连接字段，保存分析成果，恢复历史版本与回收站项目 |
| **GIS 数据与地图工作台** | 矢量/栅格/CSV 导入、坐标系转换、属性与几何编辑、专题表达、二维/三维、多图面对比 |
| **DEM 与大栅格** | 分片导入超过 1 GiB 的 GeoTIFF 和 BigTIFF，按原始网格计算坡度、坡向、山体阴影与 D8 汇流累积，直接复用中间成果 |
| **空间与遥感分析** | 路网通达性、水文分析、栅格采样与插值、空间统计、邻近与叠加、光谱指数、栅格对齐和阈值分类 |
| **对话与数据获取** | 用 `/vector` 获取行政区、道路、水系、建筑或 POI，按地名或地图范围预览。支持在计划模式下核对参数和数据来源 |
| **多引擎空间模型** | 在可编辑的工作流中连接本地工具与已适配的 QGIS Processing 算法，检查输入、版本与运行结果 |
| **学术制图** | 制作研究区定位图、跨期专题图和统计图表，统一图例、色阶与版面，导出 PNG、PDF 或 SVG |
| **可视化模型与无头调用** | 模型构建器的 DAG，可编辑、保存、重跑；提供原生 MCP Server 与 CLI，连接同一 GIS 服务 |
| **可复现与可追溯** | 区分普通图层/视图快照和授权输入的研究复算包；记录输入、模型/工具版本及参考统计 |
| **数据语义保护** | 保留原件、处理 CRS/NoData/波段标定，分类掩膜与连续栅格采取不同重采样策略 |
| **多宿主与扩展** | 独立 Web、DSH 插件、Electron 外壳、移动工作台；QGIS / ArcGIS Pro 桌面接入、只读活动上下文、成果监测与原生工具箱调用已审查模型（[联动预览](protocols/desktop-interop.md) · [地图范围联动](protocols/map-link.md) · [混合引擎](docs/hybrid-engine.md)）；可选云和数据库扩展 |

核心 GIS 工作台和教学示例可独立运行。自然语言对话需要配置模型，公开数据检索需要联网，QGIS 和 ArcGIS Pro 联动需要相应的桌面环境。

## 快速开始

安装 Node.js 24+ 和 Python 3.12+，克隆仓库，在根目录运行：

```bash
python3 scripts/dev_web.py --setup
```

Windows 可用：

```powershell
py -3.12 scripts/dev_web.py --setup
```

打开终端显示的本机地址（默认 `http://127.0.0.1:18780/`）。新建工程，选择**水体提取**或**点缓冲区**教学示例；系统准备合成数据并执行分析，结果可在任务与成果中查看。无需密钥、外部数据或 QGIS。后续启动省略 `--setup`；首次安装需要网络。

- [获取公开矢量数据](docs/README.md#获取公开矢量数据) · [连接 Codex 与 MCP](packages/geospace-mcp/README.md) · [桌面 GIS 联动](integrations/desktop/README.md)
- [详细开发与自检](docs/development.md)
- [已取得匹配预览包的 Windows 试用流程](apps/geospace-web/README.md#匹配-x64-源码预览包试用)

源码压缩包不包含已经安装的 GIS 环境。默认只监听本机；不要把单用户服务直接暴露到互联网。

## 从数据到可复算成果

```mermaid
flowchart LR
    A["导入 / 绑定数据"] --> B["核对 CRS、波段、有效掩膜"]
    B --> C["手动工具 / AI 生成模型"]
    C --> D["校验参数并审查"]
    D --> E["浏览器或本地 GIS 执行"]
    E --> F["地图、统计和诊断"]
    F --> G["导出 / 授权研究包"]
    G --> H["新工程复算对照"]
```

### 代表案例：鄱阳湖局部水体提取

使用真实 Sentinel-2 L2A 样区，执行 **MNDWI → Otsu → 候选水体掩膜 → 面积统计 → 复算验证**。

| 样区结果 | 实测记录 |
|---|---:|
| 影像网格 / 分辨率 | 467 × 752；80 m |
| 有效像元 | 350,203 |
| 候选水体像元 | 42,188 |
| 候选水体面积 | 270.0032 km² |
| Web / CLI / MCP 输出及研究包复算 | 同输入网格、有效掩膜及像元值一致 |

这些数据是指定样区、日期与算法口径的**软件一致性验收**，并非鄱阳湖全湖面积、遥感分类精度或独立地面真值。详见[案例方法及验证限制](docs/showcase.md#案例二真实鄱阳湖局部样区)。

可以用[模型输入检查与二值掩膜复算指南](docs/model-verification.md)重做这项实验。指南还给出了 7 月和 11 月两期样区的独立复算结果，说明如何发现图层换源、波段颠倒及网格错位，并导出带地理参考的差异栅格。

### 本地大栅格分析

> 用工程里的 DEM 计算坡度和山体阴影，按自然断点将高程分为五级。保留源网格，统计各级像元数，绘制带地形阴影的高程分级图，并导出 GeoTIFF。

通过「导入数据」添加 GeoTIFF 或 BigTIFF。网页和 MCP 可分片上传单个大于 1 GiB 的 TIFF，无需手动切图。上传时会检查磁盘空间和文件结构。工作目录附件、工程压缩包、在线数据请求与整图格式转换有各自的容量要求。

本地 DEM 派生、栅格计算、光谱指数、影像增强、分类与变化矩阵等分析直接处理原始像元。大栅格按窗口计算或用磁盘保存中间结果，可继续用于多步模型。重投影、对齐与重采样使用指定的目标网格。Jenks 和 K-Means 可以抽样确定断点或训练中心，最终逐像元分类。预览与制图使用显示网格，分析成果请直接导出 GeoTIFF。

**峨眉山市 DEM 实测**使用 3,072 × 3,584 的源网格。归一化、自然断点分类、Otsu 阈值等 11 项计算均保留了 4,316,858 个有效像元及其位置。另将同一份高程数据重复写成 13 个 Float64 波段，构造 1,145,071,840 字节的 BigTIFF 进行上传测试。导入前后 SHA-256 一致，第 13 波段归一化结果通过逐像元核验。

[大栅格导入与地形分析测试](backend/tests/test_large_rasters.py) · [分窗口与整图计算对照测试](backend/tests/test_windowed_analysis.py)

## 工程资源与 Agent 项目处理

在地图上方打开“工程资源”，或在移动 Web 的工程选择栏点“资源”。把选定文件、文件夹复制到当前工程后，可预览 Excel、按编号连接图层、管理历史版本和回收站。Agent 可在这个范围内查找数据、运行分析、保存简报。查看[峨眉山三站联合方案的测试数据与亮色界面](docs/evidence/2026-12-31-project-suite/README.md)。

## 系统架构

| 模块 | 职责 |
|---|---|
| [共享 GIS Core](packages/gis-core/README.md) | 工作台、公共类型、浏览器 Workers、网关、Agent 工具接口 |
| [Python GIS 服务](backend/app/) | 工程持久化、地理计算、工具注册、模型编译执行 |
| [独立 Web](apps/geospace-web/README.md) · [DSH](plugins/dsh-geospace/README.md) | 共享工作台的不同宿主、各自的会话与界面生命周期 |
| [MCP 与 CLI](packages/geospace-mcp/README.md) | 不依赖 GUI 的工具发现、图层管理与分析流程 |
| [桌面外壳](apps/geospace-desktop/README.md) · [Android](apps/geospace-android/README.md) | 平台接入与移动场景 |
| [桌面 GIS 适配器](integrations/desktop/README.md) · [协议](protocols/README.md) | 图层与成果交换、外部系统集成 |

详细分层与设计取舍：[系统架构与技术说明](docs/architecture.md)。

## 文档导航

| 需求 | 入口 |
|---|---|
| 首次操作与分析 | [工作台使用指南](docs/README.md) · [演示与验收](docs/showcase.md) |
| 发行包与安装说明 | [独立 Web](apps/geospace-web/README.md) · [Electron](apps/geospace-desktop/README.md) · [DSH](plugins/dsh-geospace/README.md) |
| 手机采集、USB 或局域网连接 | [手机连接](apps/geospace-web/README.md#手机连接) · [Android](apps/geospace-android/README.md) |
| GIS 助手与结构化成果 | [Intelligent UI 三端成果体验](docs/intelligent-ui.md) |
| 论文专题图与可复制图 | [出版制图与跨期表现](docs/cartography-publication.md) |
| AI / 脚本集成 | [MCP Server 与 CLI](packages/geospace-mcp/README.md) |
| 开发、构建、自检和扩展 | [开发指南](docs/development.md) · [架构](docs/architecture.md) |
| 技术演进与历史证据 | [按主题查提交](docs/changes.md) · [历史文档](docs/archive/README.md) |

## 开发与验收

后端领域模型生成共享 TypeScript 契约。修改模型后运行 `PYTHONPATH=backend .venv/bin/python scripts/generate_client_contracts.py`。上传前按改动范围核对契约、类型、共享回归、宿主兼容与发行启动。GitHub 的 Project checks 与 Standalone GIS Web 保持停用，详见[本地检查](docs/development.md)。

当前实现与验收记录的许可证、目标平台运行、数据和结果适用范围应分别核对。第三方依赖说明见各宿主文档；正式分发前仍需确认根项目授权。

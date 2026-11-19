# 面向 AI 主导控制平面的跨平台 GIS Agent：项目实施、实验评估与毕业论文完整方案

## 执行摘要

你的课题最适合从“**LLM 调用 GIS 工具**”升级为“**AI 主导的地理空间控制平面**”。截至 **2026 年 9 月 26 日**，单纯做“自然语言生成 GIS 工作流”“LLM 调 Buffer/Clip/NDVI”等已经很难作为强创新：早期 Autonomous GIS 已提出 self-generating、self-organizing、self-verifying、self-executing 等自主 GIS 目标；2026 年 GISclaw 进一步展示了多步骤矢量、栅格、空间统计和制图工作流的端到端执行。citeturn16view13turn16view14 GeoLibre 当前也已经具备自然语言 GIS Assistant、AI 生成并验证 Model Builder 工作流、插件 Assistant Tool、浏览器 WASM 处理以及 TypeSafe 简单地图命令 fast path。citeturn18view0turn18view2

因此，**不要把论文创新写成“首次将 Jev 应用于 GIS”**。这一点尤其重要，因为 GeoLibre 当前文档已经明确写有：简单地图命令可以通过 TypeSafe fast path 执行，不确定时再回退到完整 Agent。citeturn18view0

真正值得做、也更容易形成毕业论文贡献的是：

> **研究一种面向 AI-native GIS 的跨平台 Agent 服务架构，将生成式大模型负责的开放式任务理解与规划，与 Jev/System One 负责的高频结构化决策分离，构建贯穿 GIS 工具、空间数据、运行终端和执行反馈的 Geo Decision Plane；再以 GeoToolSpec、GeoContext Capsule、GeoTaskGraph 和 GeoVerifier 建立可注册、可路由、可验证、可复现的地理任务执行闭环。**

TypeSafe 于 **2026 年 9 月 15 日**发布 Jev early access，将其定位为“state 输入、typed probabilistic decisions 输出”的 System One 模型；官方接口支持 `Choice`、`Score`、`Noul` 三类结构化判断，并返回概率/置信信息。citeturn15view0turn15view1 这意味着它非常适合承担 GIS Agent 中的：

**工具路由、运行环境路由、数据源路由、任务完成判断、失败恢复策略选择**，但不适合替代 LLM 做开放式复杂规划，也不应该替代 GIS 的确定性几何、投影和数值验证。TypeSafe 官方本身也建议把复杂判断拆成原子问题，再由普通代码组合。citeturn15view1

建议最终把你的技术路线凝练为：

> **规则负责“不能做什么”，Jev 负责“候选中选什么”，LLM 负责“整体该怎么做”，GIS 引擎负责“真正计算”，GeoVerifier 负责“判断做得对不对”。**

推荐论文题目不直接绑定 Jev 品牌，而是保持学术上的一般性：

> **《基于双系统决策与能力路由的跨平台 GIS Agent 服务架构研究与实现》**

副标题可以写：

> ——面向 AI 主导控制平面的类型化决策与可验证地理任务执行

Jev 则作为你提出的 **System One Geo Decision Plane 的原型实现**。这样即使 Jev API、模型版本或商业策略未来改变，论文方法仍然成立。

建议最终形成四项主要贡献：

| 贡献 | 解决的问题 | 可量化验证 |
|---|---|---|
| **GeoToolSpec** | GIS 工具异构、平台耦合、注册扩展困难 | 工具注册数、类型检查率、非法调用率 |
| **GeoContext Capsule** | Agent 不理解“这里、当前图层、附近”等地图上下文 | 指代解析准确率、任务成功率 |
| **Geo Decision Plane** | LLM 同时承担工具/平台/数据路由造成成本和不稳定 | ToolAcc、RouteAcc、Token、Latency、置信校准 |
| **GeoTaskGraph + GeoVerifier** | 多步骤 GIS 工作流不可控、空间错误难发现 | 任务成功率、恢复率、Verifier Precision/Recall |

最终原型的核心 Demo 建议固定为三类：

1. **矢量任务**：自然语言 → 查询学校 → 1 km Buffer → 医院空间叠加 → 统计 → 专题图。
2. **遥感任务**：自然语言 → STAC 数据发现 → 栅格裁剪 → NDVI → 阈值提取 → 面积统计 → 制图。
3. **InSAR 风险任务**：形变速率图 → 阈值提取 → Polygonize → 500 m Buffer → 道路/建筑叠加 → 风险等级 → 专题图。

其中第三个作为答辩主 Demo，因为最能同时展示 **AI 规划、空间数据、工具路由、跨平台执行、结果验证和地图交互**。

## 研究定位与总体架构

GeoLibre 为你的课题提供了非常好的“**跨平台 GIS 能力底座**”参照。其当前架构将 React UI、Zustand 中立状态和 `MapEngine` 接口分离，同一个项目状态可以映射到 MapLibre、Mapbox、Cesium 和 ArcGIS JavaScript SDK；同时 Web、桌面、移动端和 Jupyter 共用核心能力。citeturn3file0 GeoLibre 还已实现 1,000+ 浏览器 WASM 地理处理工具，并支持 Web、Desktop 和 Android 上使用同一处理工具箱。fileciteturn0file0

GeoLibre 的插件机制也很值得直接吸收其设计原则：插件可以通过普通 JSON Schema 注册 Assistant Tool；工具随插件激活/停用进入统一注册表；工具数量超过阈值后，GeoLibre 不再把全部 Schema 注入模型，而采用 progressive tool disclosure，先暴露工具摘要，再按需要加载具体工具。fileciteturn1file0 fileciteturn2file0

God's Eye View 对你的价值则是“**Agent 感知 GIS Scene**”。它的 Agent 在回答前会获取当前坐标、街道、活动图层、地图尺度等 scene context，并且能基于当前选中实体的实时数据回答问题；其私钥也通过服务器代理，浏览器只获得短时会话凭据。citeturn17view1turn17view2 这正好可以发展成你的 **GeoContext Capsule + Client Capability**。

因此，你的系统不应该复制某个项目，而应做三者的组合升级：

| 来源 | 值得吸收的思想 | 本项目向前推进的部分 |
|---|---|---|
| GeoLibre | Renderer-neutral state、跨平台、WASM、插件 Tool、progressive disclosure | 从 Renderer-neutral 升级为 **Agent Capability-neutral** |
| God's Eye View | Scene-aware Agent、地图状态/实时实体作为上下文 | 抽象成通用 **GeoContext Capsule** |
| TypeSafe/Jev | 类型化概率决策 | 扩展成贯穿工具/Runtime/Data/Verify 的 **Geo Decision Plane** |
| Autonomous GIS | 自主规划、执行、验证 | 加入明确协议、跨端调度和硬约束 |
| GISclaw | 多步骤专业 GIS Agent | 重点研究“怎么可靠路由和验证”，而不是证明 Agent 能做 GIS |

### 总体架构

```mermaid
flowchart TB
    USER["用户<br/>自然语言 / 语音 / 地图交互"]

    subgraph ACCESS["接入适配层"]
        WEB["WebGIS<br/>React + MapLibre"]
        DESKTOP["Desktop GIS<br/>Tauri / QGIS Adapter"]
        MOBILE["Mobile GIS<br/>PWA / Tauri Mobile"]
        CONTEXT["GeoContext Collector"]
    end

    subgraph CONTROL["AI 主导控制平面"]
        GATEWAY["Agent Gateway<br/>Session / Event / Audit"]
        LLM["LLM Reasoning Layer<br/>Intent / Planner / Parameterizer / Explainer"]
        GRAPH["GeoTaskGraph Compiler<br/>DAG / Type Check / Dependency"]
        
        subgraph DECISION["Geo Decision Plane"]
            RULE["Rule & Policy Filter<br/>硬约束"]
            RETRIEVE["Capability Retrieval<br/>候选召回"]
            JEV["Jev / System One<br/>Typed Probabilistic Decision"]
            POLICY["Decision Policy<br/>Confidence Gate / Fallback"]
        end
    end

    subgraph CAP["GIS 工具能力层"]
        REG["GeoTool Registry"]
        CAPGW["Geo Capability Gateway"]
        BROWSER["Browser Executor<br/>Turf / DuckDB-WASM / WASM"]
        SERVER["Server Executor<br/>GeoPandas / GDAL / PostGIS / Whitebox"]
        LOCAL["Desktop Executor<br/>QGIS / GDAL / Local Python"]
    end

    subgraph DATA["空间数据资源层"]
        CATALOG["GeoData Catalog"]
        STAC["STAC / COG"]
        DB["PostGIS"]
        FILE["GeoJSON / GeoTIFF / GeoParquet"]
        SERVICE["WMS / WFS / OGC API"]
        ART["Artifact Store"]
    end

    VERIFY["GeoVerifier<br/>Deterministic Checks + Semantic Judge"]

    USER --> WEB
    USER --> DESKTOP
    USER --> MOBILE

    WEB --> CONTEXT
    DESKTOP --> CONTEXT
    MOBILE --> CONTEXT

    CONTEXT --> GATEWAY
    GATEWAY --> LLM
    LLM --> GRAPH
    GRAPH --> RULE
    RULE --> RETRIEVE
    RETRIEVE --> JEV
    JEV --> POLICY
    POLICY --> CAPGW
    REG --> RETRIEVE

    CAPGW --> BROWSER
    CAPGW --> SERVER
    CAPGW --> LOCAL

    CATALOG --> STAC
    CATALOG --> DB
    CATALOG --> FILE
    CATALOG --> SERVICE

    STAC --> CAPGW
    DB --> CAPGW
    FILE --> CAPGW
    SERVICE --> CAPGW

    BROWSER --> VERIFY
    SERVER --> VERIFY
    LOCAL --> VERIFY

    VERIFY --> ART
    VERIFY --> JEV
    VERIFY --> LLM

    ART --> ACCESS
```

这里需要特别强调：**Jev 不是一个独立的“业务层”，而是横向的决策平面**。

你的系统中应有三个不同性质的智能组件：

| 组件 | 适合做 | 不应该做 |
|---|---|---|
| LLM/System Two | 开放式意图理解、复杂任务分解、DAG 草拟、参数补全、结果解释 | 每一个简单 Router 都调用大模型 |
| Jev/System One | 从有限候选集中选择工具/Runtime/Data、Completion/Retry 判断 | 生成任意 Python、直接理解遥感影像 |
| Deterministic Engine | CRS、单位、拓扑、Schema、安全政策、资源约束 | 处理语义模糊问题 |

TypeSafe 官方明确建议 System One 的问题保持原子、明确，并由代码组合复杂决策；不同问题虽然可在一次请求中并行评估，但彼此相互独立、共享同一个 state。citeturn15view1 这意味着你的 **family → tool** 分层路由必须是两个顺序决策阶段，而不是在同一次 Jev 调用里让第二个判断依赖第一个判断。

### 标准执行链

推荐所有 GIS 任务统一经过：

```text
User Goal
   ↓
GeoContext Snapshot
   ↓
LLM Intent Normalization
   ↓
GeoTaskGraph Draft
   ↓
Graph Compiler
   ↓
Hard Constraint Filter
   ↓
Tool / Data Retrieval
   ↓
Jev Decision
   ↓
Runtime Executor
   ↓
GeoVerifier
   ↓
Jev Next-Action Decision
   ├── continue
   ├── retry
   ├── alternative_runtime
   ├── parameter_repair
   ├── replan
   ├── ask_user
   └── finish
```

这个闭环可以在论文中命名为：

> **Geo-PDEV：Plan–Decide–Execute–Verify**

它比普通 ReAct 更符合 GIS，因为 GIS 中存在大量可以程序化检查的空间约束。

### 安全与隐私路由

跨平台 GIS Agent 有一个非常容易被忽略、但非常适合写进论文的创新方向：**数据敏感级别本身作为 Runtime Routing 的硬约束**。

本方案建议：

| 数据级别 | 外部 LLM/Jev | Server | Browser/Desktop 本地 | 典型策略 |
|---|---|---|---|---|
| Public | 可 | 可 | 可 | 按性能/成本决策 |
| Internal | 只传脱敏 Context | Trusted Server | 可 | raw data 不进入决策模型 |
| Sensitive | 原始要素禁止外发 | 仅私有 Server | 优先 | Jev 只接收统计/metadata |
| Restricted | 禁止 | 视政策而定 | 强制本地 | 本地规则/本地模型替代 |

例如某敏感建筑图层：

```json
{
  "classification": "sensitive",
  "allowExternalRawGeometry": false,
  "allowExternalMetadata": true,
  "allowedRuntimes": ["desktop", "trusted-server"]
}
```

则：

```text
Policy Filter
    ↓
browser-cloud ❌
external-server ❌
desktop ✅
trusted-server ✅
    ↓
Jev 只能在合法候选之间选择
```

**决不能让 Jev 决定是否违反安全政策。**

God's Eye View 将私密 API 调用放在服务器侧代理，并设置 SSRF 防护、响应大小限制和错误清洗；其浏览器不会直接持有私有 AI API key。citeturn17view1turn17view2 你的 Gateway 可直接借鉴这一原则。

## 模块接口与跨平台执行设计

建议采用 **Python 后端 + TypeScript 客户端 + JSON Schema/OpenAPI 契约**，而不是全部用一种语言。

Python 适合你的 GeoPandas、Rasterio、GDAL、PyProj、PostGIS、Whitebox、遥感/InSAR 生态；TypeScript 则适合 WebGIS、Turf、MapLibre 和浏览器 WASM。

GeoLibre 当前本身采用 Tauri v2、React、TypeScript、MapLibre、DuckDB-WASM，并让同一应用覆盖浏览器、桌面和移动端，因此这套选择具有直接的工程参照价值。fileciteturn0file0

### 核心模块接口

| 模块 | 主要输入 | 主要输出 | 推荐接口 | MVP 技术 |
|---|---|---|---|---|
| Access Adapter | 用户事件、地图状态 | UserGoal、GeoContext | HTTP + SSE/WebSocket | React/Tauri |
| GeoContext Collector | Map state/client state | Context Capsule | JSON | TypeScript |
| Agent Gateway | Goal + Context | Run/Events | REST/SSE | FastAPI |
| LLM Planner | Goal + Context + tool summaries | TaskGraph Draft | internal async API | Provider Adapter |
| Graph Compiler | Draft DAG | Validated DAG | Python interface | Pydantic |
| Policy Filter | Context/Tool/Data | eligible candidates | deterministic | Python rules |
| Tool Retriever | Query/TaskNode | Top-K ToolSpec | index API | BM25 + embedding |
| Jev Decision Broker | compact state/questions | typed decisions | TypeSafe HTTP | httpx |
| Tool Registry | Plugin Manifest | ToolSpec | REST/Admin | PostgreSQL |
| GeoData Catalog | spatial/temporal query | DatasetRef[] | STAC-like API | PostgreSQL/STAC |
| Executor Coordinator | Node + impl | ExecutionResult | async queue | asyncio/Redis |
| Browser Executor | command envelope | artifact/result | browser worker | Turf/WASM |
| Desktop Executor | command envelope | result | Tauri/QGIS bridge | QGIS/GDAL |
| Server Executor | command | artifact/result | worker | GeoPandas/GDAL/PostGIS |
| GeoVerifier | before/after metadata | VerifyResult | Python | Shapely/Rasterio |
| Artifact Store | GIS result | URI/checksum/metadata | object API | MinIO/S3 |
| Audit/Event Store | decision/execution events | provenance | append-only | PostgreSQL |

客户端不要直接暴露一个可以执行任意代码的接口，例如：

```text
execute_python(code)
```

而应该只执行经过注册的命令：

```json
{
  "executionId": "exec_001",
  "implementationId": "turf.buffer@7",
  "toolId": "vector.buffer",
  "parameters": {
    "inputRef": "artifact://school.geojson",
    "distance": 1000,
    "unit": "m"
  },
  "expiresAt": "...",
  "signature": "..."
}
```

这样“Agent 主导”不等于“Agent 任意代码执行”。

### Browser / Desktop / Server 能力比较

| 实现 | Runtime | 强项 | 弱项 | 推荐使用场景 |
|---|---|---|---|---|
| Turf.js | Browser/Mobile | 轻量矢量计算、零服务器 | 不适合大栅格/超大矢量 | Buffer、bbox、小型 overlay |
| DuckDB-WASM Spatial | Browser | SQL、表/矢量、本地分析 | 浏览器内存受限 | 查询、转换、中等规模数据 |
| Generic GIS WASM | Browser | 本地隐私、跨平台 | 工具移植和内存限制 | 中小型本地分析 |
| GeoPandas/Shapely | Server/Desktop | Python GIS 生态、开发快 | 大数据内存压力 | 原型/中型矢量 |
| PostGIS | Server | 空间索引、持久化、大数据查询 | 需要服务和 DB | 大型空间查询/overlay |
| GDAL/Rasterio | Server/Desktop | 栅格裁剪、重投影、格式转换 | 浏览器端部署复杂 | 遥感/COG/GeoTIFF |
| QGIS Processing | Desktop | 丰富算法、可视化、第三方 Provider | 依赖本地 QGIS | 桌面 GIS 执行 |
| Whitebox | Server/Desktop/WASM集成 | 地形、水文、遥感、矢量等广泛能力 | 部署形态需分别验证 | 专业分析工具库 |

Turf 官方 `buffer` 支持 GeoJSON 输入和距离单位，并输出 Polygon/MultiPolygon；PostGIS 的 `ST_Buffer` 对 geometry 使用空间参考单位，而 geography 通过选择平面参考系后计算并转换回 WGS84，所以同一个“Buffer”能力不能只靠函数名统一，必须在 GeoToolSpec 中描述 CRS/单位语义。citeturn17view3turn17view4

GDAL 的 `gdalwarp` 则原生处理源/目标 SRS 和栅格重投影，适合作为 `raster.clip/reproject` 的 server/desktop 实现。citeturn17view5 QGIS Processing 当前提供 Toolbox、Model Designer、Batch、Python Console、命令行和第三方 Provider，因此很适合作为 Desktop Executor。citeturn16view11 Whitebox Next Gen 官方目前提供 700+ 地理工具，并采用 Rust 后端覆盖 Python、R、QGIS 等接口；GeoLibre 则进一步将其中大量能力整合成浏览器 WASM 工具箱。citeturn16view12turn18view1

### 跨终端 Capability Negotiation

客户端登录后应上报：

```http
POST /v1/clients/register
```

```json
{
  "clientId": "web-a781",
  "clientType": "web",
  "platform": "Chrome/macOS",
  "capabilities": {
    "wasm": true,
    "webWorkers": true,
    "webGPU": true,
    "localFileAccess": false,
    "qgisProcessing": false,
    "estimatedMemoryMB": 4096
  },
  "runtimes": [
    "browser.turf",
    "browser.duckdb-wasm"
  ]
}
```

桌面端可能返回：

```json
{
  "runtimes": [
    "desktop.qgis",
    "desktop.gdal",
    "desktop.python"
  ]
}
```

服务器则在 Registry 注册：

```text
server.geopandas
server.postgis
server.gdal
server.whitebox
```

于是同样的：

```text
vector.buffer
```

可以拥有：

```text
vector.buffer
 ├─ turf.buffer             browser
 ├─ geopandas.buffer        server
 ├─ postgis.st_buffer       server
 └─ qgis.native_buffer      desktop
```

这才是你的“跨平台”创新核心：**不是 UI 同时能在三个设备打开，而是一个抽象 GIS 任务可以根据终端、数据位置、隐私、规模和当前系统状态选择不同的执行实现。**

GeoLibre 当前已经显示了类似 Capability-aware 思路：地图引擎能力显式建模，不支持的插件/图层不会强迫每个引擎模拟；其移动端也会隐藏依赖本地桌面进程的工具，而保留 WASM 工具。fileciteturn3file0 citeturn18view1 你的论文是在此基础上进一步把“能力协商”提升到 Agent 自动调度。

## 核心协议、任务图与验证闭环

四个协议最好全部放在独立 `packages/protocols` 下，并以 **JSON Schema Draft 2020-12 + Pydantic Model + TypeScript Type** 三份自动生成或交叉测试。

核心关系为：

```text
GeoContext Capsule
      +
User Goal
      ↓
GeoTaskGraph
      ↓
GeoToolSpec Registry
      ↓
Execution
      ↓
GeoVerifier
```

### GeoToolSpec

GeoToolSpec 不应该只描述 LLM function calling 中的 `name + parameters`，而应描述 **GIS 语义 + 实现能力 + Runtime + 安全 + 验证条件**。

建议字段：

| 字段 | 含义 |
|---|---|
| `schemaVersion` | GeoToolSpec 规范版本 |
| `toolId` | 稳定逻辑能力 ID |
| `version` | 逻辑工具 SemVer |
| `family` | vector/raster/remote-sensing/insar/cartography |
| `description` | 给 Retriever/LLM 的语义描述 |
| `inputs/outputs` | 类型、格式、Geometry、Raster、单位 |
| `geoConstraints` | CRS、尺度、NoData、单位等 |
| `implementations` | 多 Runtime 实现 |
| `costHints` | 启动/CPU/内存/网络级别 |
| `security` | 网络、文件、数据外发权限 |
| `sideEffects` | 是否修改地图/文件/数据库 |
| `verifierRules` | 输出验证规则 |
| `compatibility` | 引擎/协议版本 |
| `tags` | Retrieval 索引 |

**Buffer 完整示例：**

```json
{
  "schemaVersion": "1.0.0",
  "toolId": "vector.buffer",
  "version": "1.1.0",
  "family": "vector.analysis",
  "description": "Create a metric buffer around vector geometries.",
  "tags": ["buffer", "proximity", "distance", "vector"],

  "inputs": {
    "features": {
      "kind": "vector",
      "geometryTypes": [
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon"
      ],
      "formats": ["geojson", "geoparquet", "postgis-ref"]
    },
    "distance": {
      "kind": "scalar",
      "type": "number",
      "unitDimension": "length",
      "minimum": 0
    },
    "unit": {
      "type": "enum",
      "values": ["m", "km", "ft", "mi"]
    }
  },

  "outputs": {
    "result": {
      "kind": "vector",
      "geometryTypes": ["Polygon", "MultiPolygon"]
    }
  },

  "geoConstraints": {
    "distanceSemantics": "metric",
    "crsPolicy": "projected-or-geodesic",
    "autoRepair": ["reproject_for_metric_operation"]
  },

  "implementations": [
    {
      "implementationId": "turf.buffer",
      "runtime": "browser",
      "engine": "turf",
      "inputFormats": ["geojson"],
      "networkRequired": false,
      "costHints": {
        "startup": "low",
        "memory": "low",
        "network": "none"
      }
    },
    {
      "implementationId": "geopandas.buffer",
      "runtime": "server",
      "engine": "geopandas"
    },
    {
      "implementationId": "postgis.st_buffer",
      "runtime": "server",
      "engine": "postgis"
    },
    {
      "implementationId": "qgis.native_buffer",
      "runtime": "desktop",
      "engine": "qgis-processing"
    }
  ],

  "security": {
    "sideEffects": "none",
    "requiresNetwork": false
  },

  "verifierRules": [
    "output_geometry_valid",
    "output_geometry_is_polygonal",
    "crs_known",
    "finite_coordinates",
    "bbox_reasonable"
  ]
}
```

**InSAR 阈值工具：**

```json
{
  "schemaVersion": "1.0.0",
  "toolId": "insar.threshold",
  "version": "1.0.0",
  "family": "insar.analysis",

  "inputs": {
    "velocity": {
      "kind": "raster",
      "semanticType": "insar_velocity",
      "requiredUnit": "mm/year"
    },
    "operator": {
      "type": "enum",
      "values": ["lt", "lte", "gt", "gte", "abs_gt"]
    },
    "threshold": {
      "type": "number",
      "unit": "mm/year"
    },
    "nodataPolicy": {
      "type": "enum",
      "values": ["exclude", "preserve"]
    }
  },

  "outputs": {
    "mask": {
      "kind": "raster",
      "semanticType": "binary_mask"
    }
  },

  "preconditions": [
    "unit_known",
    "crs_known",
    "nodata_defined_or_inferred"
  ],

  "verifierRules": [
    "mask_is_binary",
    "extent_matches_source",
    "nodata_not_classified_as_deformation"
  ]
}
```

**Raster Clip：**

```json
{
  "schemaVersion": "1.0.0",
  "toolId": "raster.clip",
  "version": "1.0.0",
  "family": "raster.processing",

  "inputs": {
    "raster": {
      "kind": "raster"
    },
    "aoi": {
      "kind": "vector",
      "geometryTypes": ["Polygon", "MultiPolygon"]
    }
  },

  "geoConstraints": {
    "crsPolicy": "transform-aoi-to-raster-crs",
    "nodataPolicyRequired": true
  },

  "outputs": {
    "result": {
      "kind": "raster",
      "formats": ["cog", "geotiff"]
    }
  },

  "implementations": [
    {
      "implementationId": "gdal.warp_clip",
      "runtime": "server",
      "engine": "gdal"
    },
    {
      "implementationId": "qgis.clip_raster_mask",
      "runtime": "desktop",
      "engine": "qgis"
    }
  ]
}
```

**Render Map：**

```json
{
  "schemaVersion": "1.0.0",
  "toolId": "map.render",
  "version": "1.0.0",
  "family": "cartography",

  "inputs": {
    "layers": {
      "type": "array",
      "items": {"kind": "layer-ref"}
    },
    "intent": {
      "type": "string"
    },
    "layout": {
      "type": "enum",
      "values": ["interactive", "a4-landscape", "a4-portrait"]
    }
  },

  "outputs": {
    "mapState": {"kind": "map-state"},
    "artifact": {"kind": "optional-artifact"}
  },

  "implementations": [
    {
      "implementationId": "maplibre.render",
      "runtime": "browser"
    },
    {
      "implementationId": "qgis.layout",
      "runtime": "desktop"
    }
  ],

  "security": {
    "sideEffects": "map-state",
    "undoable": true
  }
}
```

这里的 `costHints` 不要在论文初期写死“50 MB 以下用浏览器”之类未经实验验证的数字。先定义为配置参数，最后由实验得到：

```text
browser.vector.maxInputMB
browser.raster.maxPixels
server.queue.maxLatency
mobile.memoryClass
```

然后再形成经验路由规则。

**注册生命周期：**

```text
Plugin Manifest
      ↓
JSON Schema validation
      ↓
Compatibility check
      ↓
Security check
      ↓
Registry
      ├─ Exact index
      ├─ Family index
      └─ Embedding/BM25 index
```

版本策略：

```text
toolId       = 稳定语义能力，例如 vector.buffer
toolVersion  = GeoToolSpec SemVer
implId       = turf.buffer
implVersion  = 7.x / handler build hash
schemaVersion= 你的协议本身
```

运行日志必须 pin：

```json
{
  "toolId": "vector.buffer",
  "toolVersion": "1.1.0",
  "implementationId": "postgis.st_buffer",
  "implementationVersion": "3.x",
  "manifestDigest": "sha256:..."
}
```

否则半年后无法复现实验。

### GeoContext Capsule

这是你从 God's Eye View 思想中最值得发展成论文协议的部分。其 Agent 会主动读取当前坐标、活动图层、尺度和对象上下文。citeturn17view1

建议定义：

```json
{
  "schemaVersion": "1.0.0",
  "contextId": "ctx_20260926_001",

  "client": {
    "clientId": "web-a781",
    "type": "web",
    "platform": "Chrome/macOS",
    "appVersion": "0.1.0"
  },

  "viewport": {
    "bbox": [118.70, 31.95, 118.90, 32.10],
    "center": [118.80, 32.03],
    "zoom": 11.8,
    "bearing": 0,
    "pitch": 0,
    "crs": "EPSG:4326"
  },

  "map": {
    "renderer": "maplibre",
    "displayCRS": "EPSG:3857"
  },

  "activeLayers": [
    {
      "layerId": "insar_velocity_2025",
      "title": "InSAR Velocity",
      "kind": "raster",
      "semanticType": "insar_velocity",
      "crs": "EPSG:4326",
      "unit": "mm/year",
      "visible": true,
      "selected": true,
      "dataRef": "dataset://insar-nanjing-2025"
    },
    {
      "layerId": "roads",
      "kind": "vector",
      "semanticType": "road_network",
      "visible": true
    }
  ],

  "selectedFeature": null,

  "timeRange": {
    "start": "2025-01-01",
    "end": "2025-12-31"
  },

  "clientCapabilities": {
    "wasm": true,
    "webWorkers": true,
    "webGPU": true,
    "qgisProcessing": false,
    "localFilesystem": false,
    "estimatedMemoryMB": 4096
  },

  "privacy": {
    "classification": "internal",
    "externalDecisionState": "metadata-only"
  }
}
```

不同客户端的采集方式：

| Context | Web | Desktop | Mobile |
|---|---|---|---|
| viewport | MapLibre map state | QGIS canvas / MapLibre | MapLibre |
| activeLayers | Zustand/client store | QGIS layer tree | app store |
| selectedFeature | map selection | QGIS selection | touch selection |
| CRS | layer metadata | QgsCoordinateReferenceSystem | layer metadata |
| timeRange | app time state | plugin state | app state |
| Capability | Browser feature detection | Tauri/QGIS bridge | platform detection |
| local data | File Handle/ref | file path reference | sandbox reference |

注意，GeoContext **不要把几百万个 Feature 放进去**。Context 只能存：

```text
引用 + summary + bbox + schema + statistics
```

例如：

```json
{
  "dataRef": "artifact://roads.parquet",
  "featureCount": 285713,
  "geometryType": "LineString",
  "bbox": [...],
  "fields": ["type", "name"],
  "crs": "EPSG:4326"
}
```

### GeoTaskGraph

LLM 不生成可直接 `exec()` 的 Python，而生成受约束 DAG：

```json
{
  "schemaVersion": "1.0.0",
  "graphId": "graph_insar_risk_001",
  "goal": "Identify deformation zones and assess nearby road/building exposure.",
  "contextRef": "ctx_20260926_001",

  "nodes": [
    {
      "id": "n1",
      "tool": "insar.threshold",
      "inputs": {
        "velocity": "layer://insar_velocity_2025"
      },
      "parameters": {
        "operator": "lte",
        "threshold": -20,
        "unit": "mm/year"
      }
    },

    {
      "id": "n2",
      "tool": "raster.polygonize",
      "inputs": {
        "raster": "$n1.mask"
      }
    },

    {
      "id": "n3",
      "tool": "vector.buffer",
      "inputs": {
        "features": "$n2.result"
      },
      "parameters": {
        "distance": 500,
        "unit": "m"
      }
    },

    {
      "id": "n4",
      "tool": "vector.intersection",
      "inputs": {
        "left": "$n3.result",
        "right": "layer://roads"
      }
    },

    {
      "id": "n5",
      "tool": "vector.intersection",
      "inputs": {
        "left": "$n3.result",
        "right": "layer://buildings"
      }
    },

    {
      "id": "n6",
      "tool": "risk.classify",
      "dependsOn": ["n4", "n5"]
    },

    {
      "id": "n7",
      "tool": "map.render",
      "inputs": {
        "layers": ["$n2.result", "$n6.result"]
      },
      "dependsOn": ["n6"]
    }
  ],

  "policy": {
    "maxRetriesPerNode": 2,
    "allowAutomaticReprojection": true,
    "requireVerification": true
  },

  "completionCriteria": [
    "deformation_zones_created",
    "roads_assessed",
    "buildings_assessed",
    "risk_map_rendered"
  ]
}
```

编译时至少验证：

| 检查 | 举例 |
|---|---|
| DAG | 循环依赖、悬空节点 |
| Tool | tool 是否注册 |
| 参数 | invented parameter / type mismatch |
| Geometry | Point/Line/Polygon 是否符合要求 |
| CRS | overlay 两侧是否兼容 |
| Unit | `m`、`degree`、`mm/year` |
| Raster | band、resolution、nodata |
| Data | 输入是否存在 |
| Resource | 数据规模是否适合 Runtime |
| Policy | 是否允许数据外发 |
| Side effect | 是否需用户授权 |
| Output | 下游类型是否匹配 |

GeoLibre 当前 Model Builder 已经会在执行前检查循环、缺失连接、虚构参数和错误参数类型，因此你的论文应明确在此之上增加 **CRS、units、NoData、geometry、privacy、runtime compatibility** 等空间语义检查。citeturn18view2

执行流程：

```mermaid
flowchart TD
    A["LLM 生成 TaskGraph Draft"] --> B["Graph Compiler"]
    B --> C{"结构/地理约束合法?"}

    C -- 否 --> D["确定性修复<br/>如类型转换/重投影"]
    D --> B

    C -- 无法自动修复 --> E["返回 Planner 重规划"]

    C -- 是 --> F["取 Ready Nodes"]
    F --> G["Rule / Privacy Filter"]
    G --> H["Capability Retrieval"]
    H --> I["Jev Tool / Runtime Decision"]
    I --> J["Executor"]

    J --> K{"执行成功?"}
    K -- 否 --> L["Failure Classification"]
    L --> M["Jev Retry Policy"]
    M --> N{"Retry / Alternative / Replan / Abort"}
    N -- Retry --> J
    N -- Alternative --> G
    N -- Replan --> E

    K -- 是 --> O["GeoVerifier"]
    O --> P{"硬验证通过?"}

    P -- 否 --> L
    P -- 是 --> Q["Jev Completion / Next Action"]
    Q --> R{"Graph Complete?"}
    R -- 否 --> F
    R -- 是 --> S["Commit Artifacts + Render + Explain"]
```

### GeoVerifier

Verifier 建议分两层：

```text
GeoVerifier
├── Deterministic Validator
│   ├── CRS
│   ├── Geometry
│   ├── Unit
│   ├── Raster NoData
│   ├── bbox
│   ├── feature count
│   ├── numeric range
│   └── lineage
│
└── Semantic Judge
    └── Jev
        ├── usable?
        ├── task satisfied?
        └── next action?
```

协议：

```json
{
  "nodeId": "n3",
  "toolId": "vector.buffer",

  "inputSummary": {
    "featureCount": 7,
    "crs": "EPSG:32650"
  },

  "outputSummary": {
    "featureCount": 7,
    "geometryType": "Polygon",
    "crs": "EPSG:32650",
    "validGeometryRatio": 1.0
  },

  "checks": [
    {
      "rule": "crs_known",
      "status": "pass"
    },
    {
      "rule": "geometry_valid",
      "status": "pass"
    },
    {
      "rule": "feature_count_nonzero",
      "status": "pass"
    }
  ],

  "status": "pass",

  "nextActionCandidates": [
    "continue",
    "retry",
    "alternative_tool",
    "replan"
  ]
}
```

InSAR 的验证规则可以包括：

```text
unit 存在
threshold unit 与 raster unit 一致
NoData 没有被识别为沉降
输出 mask 与输入 extent 对齐
polygonize 后没有 invalid geometry
结果 feature count 非异常 0
输出 CRS 可用于后续 500 m buffer
```

NDVI 可以检查数学上合理的值域和 NoData 情况，但不要粗暴地把任何越界像元都等价为“Agent 幻觉”；需要根据输入产品、缩放系数和预处理判断。

## Jev Geo Decision Plane 详细设计

Jev 当前最适合你的原因，并不是“它比 GPT 新”，而是其接口形状与 Router 高度吻合。官方接口为：

```text
state + typed questions
          ↓
Choice / Score / Noul
          ↓
probability / confidence
```

其 HTTP Endpoint 当前为 `POST https://api.typesafe.ai/v1/systemone`，`state` 可以是字符串、对象或数组；`Choice` 最多支持 255 个候选，`Score` 最多 10 级。citeturn15view2

### 决策点设计

| 决策 | 输入 | Jev 类型 | Hard Rule 在前？ | 低置信 fallback |
|---|---|---|---|---|
| Tool Family | intent/context | Choice | 是 | LLM |
| Tool | Top-K ToolSpec | Choice | 是 | LLM |
| Runtime | eligible impls | Choice | **必须** | Rule/default |
| Data Source | filtered datasets | Choice | **必须** | LLM/用户 |
| Result Quality | verifier summary | Score | 是 | deterministic |
| Completion | graph + verifier | Noul | 是 | LLM |
| Retry Policy | failure summary | Choice | 是 | planner |
| Ask User? | ambiguity state | Noul | 是 | ask |

**两级工具路由：**

```text
用户：
“提取这张影像里的植被区”
           ↓
LLM Normalizer
           ↓
canonical intent
           ↓
Rule Filter
           ↓
Jev Choice #1
Remote Sensing
0.91
           ↓
只检索 Remote Sensing tools
           ↓
Embedding/BM25 Top-K
           ↓
NDVI
classification
band_math
vegetation_mask
           ↓
Jev Choice #2
NDVI / vegetation_mask
           ↓
LLM 参数构造
```

相比“把 500 个 Tool Schema 全放 prompt”，这个结构更适合你的论文实验。

GeoLibre 当前超过 12 个插件 Assistant Tool 时就采用渐进式暴露而不是全部发送完整 schema，这已经证明“工具规模扩大后需要 Tool Discovery”是一个真实工程问题。fileciteturn2file0

### Rule Filter + Jev

Runtime Router 绝对不要设计成：

```text
Jev(all runtimes) → runtime
```

而应：

```text
all runtimes
   ↓
Hard Rule Filter
   ↓
eligible runtimes
   ↓
Jev
   ↓
best eligible runtime
```

例如：

```json
{
  "data": {
    "sizeMB": 1800,
    "classification": "sensitive"
  },
  "client": {
    "type": "mobile",
    "estimatedMemoryMB": 3072
  },
  "candidates": [
    "browser-wasm",
    "mobile-wasm",
    "trusted-server-gdal",
    "desktop-gdal"
  ]
}
```

Hard Filter 后：

```text
browser-wasm          × resource limit
mobile-wasm           × resource limit
public-server-gdal    × privacy
trusted-server-gdal   ✓
desktop-gdal          ✓
```

Jev 只选：

```text
trusted-server-gdal
desktop-gdal
```

这可以在论文里定义为：

> **Constraint-Guided Probabilistic Routing**

即：

\[
C_{legal}=F_{rule}(C,Context,Policy)
\]

然后：

\[
c^*=\arg\max_{c\in C_{legal}}P_{\mathrm{Jev}}(c|S)
\]

而不是让概率模型参与硬安全约束。

### Jev State 示例

TypeSafe 官方建议大多数情况下使用结构化 object state。citeturn17view0

```json
{
  "intent": {
    "canonical": "Create a 500 meter buffer around deformation polygons.",
    "taskFamily": "vector-analysis"
  },

  "node": {
    "tool": "vector.buffer",
    "distanceMeters": 500
  },

  "dataset": {
    "kind": "vector",
    "featureCount": 14,
    "sizeMB": 3.8,
    "crs": "EPSG:32650",
    "classification": "internal"
  },

  "client": {
    "type": "web",
    "wasm": true,
    "estimatedMemoryMB": 4096
  },

  "eligibleImplementations": {
    "turf": {
      "runtime": "browser",
      "network": false
    },
    "geopandas": {
      "runtime": "server",
      "network": true
    },
    "postgis": {
      "runtime": "server",
      "network": true
    }
  }
}
```

### Typed Questions 示例

```json
{
  "runtime": {
    "type": "choice",
    "instructions": "Select the best eligible implementation for this GIS task. Hard security and compatibility constraints have already been applied.",
    "criteria": {
      "turf": "Execute locally in the browser.",
      "geopandas": "Execute in the Python GIS worker.",
      "postgis": "Execute inside the spatial database."
    }
  },

  "needs_replan": {
    "type": "noul",
    "instructions": "Does the current task state require replanning rather than executing one of the eligible implementations?"
  }
}
```

实际 API：

```bash
curl https://api.typesafe.ai/v1/systemone \
  -H "Authorization: Bearer $TYPESAFE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "jev-latest",
    "state": {
      "task": "vector buffer",
      "featureCount": 14,
      "sizeMB": 3.8,
      "client": "web",
      "eligible": ["turf", "geopandas", "postgis"]
    },
    "questions": {
      "runtime": {
        "type": "choice",
        "instructions": "Select the most suitable eligible GIS runtime.",
        "criteria": {
          "turf": "Local browser execution",
          "geopandas": "Python worker",
          "postgis": "Spatial database"
        }
      }
    }
  }'
```

这个接口格式来自当前 TypeSafe 官方 API；模型当前推荐 alias 是 `jev-latest`。citeturn15view2

### Completion Judge

执行完成后，不要把整个 GeoTIFF 发给 Jev，而是提供：

```json
{
  "goal": "Identify subsidence zones affecting roads and buildings.",

  "graph": {
    "completed": 6,
    "total": 7
  },

  "artifacts": {
    "deformationPolygons": 7,
    "roadIntersections": 13,
    "affectedBuildings": 84,
    "riskLayerReady": true,
    "mapRendered": false
  },

  "verification": {
    "hardFailures": 0,
    "warnings": 0
  }
}
```

问题：

```json
{
  "task_complete": {
    "type": "noul",
    "instructions": "Has the user's requested GIS task been fully completed?"
  },

  "next_action": {
    "type": "choice",
    "instructions": "Select the next workflow action.",
    "criteria": {
      "continue": "Continue executing the existing plan.",
      "retry": "Retry the failed operation.",
      "alternative": "Try another implementation.",
      "replan": "Ask the planner for a revised workflow.",
      "finish": "All requested outputs are complete."
    }
  }
}
```

### Jev 特别需要处理的两个现实限制

TypeSafe 当前官方文档明确说明：Jev 的 state 目前只接受文本/JSON 形式，不直接支持 image、audio 或 video；同时其主要训练语言是英语，CJK 虽然可接受，但目前准确率较低。citeturn17view0

因此你的架构应该是：

```text
中文用户请求
     ↓
LLM Intent Normalization
     ↓
Canonical Decision State
     ↓
Jev
```

例如用户：

> “把这里沉降比较严重的地方圈出来。”

先得到：

```json
{
  "intent": "Extract significant subsidence areas in the current viewport.",
  "targetLayer": "insar_velocity",
  "spatialScope": "current_viewport"
}
```

然后进入 Jev。

**不要把影像截图交给 Jev。**

遥感/地图视觉理解应该交给：

```text
Multimodal LLM / CV Model / Raster Algorithm
```

再将结果转换为：

```text
band statistics
min/max/mean
NoData ratio
object count
bbox
semantic labels
```

给 Jev 做决策。

这一点甚至可以进入实验：

```text
Jev-Chinese
vs
LLM canonicalized English → Jev
```

评估 Tool Routing Accuracy 是否提高。

### Confidence Gate

不要在论文里武断写死：

```text
confidence > 0.8 才执行
```

更好的做法是先设置开发初值，例如：

```text
τ_dev = 0.65
```

然后使用验证集寻找最合适的：

```text
τ*
```

重点画一个：

```text
Automation Coverage
      vs
Decision Accuracy
```

曲线。

例如：

```text
confidence threshold ↑
      ↓
自动执行率 ↓
路由准确率 ↑
```

Jev 的概率输出正好让你可以研究 **置信度校准**，这比简单“正确/错误”实验更有研究价值。TypeSafe 官方也明确展示了基于 confidence 将低置信请求路由到其他处理器的模式。citeturn16view1

## 原型实现、Agent Build 规格与可复现方案

### 推荐技术栈

| 部分 | 建议 |
|---|---|
| Backend | Python 3.12 + FastAPI + Pydantic v2 |
| Agent Orchestrator | 自研轻量 DAG Engine，避免初期引入过重 Agent framework |
| LLM | `LLMProvider` 抽象接口 |
| System One | TypeSafe/Jev API |
| Vector GIS | GeoPandas + Shapely + PyProj |
| Raster | Rasterio + GDAL |
| Database | PostgreSQL + PostGIS |
| Data Catalog | 自研 DataRef + STAC Client |
| Advanced GIS | Whitebox / QGIS Processing |
| Web | React + TypeScript + MapLibre GL JS |
| Browser compute | Turf.js + Web Worker + 可选 DuckDB-WASM |
| Desktop | Tauri v2；QGIS Adapter 作为增强项 |
| Mobile | PWA 首先，Tauri Mobile 第二阶段 |
| Cache/Queue | Redis |
| Artifact | MinIO/S3-compatible |
| Tool Retrieval | PostgreSQL FTS + embedding；初期不必引入独立 Vector DB |
| Container | Docker Compose |
| Contracts | JSON Schema + OpenAPI |
| Test | pytest + Vitest/Playwright |
| Observability | structured logs + run event table |

STAC 非常适合 Data Fabric 的卫星/遥感发现接口，其 API Core 设计就是用于空间时态资产发现；Copernicus Data Space 当前也提供 STAC Catalogue。citeturn19search0turn19search2

### 建议仓库

```text
geo-agent/
│
├── apps/
│   ├── web/
│   ├── desktop/
│   └── mobile/
│
├── services/
│   ├── gateway/
│   ├── agent/
│   ├── executor/
│   ├── verifier/
│   └── data-catalog/
│
├── packages/
│   ├── protocols/
│   │   ├── geotoolspec.schema.json
│   │   ├── geocontext.schema.json
│   │   ├── geotaskgraph.schema.json
│   │   └── geoverifier.schema.json
│   ├── client-sdk-ts/
│   └── tool-sdk-python/
│
├── plugins/
│   ├── vector/
│   ├── raster/
│   ├── remote-sensing/
│   ├── insar/
│   └── cartography/
│
├── evals/
│   ├── tasks/
│   ├── gold/
│   ├── baselines/
│   ├── metrics/
│   └── reports/
│
├── fixtures/
│   ├── vector/
│   ├── raster/
│   ├── insar/
│   └── mock-context/
│
├── infra/
│   ├── docker-compose.yml
│   └── postgres/
│
└── docs/
    ├── ARCHITECTURE.md
    ├── PROTOCOLS.md
    ├── TOOL_AUTHORING.md
    ├── API.md
    ├── SECURITY.md
    ├── EVAL.md
    └── AGENTS.md
```

### Agent 最需要的规格文档

为了让 coding agent 真正帮助你 build，不要只给它一份“需求文档”。需要建立以下契约：

| 文件 | Agent 必须知道什么 |
|---|---|
| `AGENTS.md` | 项目原则、目录边界、禁止行为、测试要求 |
| `ARCHITECTURE.md` | 各层职责和 dependency direction |
| `PROTOCOLS.md` | 四个核心协议 |
| `API.md` | HTTP endpoint/example/error |
| `TOOL_AUTHORING.md` | 新工具如何注册 |
| `SECURITY.md` | 数据外发/secret/权限规则 |
| `EVAL.md` | 实验方法不得随意修改 |
| `fixtures/*` | 固定 mock data |
| `gold/*` | 实验 ground truth |

建议 `AGENTS.md` 第一版直接写：

```text
Architecture invariants:

1. LLM code must never import concrete GIS engines.
2. Planner operates on logical toolId, not implementationId.
3. Hard GIS constraints must be validated before any Jev routing.
4. Jev may only choose from eligible candidates.
5. External AI APIs must never receive raw restricted geodata.
6. Executors may only run registered implementations.
7. Every execution must create an audit event.
8. Every successful analysis node must pass GeoVerifier.
9. Protocol changes require schema tests.
10. No feature is complete without tests and a mock fixture.
```

这十条对 AI coding agent 特别重要。

### HTTP API 草案

```text
POST   /v1/agent/runs
GET    /v1/agent/runs/{runId}
GET    /v1/agent/runs/{runId}/events

POST   /v1/context
POST   /v1/clients/register

GET    /v1/tools
GET    /v1/tools/{toolId}
POST   /v1/tools/register

POST   /v1/graphs/validate

POST   /v1/decisions/evaluate

POST   /v1/executions
POST   /v1/executions/{executionId}/result

GET    /v1/datasets/search
GET    /v1/artifacts/{artifactId}
```

Agent Run：

```http
POST /v1/agent/runs
```

```json
{
  "message": "提取当前视野中年形变速率小于 -20 mm 的区域并缓冲 500 米",
  "contextId": "ctx_20260926_001"
}
```

返回：

```json
{
  "runId": "run_01",
  "status": "planning",
  "eventStream": "/v1/agent/runs/run_01/events"
}
```

### 错误码

| Code | 含义 | 是否自动恢复 |
|---|---|---|
| `GEO-1001` | INVALID_CONTEXT | 否/重采集 |
| `GEO-1101` | TOOL_NOT_FOUND | Replan |
| `GEO-1102` | NO_ELIGIBLE_IMPLEMENTATION | Replan/User |
| `GEO-1201` | CRS_INCOMPATIBLE | 可自动 Reproject |
| `GEO-1202` | UNIT_MISMATCH | 可转换则恢复 |
| `GEO-1203` | GEOMETRY_TYPE_MISMATCH | Replan |
| `GEO-1204` | NODATA_POLICY_REQUIRED | Parameter Repair |
| `GEO-1301` | DATA_POLICY_DENIED | 不可绕过 |
| `GEO-1401` | EXECUTION_TIMEOUT | Retry/Alternative |
| `GEO-1402` | RESOURCE_EXHAUSTED | Alternative Runtime |
| `GEO-1501` | VERIFICATION_FAILED | Retry/Replan |
| `GEO-1601` | DECISION_LOW_CONFIDENCE | LLM/User fallback |
| `GEO-1602` | JEV_UNAVAILABLE | Rule/LLM fallback |

每一个工具插件目录必须是：

```text
plugins/vector/buffer/
├── spec.json
├── executor.py
├── verifier.py
├── fixtures/
└── test_buffer.py
```

这样 Agent 接到：

> “增加 PostGIS buffer implementation。”

就只需要：

```text
读取 GeoToolSpec
↓
实现 executor
↓
添加 manifest
↓
跑 contract test
↓
跑 cross-engine golden test
```

而不是修改整个系统。

### MVP 清单

第一阶段只实现约 **15–20 个逻辑 Tool**，不要一开始追求 1000 个：

| Family | MVP Tool |
|---|---|
| Map | add_layer、remove_layer、zoom_to、render_map |
| Vector | buffer、intersection、spatial_query、reproject、area |
| Raster | raster_clip、raster_stats、reproject |
| Remote Sensing | ndvi、threshold |
| InSAR | insar_summary、insar_threshold、polygonize |
| Data | dataset_search、stac_search |
| Utility | export_artifact |

仅这些已经足以证明你的架构。

**InSAR 范围尤其建议控制。** 你的课题是 GIS Agent 服务架构，不是 InSAR 算法论文。最好以已经生成的：

```text
LOS velocity GeoTIFF
deformation time-series table
```

为输入，做读取、统计、阈值识别和 GIS 风险分析，而不是自己实现完整 Sentinel-1 SLC 配准、干涉、解缠和时序反演。InSAR 本身是利用雷达观测分析地表形变的成熟遥感方法，但原始处理链会迅速吞噬你的毕业设计工作量。citeturn16view13

### 建议的标准复现命令

下面是**建议你把仓库建设成最终能够运行的命令**，不是现有仓库命令：

```bash
git clone <your-repository>
cd geo-agent

cp .env.example .env

docker compose up -d postgres redis minio

uv sync --all-extras

npm ci

uv run alembic upgrade head

uv run python scripts/seed_tool_registry.py
uv run python scripts/load_fixtures.py

uv run uvicorn services.gateway.main:app \
  --host 0.0.0.0 \
  --port 8000 \
  --reload
```

Web：

```bash
npm --workspace apps/web run dev
```

测试：

```bash
uv run pytest -q

npm test
```

Protocol contract：

```bash
uv run pytest tests/contracts -q
```

单个 GIS workflow：

```bash
uv run python -m evals.run \
  --task insar-risk-001 \
  --method proposed \
  --seed 20260926
```

完整实验：

```bash
uv run python -m evals.run \
  --suite thesis-core \
  --methods A B C D \
  --repeats 3 \
  --seed 20260926
```

结果：

```bash
uv run python -m evals.report \
  --run-dir results/thesis-core
```

最终应生成：

```text
results/
├── raw_runs.parquet
├── decisions.parquet
├── task_success.csv
├── latency.csv
├── token_usage.csv
├── verifier_confusion_matrix.csv
├── routing_calibration.csv
└── figures/
```

这会极大降低你论文写实验章节时“重新找数据”的痛苦。

## 实验设计、数据集与评估体系

你的实验不能只展示“能跑成功”。

真正要回答的科学问题应该是：

> **引入 Geo Decision Plane、GeoToolSpec 硬约束、GeoContext 和 GeoVerifier 后，是否能够在多工具、多 Runtime、多数据源 GIS Agent 中提高任务可靠性，同时降低生成式 LLM 的路由负担？**

### 核心假设

建议正式写成四个研究问题：

**RQ-A：** 工具数量扩大时，分层 Retrieval + Jev 是否比 LLM-only 保持更稳定的工具选择能力？

**RQ-B：** Rule Filter + Jev 是否能够提高跨终端 Runtime Routing 正确率？

**RQ-C：** GeoContext Capsule 是否能够提高“这里、当前图层、刚才结果”等 GIS 上下文任务成功率？

**RQ-D：** GeoVerifier 是否能减少“工具执行成功但地理结果错误”的 silent failure，并提高失败恢复率？

### 四组主要基线

| 方法 | Tool Selection | Runtime | Geo Hard Validation | Verify |
|---|---|---|---|---|
| **A LLM-only** | LLM 全工具选择 | LLM | 基础 Schema | LLM |
| **B Retrieval+LLM** | Retrieval Top-K → LLM | LLM | 基础 Schema | LLM |
| **C Retrieval+Jev** | Retrieval → Jev | Jev | 基础 Schema | Jev |
| **D Proposed** | Rule → hierarchical Retrieval/Jev | Rule → Jev | GeoToolSpec | GeoVerifier → Jev |

为了证明你的每个设计不是“堆功能”，额外做消融：

```text
D-noContext
D-noVerifier
D-noJevRuntime
D-noRuleFilter
D-ChineseJev
D-CanonicalEnglishJev
```

这会让论文质量提升非常明显。

### 任务集

建议最终构建 **200 个任务实例**：

```text
5 个任务 Family
×
4 个参数/数据规模组合
×
10 个自然语言表达
=
200
```

每种方法重复 3 次：

```text
200 × 4 × 3 = 2400 个主实验 Agent Run
```

本科阶段如果 API 成本有限，最低可降到：

```text
120 × 4 × 3 = 1440 runs
```

任务建议：

| Task Family | 典型任务 | 主要考察 |
|---|---|---|
| Vector | 学校 1 km buffer + 医院 overlay/count | Tool/CRS/unit |
| InSAR | `< -20 mm/year` → polygonize → buffer → road/building | 多步骤/Verifier |
| Remote Sensing | Sentinel-2 → NDVI → vegetation threshold | Data/Tool/栅格 |
| Raster | STAC search → COG → clip/reproject/stats | Data routing |
| Cross-runtime | 同一任务在小/中/大数据和 Web/Desktop/Server | Runtime routing |
| Failure injection | wrong CRS、missing unit、503、OOM、NoData | Recovery |

### 数据清单

| 数据 | 用途 | 建议规模 |
|---|---|---|
| Sentinel-2 L2A | NDVI/遥感 | AOI 小中大三级 |
| Sentinel/STAC 元数据 | Data Routing | 20–100 candidate items |
| InSAR velocity GeoTIFF | 形变分析 | 100 MB–1 GB |
| Roads/buildings/hospitals | Vector overlay | 1万–100万 feature |
| PostGIS fixture | 空间查询 | 10万–100万 rows |
| Synthetic GeoJSON/GeoParquet | Browser stress | 10/50/200/500 MB |
| Synthetic raster | Runtime routing | 100 MB/500 MB/2 GB |
| Fault fixtures | Verifier | wrong CRS/unit/nodata |

Copernicus 当前公开文档提供 Sentinel 数据访问和 STAC Catalogue，因此 Sentinel-1/2 + STAC 很适合你的可复现实验。citeturn14search10turn19search2

遥感任务可通过：

\[
NDVI=\frac{NIR-Red}{NIR+Red}
\]

构造一个简单但可验证的光学遥感工作流；NASA/USGS 官方资料也把 NDVI 定义为基于红光与近红外的植被指数。citeturn14search0turn14search4

### Tool Scale 实验

这是最值得专门画图的一组：

```text
Tool Registry Size:
20
50
100
300
500
```

比较：

```text
LLM-only
Retrieval+LLM
Retrieval+Jev
Proposed
```

指标：

```text
Tool Selection Accuracy
LLM input tokens
Decision Latency
Task Success
Unsupported Tool Rate
```

你最终很可能得到比“Jev 比 LLM 快多少”更学术的结论：

> **随着 GIS 工具空间扩大，显式能力检索和类型化决策是否能提高 Agent 可扩展性。**

TypeSafe 自身公布的 Jev 速度、价格和 Pareto 性能数字目前主要来自厂商自己的评测，而且官方博客也主动指出 benchmark 构建可能存在偏差，所以论文不能直接把这些营销数据当作你的实验结果。citeturn15view0 必须用你自己的 GIS workload 测量。

### Runtime Routing Oracle

不要让“正确 Runtime”也由另一个 LLM 标注。

应由你事先建立 deterministic gold policy，例如：

```text
Case 01
public + 5 MB GeoJSON + browser wasm
Gold: browser

Case 02
sensitive + local file + desktop QGIS
Gold: desktop

Case 03
2 GB COG + weak mobile client
Gold: server

Case 04
restricted local data
Gold: local only
```

再由导师/你人工复核。

这样才能测：

\[
RouteAccuracy=\frac{CorrectRoutes}{TotalRoutes}
\]

### 核心指标

| 指标 | 定义 |
|---|---|
| Task Success Rate | 完整满足预定义 completion criteria 的比例 |
| Tool Selection Accuracy | 选择 Gold Tool 的比例 |
| Runtime Routing Accuracy | 选择合法且 Gold Runtime 的比例 |
| Data Routing Accuracy | 选择 Gold Dataset 的比例 |
| Invalid Tool Rate | 调用不存在/不兼容工具的比例 |
| GIS Constraint Error Rate | CRS/unit/geometry 等错误比例 |
| Recovery Success Rate | 可恢复故障中成功恢复比例 |
| Verifier Precision | 报错中真正错误比例 |
| Verifier Recall | 实际错误中被发现比例 |
| Verifier FPR | 正常结果误报比例 |
| LLM Input Tokens | 每任务 LLM 输入 Token |
| LLM Output Tokens | 每任务输出 Token |
| Decision Latency | Router 时间 |
| End-to-End Latency | 完整任务时间 |
| Tool Calls | 平均执行次数 |
| Replan Count | 平均重新规划数 |
| External Data Violation | 隐私政策违规次数，目标必须为 0 |
| Automation Coverage | Jev 高置信自动执行比例 |
| Confidence Calibration | Brier/ECE |
| Cross-engine Error | 不同 GIS Backend 结果差异 |

**Jev 特别建议加两个概率模型指标：**

Brier Score：

\[
BS=\frac{1}{N}\sum_{i=1}^{N}(p_i-y_i)^2
\]

以及 Expected Calibration Error：

\[
ECE=\sum_m\frac{|B_m|}{N}
|\operatorname{acc}(B_m)-\operatorname{conf}(B_m)|
\]

这样你不仅研究：

> “Jev 选得对不对”

还研究：

> “Jev 的置信度是否真的能支撑自动化决策”。

这与 System One 强调概率决策和 confidence 的定位高度一致。citeturn15view1

### GeoVerifier 故障注入

至少人工制造：

| Fault | 应检测模块 |
|---|---|
| EPSG:4326 直接按 500 数值做平面 Buffer | CRS validator |
| m 与 km 混淆 | Unit validator |
| Polygon 工具输入 Point-only requirement | Geometry validator |
| raster NoData 被阈值识别成沉降 | Raster verifier |
| Sentinel 数据缺必要 band | precondition |
| 工具返回空结果 | output verifier |
| Server HTTP 503 | retry policy |
| Worker OOM | runtime fallback |
| Jev 429/不可用 | decision fallback |
| 非注册 toolId | registry |
| restricted data → external server | privacy policy |

TypeSafe API 当前文档也定义了认证、参数、限流和服务不可用等错误类别，因此 Decision Broker 应有 retry/backoff 和 fallback，而不能让 Jev 成为单点故障。citeturn15view2

### 统计方法

同一任务应在 A/B/C/D 四方法下配对运行。

推荐：

```text
Success / ToolAcc / RouteAcc
→ McNemar test + 95% CI

Latency / Tokens / Tool Calls
→ paired Wilcoxon
→ bootstrap 95% confidence interval

多组比较
→ Holm correction
```

同时报告：

```text
mean
median
P95
95% CI
effect size
```

实验必须记录：

```json
{
  "gitCommit": "...",
  "llmProvider": "...",
  "llmModel": "...",
  "temperature": 0,
  "jevRequestedModel": "jev-latest",
  "jevReturnedModel": "...",
  "toolRegistryDigest": "...",
  "datasetDigest": "...",
  "seed": 20260926,
  "timestamp": "..."
}
```

尤其是 `jev-latest` 是 alias，未来可能漂移，因此要记录返回模型和实验日期；有可 pin 的具体 Jev 版本时再改用 pinned version。

## 论文方案、实施里程碑与风险控制

### 论文整体逻辑

论文的故事线不要写成：

```text
现在 GIS 很难用
↓
我接了 GPT
↓
我又接了 Jev
↓
系统能 Buffer
```

建议写成：

```text
现有 GIS Agent
       ↓
复杂 GIS workflow 已经可以由 LLM 完成
       ↓
但出现新问题：
工具规模扩大
跨平台能力异构
空间上下文隐式
多源数据复杂
GIS 错误可执行但不正确
       ↓
提出：
GeoToolSpec
GeoContext
Geo Decision Plane
GeoTaskGraph + GeoVerifier
       ↓
实现 Web/Desktop/Mobile 原型
       ↓
通过 4 Baseline + Ablation 证明
架构的可靠性与可扩展性
```

这会比“做了一个 GIS AI 系统”强得多。

### 论文章节方案

| 章节 | 核心内容 | 必须给出的证据 |
|---|---|---|
| 摘要 | 问题、方法、系统、实验结果 | 最终真实数字 |
| 引言 | GIS Agent 跨平台/工具规模/可靠性问题 | 研究问题 RQ |
| 相关工作 | Autonomous GIS、GIS Agent、GeoLibre、Tool Routing、System One | 分类对比表 |
| 方法 | 总架构 + 四协议 + Decision Plane | 算法/流程图 |
| 系统实现 | Web/Desktop/Server、Registry、Executor | 原型截图/模块 |
| 实验 | A/B/C/D + Ablation | 数据、指标、统计 |
| 结果与讨论 | 成功率、Token、Latency、Verifier | 图表/显著性 |
| 局限与伦理 | Jev early access、CJK、隐私、外部模型 | 风险分析 |
| 结论 | 回答 RQ | 量化贡献 |
| 附录 | Schema、Tool List、Dataset、命令 | 可复现资料 |

### 相关工作必须明确的创新边界

Autonomous GIS 在 2023 年已经将 LLM 作为 GIS reasoning core，并提出 self-generating、self-organizing、self-verifying、self-executing、self-growing 等目标。citeturn16view13 GISclaw 到 2026 年已经展示了专业多步骤 GIS pipeline，所以你的“自然语言 → GIS 工作流”本身不应声称为主要创新。citeturn16view14

GeoLibre 当前更加直接：已经支持自然语言 GIS Assistant、AI Model Builder、TypeSafe 简单命令 fast path、动态插件工具和浏览器 WASM。citeturn18view0turn18view2

因此最防得住答辩老师追问的贡献表述是：

> **贡献一：提出面向跨平台 GIS Agent 的 GeoToolSpec，实现 GIS 逻辑能力与 Turf、PostGIS、GDAL、QGIS 等具体实现之间的解耦，并显式建模 CRS、几何类型、单位、Runtime、成本与数据安全属性。**

> **贡献二：提出 GeoContext Capsule，将 viewport、活动图层、选中对象、CRS、时间范围和终端能力统一纳入 Agent 状态，使“这里”“当前图层”“附近”等场景依赖型地理任务能够跨客户端解析。**

> **贡献三：提出 LLM/System Two 与 System One 协同的 Geo Decision Plane，通过“硬约束过滤—候选检索—类型化概率决策”的方式实现工具、数据和跨终端 Runtime 的动态路由，并以 Jev 完成原型。**

> **贡献四：提出 GeoTaskGraph 与 GeoVerifier 驱动的可验证执行闭环，将 CRS、单位、几何、NoData 等确定性地理约束与任务完成度等概率判断结合，支持 continue、retry、alternative、repair、replan 等失败恢复行为。**

注意贡献中的动词是：

```text
提出
设计
实现
实验验证
```

而不是：

```text
首次
全球首个
性能远超
```

后面这些没有系统文献检索和实验不能写。

### 可量化贡献写法

开题时写为“研究假设”：

> 预计所提出架构能够降低大规模 GIS 工具环境下生成式大模型承担的路由 Token 开销，并提高工具选择、跨平台执行和错误恢复的稳定性。

毕业论文实验完成后才替换成：

> 相较于 Baseline B，本方法在 300 工具条件下将 Tool Selection Accuracy 从 X 提升至 Y，并降低 LLM Token Z%。

绝对不要在结果出来之前虚构数字。

### 实施时间表

推荐 **14 周路线**：

| 周 | 任务 | 可交付物 |
|---|---|---|
| 第 1 周 | 文献/需求冻结 | `ARCHITECTURE.md`、RQ |
| 第 2 周 | 四协议 Schema | `protocols/*.json` |
| 第 3 周 | Web Map + GeoContext | viewport/layers/context |
| 第 4 周 | Tool Registry + 基础 Tool | buffer/query/intersection |
| 第 5 周 | GeoTaskGraph Compiler | DAG validator |
| 第 6 周 | Server/Browser Executor | Turf + GeoPandas/PostGIS |
| 第 7 周 | LLM Planner | NL → TaskGraph |
| 第 8 周 | Jev Decision Plane | Tool/Runtime Router |
| 第 9 周 | Data Fabric | STAC/PostGIS/file |
| 第 10 周 | Raster/NDVI/InSAR | 三种复杂 workflow |
| 第 11 周 | GeoVerifier + recovery | fault injection |
| 第 12 周 | Desktop/Mobile Adapter | capability negotiation |
| 第 13 周 | Baseline/Eval runs | results parquet/csv |
| 第 14 周 | 统计/图表/论文完善 | tables/figures/thesis |

如果时间不足，裁剪顺序应为：

```text
保留：
GeoToolSpec
GeoContext
TaskGraph
Jev Tool+Runtime
GeoVerifier
Web + Server

第二优先：
Desktop Adapter

可以简化：
Mobile 做 PWA Capability Adapter

最先砍：
完整 QGIS Plugin
Raw InSAR processing
复杂多 Agent
自研多模态模型
```

**千万不要为了“功能丰富”加入 Multi-Agent。**

你的架构本来就已经有足够研究量。再加：

```text
Planner Agent
GIS Agent
Data Agent
Map Agent
Supervisor Agent
```

很容易把论文做成框架堆叠，反而削弱“Geo Decision Plane”主线。

### MVP 完成判据

毕业设计达到以下状态就已经是一个相当完整的本科项目：

```text
✓ WebGIS 可自然语言交互
✓ GeoContext 自动采集
✓ 15+ GeoToolSpec
✓ 3+ Tool Family
✓ 同一 Tool 至少 2 个 Runtime implementation
✓ Browser + Server 跨端
✓ Desktop 或 Mobile 至少一个完整 Adapter
✓ Jev Tool Router
✓ Jev Runtime Router
✓ GeoTaskGraph
✓ GeoVerifier
✓ NDVI workflow
✓ InSAR workflow
✓ Vector workflow
✓ 故障恢复
✓ A/B/C/D evaluation
✓ 可复现 Docker/fixture
```

### 主要风险与替代方案

| 风险 | 影响 | 替代方案 |
|---|---|---|
| Jev 尚处 early access | API/能力可能变化 | `DecisionProvider` 接口隔离 |
| Jev CJK 准确率低 | 中文 Router | LLM canonicalization → English state |
| Jev 不支持图像 | 遥感理解受限 | CV/GIS 算法先提 metadata |
| Jev API 不可用 | Decision Plane 单点故障 | Rule → LLM fallback |
| Tool 太少体现不出 Routing | 实验意义弱 | 自动生成 mock ToolSpecs 扩到 500 |
| Mobile 算力有限 | 难完整执行 | Mobile 重点做 Capability Negotiation |
| QGIS 集成耗时 | 开发拖慢 | HTTP/local bridge，不做深度插件 |
| InSAR 原始处理复杂 | 偏离论文 | 输入已有 velocity product |
| 不同 GIS 引擎结果略有差异 | Gold 判断困难 | 定义 tolerance，而非 bit equality |
| LLM 更新导致复现困难 | 实验漂移 | pin model + logs + commit |
| 外部 AI 隐私问题 | 高风险 | metadata-only / local fallback |
| Browser 大数据 OOM | Demo 不稳定 | Resource Rule 提前 Server route |

Jev 于 2026 年 9 月 15 日才进入 early access，因此“接口和模型仍可能演进”不是小问题，而应在论文局限章节明确写出。citeturn15view0

### 推荐答辩主流程

最终答辩不要演示十个零散命令，而演示一条完整闭环：

用户：

> **“分析当前区域的 InSAR 地表形变，找出年形变速率小于 -20 mm 的区域，对这些区域缓冲 500 米，分析附近受到影响的建筑和道路，并制作风险专题图。”**

界面左侧展示地图，右侧展示 Agent Trace：

```text
Goal understood
↓
Current layer resolved: InSAR Velocity
↓
TaskGraph created: 7 nodes
↓
GeoVerifier: unit = mm/year ✓
↓
insar.threshold
Runtime: server-rasterio
Reason: selected by Geo Decision Plane
↓
polygonize
↓
buffer
CRS Resolver inserted projected CRS
↓
intersection roads
intersection buildings
↓
risk classification
↓
map.render
Runtime: browser-maplibre
↓
Verification passed
↓
Task complete
```

然后你在答辩里切换：

```text
Web client
→ small vector
→ browser Turf
```

再换：

```text
large raster
→ server GDAL
```

最后加载：

```text
Sensitive local data
→ cloud runtime 被 Policy Filter 拒绝
→ desktop/local
```

这三步就能把“**跨平台、AI 主导、Jev 决策、安全路由、GIS 验证**”全部讲清楚。

### 最终需要固化在论文里的核心框架

整篇论文可以用这一张逻辑关系结束：

```text
             用户目标
                │
                ▼
        ┌───────────────┐
        │ GeoContext     │
        │ 地图就是状态   │
        └───────┬───────┘
                │
                ▼
        ┌───────────────┐
        │ LLM/System Two │
        │ 理解 · 规划    │
        └───────┬───────┘
                │
          GeoTaskGraph
                │
                ▼
   ┌─────────────────────────┐
   │ Geo Decision Plane      │
   │                         │
   │ Rule → Retrieval → Jev  │
   │                         │
   │ Tool / Data / Runtime   │
   │ Completion / Retry      │
   └───────────┬─────────────┘
               │
               ▼
        GeoToolSpec
               │
     ┌─────────┼─────────┐
     ▼         ▼         ▼
  Browser   Desktop    Server
  WASM      QGIS       PostGIS
  Turf      GDAL       GeoPandas
                          GDAL
               │
               ▼
          GeoVerifier
               │
       ┌───────┴────────┐
       │                │
     Pass             Fail
       │                │
       ▼                ▼
 Continue/Finish   Retry/Replan
```

它对应一句最重要的论文设计原则：

> **LLM 负责“想怎么做”，Jev 负责“当前选什么”，GeoToolSpec 负责“描述能做什么”，GIS Runtime 负责“真正去做”，GeoVerifier 负责“确认是否做对”，GeoContext 则告诉整个 Agent“现在地图世界是什么状态”。**

这使你的系统不再是一个“带聊天框的 GIS”，而是一个真正意义上的 **AI-native GIS execution architecture**。

**优先阅读的官方/原始资料：** [GeoLibre GitHub](https://github.com/opengeos/GeoLibre)、[GeoLibre Architecture](https://github.com/opengeos/GeoLibre/blob/main/docs/architecture.md)、[GeoLibre Plugin API](https://github.com/opengeos/GeoLibre/blob/main/docs/plugin-api.md)、[God's Eye View](https://github.com/bilawalsidhu/gods-eye-view)、[TypeSafe/Jev 发布说明](https://typesafe.ai/blog/introducing-system-one-models-and-jev)、[TypeSafe 官方文档](https://docs.typesafe.ai/introduction)、[TypeSafe API Reference](https://docs.typesafe.ai/api)、[QGIS Processing](https://docs.qgis.org/3.44/en/docs/user_manual/processing/index.html)、[PostGIS ST_Buffer](https://postgis.net/docs/ST_Buffer.html)、[GDAL gdalwarp](https://gdal.org/en/stable/programs/gdalwarp.html)、[Turf Buffer](https://turfjs.org/docs/api/buffer)、[STAC API](https://api.stacspec.org/)、[Copernicus Data Space](https://documentation.dataspace.copernicus.eu/)、[Autonomous GIS](https://arxiv.org/abs/2305.06453)、[GISclaw](https://arxiv.org/abs/2603.26845)。这些资料中，GeoLibre 当前已经出现 TypeSafe fast path，是你定义创新边界时尤其必须引用的事实。citeturn18view0
# GeoSpace MCP Server & Headless CLI (`@geospace/mcp`)

无需打开浏览器或使用 Computer Use / GUI 点击操作，让任意支持 MCP（Model Context Protocol）的 AI 助手或命令行脚本像调用原生工具一样直接操控 **GeoSpace GIS** 全部核心能力：数据导入、图层管理、矢量/属性编辑、空间与遥感分析、GEE/STAC/WMS 数据发现、视觉预览（原生多模态 PNG 返回）、多格式成果导出，以及模型构建器（Model Builder）DAG 的编排与无头执行。

> 无外部 npm 运行时依赖：基于 Node.js 24+ 原生 ESM 与标准库实现，直接复用 `@geospace/gis-core/server` 与 GeoSpace Python GIS 后端。

---

## 管线运行与退出码

管线执行记录保存在项目中。使用常驻 GIS 服务时，将全局参数 `--backend-url http://127.0.0.1:8768` 放在子命令前，按实际端口调整。客户端自行启动的服务会随客户端退出而关闭，需用同一数据目录重启服务才能继续。

```text
geospace --backend-url http://127.0.0.1:8768 pipeline <project_id> --steps '<JSON数组>' --wait 0 --request-key survey-001
geospace --backend-url http://127.0.0.1:8768 pipeline <project_id> list
geospace --backend-url http://127.0.0.1:8768 pipeline <project_id> status <pipeline_id> --wait 30
geospace --backend-url http://127.0.0.1:8768 pipeline <project_id> cancel <pipeline_id>
```

等待范围为 0～60 秒。超时后保存返回的 `pipeline_id` 并查询状态。同项目同请求键可重试相同输入，换输入请更换键。MCP 使用 `gis_pipeline` 的 `action` 选择 run、list、status 或 cancel。取消不会删除已发布结果。

退出码 2 表示参数或预检无效，1 表示执行失败，0 表示命令成功或任务已受理。脚本必须再检查 `status`，仅在 succeeded 后消费完成结果。分类栅格重投影请选 nearest，导出整数时自动避开有效值作为 NoData。

`raster.align` 和 `raster.resample` 对已识别的分类、掩膜和 QA 波段默认使用最邻近，拒绝显式指定双线性、三次插值或面积平均；连续波段的插值选择不变。

JP2 科学栅格按无损方式编码。单文件用 GDAL 的 `NODATA_VALUES` 元数据保存共享有效掩膜；在 Rasterio 中用 `read_masks()` 或 `read(masked=True)` 读取，不要只检查 `nodata` 属性。若波段之间的有效掩膜不同，请改用 GeoTIFF / COG，或逐波段导出 JP2。

## 快速配置 MCP 客户端

### Codex 与已部署的 Web 工作台共享工程

在仓库根目录执行一次下列命令。示例使用项目自带的 Node.js，其他安装方式可替换为 Node.js 24+ 的绝对路径。

```bash
mkdir -p releases/mcp
codex mcp add geospace -- "$PWD/.deploy-tools/node/bin/node" \
  "$PWD/packages/geospace-mcp/bin/geospace-mcp.mjs" \
  --web-url http://127.0.0.1:18780 --workspace "$PWD/releases/mcp"
codex mcp get geospace
```

在新会话中调用 `gis_status` 和 `gis_projects(action="list")` 检查连接。使用 `codex mcp remove geospace` 可解除注册。文件目录约束适用于本地文件导入导出，不能代替工程权限控制。连接到同一服务的 Agent 能够修改工程。

`--web-url` 接受本机 Web 服务地址，与 `--backend-url` 互斥。每次请求前从 `/api/geospace/status` 读取已就绪的本机 GIS 后端。Web 未启动或后端尚未就绪时返回错误，不另建数据库。重启后下一次调用自动发现新端口。中断的写入不会自动重放，请先核对任务状态。

### 学术制图

1. 用 `gis_style` 查询预设、调色板和文件目录。单栏、双栏、六图、A4 分别为 `single`、`double`、`six`、`a4`。可覆盖宽高（mm）、字号和线宽（pt）、列数和 DPI。
2. `gis_chart` 接受单幅统计图参数。多幅使用 `gis_figure`，传入下例参数。两者返回 PNG 和可复用的 `sheet`。
3. 将 `sheet` 直接作为 `gis_figure_preview` 的参数获得 120 DPI 预览，或传给 `gis_figure_check` 按目标 DPI 试绘并检查越界、重叠和共享图例。请人工核验单位、比例尺和原始地图清晰度。
4. 给同一组参数增加 `output_path` 后调用 `gis_figure_export`。必须是工作目录内的绝对新文件路径，扩展名为 PDF、SVG、PNG、TIFF 或 TIF。组合图中的地图使用已有 PNG，输出文件不写入项目任务历史。

```json
{
  "preset": "double", "dpi": 300,
  "panels": [
    {"kind":"bars","names":["占比 (%)"],"labels":["A","B","C"],"series":[[12,30,18]]},
    {"kind":"line","names":["面积"],"labels":["2022","2023","2024"],"series":[[14,23,19]]}
  ]
}
```

地图子图使用 `{"kind":"map","asset":"成图的artifact_id"}`。通过 `gis_run` 调用 `map.thematic` 或 `map.raster`，使用 `layout_style="publication"`、`legend_loc="outside bottom"` 生成分类图。最多六幅子图，至少两幅分类图且标题、条目和颜色一致时可设置 `shared=true` 合并图例。

### 1. 连接本地仓库环境（Linux / macOS / WSL）

将以下配置加入 Claude Code（`.mcp.json`）、Cursor 或 Antigravity 的 `mcpServers` 中：

```json
{
  "mcpServers": {
    "geospace": {
      "command": "node",
      "args": [
        "/path/to/geospace/packages/geospace-mcp/bin/geospace-mcp.mjs",
        "--state-dir",
        "/home/<user>/.geospace/state"
      ]
    }
  }
}
```

### 2. Windows 宿主桥接 WSL 源码环境

```json
{
  "mcpServers": {
    "geospace": {
      "command": "wsl.exe",
      "args": [
        "-d", "Ubuntu", "--",
        "/home/<user>/.local/bin/node",
        "/path/to/geospace/packages/geospace-mcp/bin/geospace-mcp.mjs",
        "--state-dir", "/home/<user>/.geospace/state"
      ]
    }
  }
}
```

### 3. 连接已运行的 GeoSpace 后端服务（与 Web UI 共享同一实时工程）

如果已通过 `start-geospace.sh` 启动了后端（例如 `http://127.0.0.1:8768`），附加 `--backend-url` 即可共享同一服务与数据目录：

```json
{
  "mcpServers": {
    "geospace": {
      "command": "node",
      "args": [
        "/path/to/geospace/packages/geospace-mcp/bin/geospace-mcp.mjs",
        "--backend-url",
        "http://127.0.0.1:8768"
      ]
    }
  }
}
```

### 后端自动连接策略

1. **外部服务模式 (`external`)**：指定 `--backend-url` 或环境变量 `GEOSPACE_BACKEND_URL` 时直接复用已启动的回环 HTTP 服务。
2. **打包运行时模式 (`bundled`)**：存在 `--runtime-root` / `GEOSPACE_RUNTIME_ROOT` / `~/.geospace/runtimes/<platform>-<arch>/manifest.json` 时按需拉起独立运行时。
3. **源码虚拟环境模式 (`source-venv`)**：自动使用仓库 `.venv` 拉起 `python -X utf8 -B -s -m app.managed_service`，随 MCP stdio 关闭自动安全退出（无孤儿进程）。

可选安全隔离：传入 `--workspace <dir>`（可重复）或 `GEOSPACE_ALLOWED_PATHS=/dir1,/dir2`，将本地文件导入与导出限制在指定目录内。

---

## 44 个 MCP 工具

控制本机 QGIS 桌面需要明确授权，详见[桌面联动、选区分析和原生布局](../../integrations/desktop/README.md)。先调用 `qgis_status` 发现桌面会话，使用 `qgis_layers` 获取原生 ID。桌面插件 0.3.0 需在当前工程中手动开启本机 MCP 联动。普通工程文件操作可以独立运行。

| 工具 | 核心能力 | AI 友好增强 |
|---|---|---|
| `gis_style` | 查询图幅、配色、字体和目录 | 返回可选预设和像素限制 |
| `gis_chart` | 单幅统计图 | 返回图片和排版参数 |
| `gis_figure` | 地图与图表组合 | 最多六幅，支持共享分类图例 |
| `gis_figure_preview` | 快速预览 | 返回 PNG 图像块 |
| `gis_figure_check` | 版面检查 | 按目标 DPI 试绘 |
| `gis_figure_export` | 文件导出 | 按后缀选择格式，保护已有文件 |
| `gis_status` | 探测后端就绪状态、协议兼容性、引擎可用性 | 返回 `runtime` 模式与日志路径 |
| `gis_projects` | `list` / `create` / `get` / `update`（名称与地图视图） | 自动读取并重试 409 修订号 |
| `gis_library` | 按工程访问文件快照、CSV 和 Excel，管理版本与回收站，导入空间数据、XY 转点、属性连接、保存成果 | 先用 `list` 和 `preview` 查看相对路径、文件版本与字段。新文件使用 `version=0`，修改时传入已读取的版本。连接前调用 `join_preview`。参见[工程实测](../../docs/evidence/2026-12-31-project-suite/README.md) |
| `gis_context` | 分层上下文读取：`detail=summary`（默认超紧凑摘要）或 `detail=full`（完整描述与溯源） | Token 体积大幅压缩，按需查看详表 |
| `gis_tools` | 中英文搜索工具（默认直接返回 `compact_schema` 与当前工程 `project_fit` 适配度）、`schema`、EPSG 检索 | “搜工具 + 看参数”一跳直达 |
| `gis_providers` | 查询 `arcpy_status`、`qgis_status`、`qgis_algorithms`、`python_env` | 支持关键词筛选与单算法参数详情 |
| `gis_vector` | 地名与行政区划代码检索、下级边界、道路、水道和水面、建筑及分类 POI | search → preview → import，预览限当前工程，15 分钟有效，© OpenStreetMap contributors（ODbL） |
| `gis_source` | GEE（目录/检索/已存场景）、STAC、在线矢量服务、WMS、GeoServer 元数据 | 完整无头覆盖，无需浏览面板 |
| `gis_import` | 本地文件导入（`.shp` 自动打包配套文件、`>16 MiB` `.tif` 自动分块上传）、GeoJSON、`.geospace.zip` | 自动注册为工程图层 |
| `gis_layer` | 图层查看、`update`（改名/显隐/样式局部合并）、`delete`、`set_visibility`（支持 `only_visible`）、`reorder`、`fit_view`、`content` | 按名称或 ID 解析，自动处理 `revision` |
| `gis_edit` | 无头矢量绘面（`draw`）、属性单元格/字段编辑、字段计算器、选区快照、要素编辑、重绑定 | 自动注入 `expected_resource` 与 `request_key` |
| `gis_run` | 提交并等待 GIS 工具任务（预热 Worker 池 + 服务端 `/wait` 长轮询） | 支持 `{ layer }` 简写、`dry_run=true` 同步预检与自修复提示、`use_cache=true` 确定性结果复用、`publish_layer=false` |
| `gis_pipeline` | **可查询、可取消的多步 DAG 流水线**（无需先保存永久模型） | 一次调用执行完整分析链；支持 `{ step: "s1" }` 与 `{ layer }` 引用、`dry_run` 与缓存复用 |
| `gis_task` | 任务 `list`（按名称/工具/状态过滤）、`status`、`wait`、`cancel`、`diagnostics`、`events` | 长任务可靠等待与失败日志诊断 |
| `gis_result` | 读取任务结果摘要、矢量属性采样、保存 `MapLayout`（png/svg/pdf/jpg） | 默认随 MCP 返回 **原生 `image` 内容块** |
| `gis_preview` | 渲染栅格图层（默认预览或自定义样式/波段）为 PNG 并返回图例 JSON | 返回 **原生 MCP `image/png` 内容块**，无需截图 |
| `gis_export` | 导出并按需转换坐标系/格式：原生 GeoTIFF/COG/ASC/IMG/JP2/PNG/JPEG 栅格、GeoJSON/GPKG/Shapefile/FGB/KML/GML/GPX/CSV 矢量、制图成果、报表 CSV、工程包 | 自动按扩展名识别或显式指定 `format` 与 `target_crs` |
| `gis_convert` | **空间数据格式与坐标系一站式转换**：支持无状态本地文件直转（`input_path -> output_path`）、工程资源导出转换、以及 `action="formats"` 查询支持清单 | 覆盖矢量/栅格双向全部受支持格式与 EPSG 重投影 |
| `gis_model` | `catalog` / `list` / `read` / `validate` / `save` / `delete` / `run` / `run_status` / `run_wait` / `run_cancel` / `run_verify` / `list_runs` | 按名称解析图层，检查输入版本，运行服务端模型并核验二值掩膜 |

### MCP Resources & Prompts

- Resources：`geospace://status`、`geospace://projects`、`geospace://skill/geoagent`
- Resource Templates：`geospace://projects/{project_id}/context`、`geospace://projects/{project_id}/models`
- Prompts：`geospace-analysis`、`geospace-model-builder`

---

## 原生 CLI (`geospace`) 用法示例

```bash
# 查看状态
node packages/geospace-mcp/bin/geospace.mjs status

# 新建工程并导入本地 GeoTIFF 与 GeoJSON
node packages/geospace-mcp/bin/geospace.mjs projects create "鄱阳湖水体分析"
node packages/geospace-mcp/bin/geospace.mjs import <project_id> ./poyang_mndwi.tif --name "MNDWI"

# 尺寸超出普通导入上限的 GeoTIFF 可分块托管，保留原像元
node packages/geospace-mcp/bin/geospace.mjs import <project_id> ./large.tif --chunked

# 直接使用 { layer } 简写运行 Otsu 阈值提取（中间步骤可加 --no-publish 不污染图层树）
node packages/geospace-mcp/bin/geospace.mjs run <project_id> raster.otsu \
  --input '{"source":{"layer":"MNDWI"}}' --output-name "Otsu_Water"

# 渲染栅格 PNG 预览图到本地查看
node packages/geospace-mcp/bin/geospace.mjs preview <project_id> "Otsu_Water" --out ./water_preview.png

# 导出 GeoTIFF、UTF-8 CSV 统计表与工程包
node packages/geospace-mcp/bin/geospace.mjs export <project_id> raster "Otsu_Water" --out ./water.tif
node packages/geospace-mcp/bin/geospace.mjs export <project_id> package - --out ./project.geospace.zip

# 保存模型，检查保存后的定义和实际输入
node packages/geospace-mcp/bin/geospace.mjs model <project_id> save --graph-file ./model.json
node packages/geospace-mcp/bin/geospace.mjs model <project_id> validate <model_id> > validation.json
cat validation.json

# 核对通过后提交，网络重试时复用同一个请求键
node packages/geospace-mcp/bin/geospace.mjs model <project_id> run <model_id> --input-review @validation.json --request-key demo-001 --wait 120
node packages/geospace-mcp/bin/geospace.mjs model <project_id> run-verify <run_id> --node-id result
node packages/geospace-mcp/bin/geospace.mjs model <project_id> run-verify <run_id> --node-id result --reference-layer "参考掩膜" --out ./difference.tif
```

使用 `gis_model` 时，先检查 `validate` 返回的 `warnings`、`input_names` 和 `resolved_inputs`，再把 `input_review` 原样传给 `run`。也可以使用 `save` 返回的 `validation.input_review`。如果没有显式传入，工具会先检查模型。发现输入版本变更、固定输入或波段警告时返回 `needs_review: true`，不提交任务。核对后再次换源会使旧记录失效。

`run_verify` 要求 `run_id` 和栅格输出 `node_id`。默认与原研究包比较，指定 `reference_layer` 时可同时传 `difference_path` 写入新的 GeoTIFF。CLI 待确认或跳过所请求的导出时返回退出码 2。判断比较结论请读取 `status`、`exact_match` 和 `definition_matches`。详见[核验步骤与差异图图例](../../docs/model-verification.md)。

## 显式二值掩膜连续化导出

一般分类和 QA 栅格始终保持类别语义，禁止显式连续插值。确需将本服务生成的单波段 0/1 分析掩膜作为连续数值研究时，必须显式确认，例如：

```bash
geospace --backend-url http://127.0.0.1:8768 export <project_id> raster <mask_layer> --target-crs EPSG:3857 --resampling bilinear --binary-mask-to-continuous --dtype float32 --out derived-continuous.tif
```

MCP `gis_export` / 资源转换使用 `binary_mask_to_continuous: true`，并指定 `target_crs`、`bilinear` 或 `average`、浮点 GeoTIFF/COG。输出 TIFF 记录 `GEOSPACE_SEMANTICS=interpolated_binary_fraction` 及重采样方法，重新导入时仍识别为连续量；原掩膜不改变。数值是重采样产生的连续插值，不是类别、不是经过独立验证的水体面积分数。名义类别、质量编码、非 0/1 掩膜、同 CRS、Cubic 和整型/拉伸导出都会拒绝这项转换。

### Reversible map operations

Use `gis_projects(action="get", project_id=…)` to inspect the layer IDs and active pane. Read `gis_map_state` for the current revision, flags, bookmarks, snapshots and history. Send one `gis_map_command` at a time with that revision. The next command uses the revision returned by the preceding call. On HTTP 409, read the project and state again before deciding whether to proceed.

| Action | Input and scope |
| --- | --- |
| camera | Partial `view` for the active pane, including center, zoom, mode, pitch and bearing |
| layer | `layer_id` and any of visible, style, source_id for style copy, favorite, locked, scale. Visibility and style target the active pane. Flags are project-wide. Scale uses two ordered denominators. Set [0,0] to clear. |
| group | Move `members` into `name`, e.g. Survey/Stations. Omit name to ungroup. |
| bookmark / snapshot | Unique `name` for the active camera or full cartographic state |
| restore / forget | Restore or remove the named saved item |
| undo / redo | Navigate the project's shared map history |
| replay | Restore the display state following a specific `step` in the history |

History retains 30 operations. There are 24 named slots in total. Adding, deleting or replacing layer resources resets undo and redo. A snapshot with different layer IDs or resource versions cannot be restored. Map history does not roll back source data, GIS jobs or native QGIS Desktop actions. The origin field identifies the client path and is not an authenticated audit identity.

### Scene and batch tools

- `gis_map_plan` previews 1–32 camera, group and layer edits. Inspect the diff and visible IDs. Send the same steps and revision with `mode: "apply"` for a single undoable change. Preview again if the revision changes.
- `gis_scene_analysis` runs terrain screening on a DEM. See [sampling and limitations](../../docs/map-studio.md#地形分析).
- `qgis_scene` previews a transfer to the linked desktop. Check `qgis_status` and `qgis_layers` first. Match both the web URL and project ID before applying the reviewed revision with `apply: true`.

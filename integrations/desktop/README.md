# QGIS / ArcGIS Pro 桌面适配器

先启动[独立 GeoSpace Web](../../apps/geospace-web/README.md)，默认地址为 `http://127.0.0.1:18780`。客户端连接本机服务，QGIS 或 ArcGIS Pro 使用本机安装。

## 0.2.2 Intelligent UI 成果展示

连接本轮 Web/GIS 源码服务后，两端原生面板采用「对话 / 成果 / 联动」。成果由工程任务驱动：真实状态、指标、地图 PNG 预览与原件下载，空间回载前须匹配当下发布资源版本。参考 [共享契约](../../docs/intelligent-ui.md)。

Pro 工具箱 ZIP 同时附带 addin-source 源码用于审查/目标机编译，不包括任何 DLL 或可安装的 .esriAddinX。只有原生 Windows SDK 加载后才可验收 WPF。

## QGIS

QGIS插件管理器 → 从ZIP安装 geospace-qgis-0.3.0.zip → GeoSpace菜单。
连接、选择/新建工程；发送活动图层或选择集快照；在侧栏提问/停止、生成模型草稿。点击“审查/运行模型”打开同一Web工程。选择工程图层后“回载选中成果”。
矢量通过GeoPackage保留源CRS、当前编辑缓冲区；空选择集拒绝，不误传整层。大TIFF分片传输原始像元，不发送WMS/屏幕预览。快照不会自动跟随后续桌面编辑。
插件声明最低3.34；本机实际验证QGIS4.0.3 / Qt6.11。QGIS 3.x / 4.x 不同小版本须分别验收，不能视作全部版本已通过。

## Codex 与 QGIS 桌面联动（QGIS 插件 0.3.0）

本机 macOS QGIS 4.4.0 已实测。此功能使用同一用户的 Unix 本地套接字，Windows 暂未接入，原有 Web 和 Processing 功能独立使用。

1. 启动 GeoSpace Web，在 QGIS 的 GeoSpace GIS 助手中连接同一 Web 地址并选择工程。
2. 在「联动」页勾选「允许本机 MCP 控制当前 QGIS 工程」。本机同一系统账户的程序均可访问此会话，包括读取图层、上传数据、改变选择和样式、共享地图范围、创建布局。仅在可信的本机会话中开启。隐藏面板、断开或切换工程会撤销授权，已提交的计算、上传或回载不一定会中止。
3. 在 Codex 中调用 `qgis_status`，匹配 `web_url`、`project_id`，再用 `session` 和 `project_id` 调用 `qgis_layers`。每次重连重新发现会话，不使用失效的图层 ID。多窗口需先核对目标。
4. 使用 `qgis_selection` 查看当前选择，`qgis_select` 显式替换选择。用 `qgis_snapshot` 发布矢量选区快照，空选区会拒绝。仅在明确要求整层时使用 `selected=false`，也支持本机 GeoTIFF。上传文件通过桌面插件已有的工程接口传输，独立于 MCP 本地文件导出目录。
5. `gis_run` 运行分析，例如 `tool_id=vector.buffer`、`implementation_id=qgis`，传入快照返回的 GeoSpace 图层 ID。用 `gis_context` 获取输出图层 ID 与资源版本，通过 `qgis_results` 请求回载，使用 `qgis_layers` 的 `result_id` 核对。也可用 `qgis_follow` 监视新发布成果。
6. `qgis_link` 支持 off、drive、follow。跟随模式先查询来源，再指定 source_id。此功能只同步地图范围。`qgis_zoom` 和 `qgis_visibility` 控制本机视图。`qgis_style` 设置矢量单色、字段分类或复制匹配的分类样式，`qgis_label` 设置字段标注，`qgis_render` 返回当前地图 PNG。

### 原生期刊布局

使用 `qgis_layout`，所有操作均传 session、project_id、name。下面示例中的 ID 来自 `qgis_layers`，需替换成当前窗口返回的真实值。

```json
{
  "operation": "create", "name": "湿地对照", "width": 180, "height": 100,
  "columns": 2, "legend": true, "grid": true, "north": true, "scale": true,
  "panels": [
    {"layer_id": "native_layer_id_a", "title": "2000 年"},
    {"layer_id": "native_layer_id_b", "title": "2005 年"}
  ]
}
```

1–6 张地图各使用一个原生图层。图幅单位为毫米。默认使用首图坐标系与各图范围的并集。可自定义 extent、title、source，或通过 inset 指定区位图的 layer_id 和 title。不同图层共用图例需具备匹配的分类符号，否则先对齐样式或关闭图例。使用 `check` 检查对象边界和碰撞，再用 `preview` 检查文字、图例、比例和颜色。边界检查不能验证研究口径、单位或所有渲染后的字形。

`open` 打开原生设计器。`export` 传入工作目录内的新文件绝对路径 output_path，可导出 PDF、PNG、SVG 或 QPT，dpi 取 300 或 600，最多 3200 万像素、32 MiB。MCP 仅操作本次授权期间创建的布局，不覆盖已有布局或文件。布局保存在当前 QGIS 工程的内存中，需在 QGIS 保存工程才能长期保留。QPT 模板不包含数据，跨工程使用需重新绑定图层。

## ArcGIS Pro

解压 `geospace-arcgis-pro-<版本>.zip`，目录中保留GeoSpace.pyt和geospace_desktop。目录添加到Pro文件夹连接，打开Python工具箱；基础操作按1–5，模型6–8，地图范围9，成果10–11。工具箱支持工程列举、新建、图层快照、对话/模型生成、成果回载、Web模型审查。先明确保存编辑，再勾选核实；工具不会替用户保存/丢弃编辑。

可选 .NET 侧栏包 `geospace-pro-3.0-<版本>.esriAddinX` 面向 Pro 3.0 / .NET 6，使用宿主 WebView2。侧栏复用紧凑 Web 助手，模型在完整 Web 画板审查。其他版本的 Pro 应先核对 SDK 兼容性；新增侧栏代码未在已许可 Windows/Pro 环境编译或运行。新版工具箱和原生验收见 [Pro 专项说明](../arcgis-pro/README.md)（ZIP 内 PRO_README.md）。已验证的操作见[Pro 3.0.1 实机记录](../../docs/archive/milestones/阶段H7-Pro侧栏实机验收.md)。

## 可选计算引擎

在启动独立服务的进程环境设置：

    GEOSPACE_QGIS_EXECUTABLE=C:/path/to/QGIS/bin/qgis_process-qgis.bat
    GEOSPACE_ARCPY_PYTHON=C:/path/to/Pro/bin/Python/envs/arcgispro-py3/python.exe

ArcPy仅在本机已许可Pro解释器中执行固定操作，不接受模型任意Python/GP命令。注册实现arcpy支持vector.buffer、vector.intersection（ArcPy Clip）、raster.stats、raster.reproject；Web表单/模型可选择引擎。缓冲使用区域UTM米制，输出WGS84；ArcPy曲线加密后回传。Clip与核心Shapely对边界相接/降维几何的处理可能不同，不承诺跨引擎逐顶点等价。统计使用一次标定后的单波段，重投影最近邻并核对明确网格。通用QGIS目录的每项可运行性取决于实际参数契约；目录数量不是全算法验收数量。

数据和模型通过统一服务交换。不导入qgz/aprx，不无损转换QGIS模型或Pro ModelBuilder。Pro回载矢量另存文件GDB，宿主可能规范字段名；原始GeoJSON下载保留。Web模型结果是持久化工程成果，桌面文件为下载副本。


### Pro成果显示

对话计算完成只表示成果已登记在 GeoSpace。打开「成果」后按实际任务显示状态、指标、专题图 PNG 和原件下载；选择已登记的空间成果，再明确回载核对版本的副本。折叠的其他工程图层与模型输出保留原有回载路径。Python 工具箱 10 为只读目录/任务详情，11 另存 PNG 或版式原件。模型保存为草稿后，仍须在「模型审查」运行，尚未运行的草稿不显示为地图成果。

## 0.2.0 桌面联动开发预览

这一轮新增跨端**会话、成果回载和原生模型工具箱**。不要求重新安装桌面 GIS，不更改已有工程源文件。需要同时更新 GeoSpace Web 与 GIS 服务源码；旧服务缺少版本校验时，新的安全回载不会悄悄降级。协议详见[桌面联动](../../protocols/desktop-interop.md)。

### QGIS / Pro 连接工作流

1. 启动新的独立 GeoSpace，在宿主中连接本机 URL、选择工程。默认不共享实时元数据、不自动回载。
2. 明确启用「桌面上下文」后，可将活动图层名称、CRS、选择数量、字段名称与类型、视图范围等发送给同一工程。Web 的「桌面联动」显示活跃会话及绑定状态。即使显示匹配，当前选择集或尚未提交的编辑仍可能与旧快照不同。
3. 需要分析桌面数据时，显式发送「活动图层」或「仅发送选择集」；模型确认后才运行。不得把选择数或图层名称当成已传入 GIS 数据。
4. 开启自动回载选项时，先建立已存在成果的基线，此后只回载新成功的空间成果。原有手动回载仍可用；关闭监视、切换工程或断开时不会同步写回源图层。不要依赖自动回载保存本机工程。

### QGIS Processing 与 ArcGIS Pro ModelBuilder

- QGIS 的「GeoSpace GIS」Processing Provider 包含审查、运行已审查模型（矢量）、运行已审查模型（栅格）。可在工具箱或模型设计器调用；输入仍是已绑定的 GeoSpace 工程版本，不是任意本地路径。
- ArcGIS Pro Python 工具箱新增审查回执及两个类型化模型运行入口。先审查工作台中的模型/参数/输入，固定工程 ID、模型 ID、版本、输出节点，显式确认后提交，通过已有地理处理工具接口返回原生输出副本。
- 输入发生变化后，重新审查，不要修改回执来绕过冲突；默认仅支持特定、可审查的内置本地工具。不支持任意 Python、外部云资源或无损转换任意宿主模型。

### 构建与试用

在仓库根目录执行（选择全新的输出目录）：

```sh
python3 integrations/desktop/pack.py --output ./releases/desktop-preview
```

生成 QGIS 插件 ZIP、Pro Python 工具箱 ZIP 和各自的 JSON 版本、SHA-256 与大小清单。只有在兼容的 Windows + ArcGIS Pro SDK 中构建 .NET add-in 并审查实际二进制后，才通过 `--pro-addin-dll` 显式提供 `GeoSpace.Pro.dll`；打包器不会默默拾取旧二进制。原生 DLL 的编译与运行验证是不同门槛；这里不是公开 Release。

在使用独立测试工程/数据目录的服务上，可以运行新增真实 HTTP 端到端烟雾测试（其创建的工程和数据均为合成）：

```sh
.venv/bin/python integrations/desktop/tests/smoke_interop.py --endpoint http://127.0.0.1:18780 --create-synthetic-projects
```

不要对已有工作工程直接运行测试。

## 0.2.1 地图范围联动开发预览

在对应宿主地图面板中主动选择广播或跟随。同一工程的联动来源可为 GeoSpace Web、QGIS 或 ArcGIS Pro。具体使用见[地图联动协议](../../protocols/map-link.md)。

- 广播：共享当前二维视口；明确发布选区外接范围时，提供定位提示。
- 跟随：选择一个活跃来源，接收范围，不回传相机，不改变原选择或源要素数据。
- 关闭或切换工程，停止当前联动。范围联动与原有桌面上下文、成果监视、模型执行是分开的功能。
- 0.2.1 预览包要求匹配本轮 Web/GIS 服务。0.2.0 桌面元数据协议仍可用；不要使用新版源码清单配旧侧栏 DLL。

第二阶段完整跨端验收可在全新测试服务上运行（另需 Python Playwright 和可运行的 Chromium）：

```sh
python3 integrations/desktop/tests/smoke_map_link_cross.py \
  --endpoint http://127.0.0.1:18780 --qgis-python /usr/bin/python3 \
  --chromium /path/to/chromium --zip /path/to/geospace-qgis-0.2.1.zip \
  --output /path/to/new/disposable-test-output --create-synthetic-project
```

该脚本建立真实 PyQGIS 测试画布与真实 Web 地图，通过网关双向跟随。它拒绝非空服务，不能代替完整原生 GUI 和许可 ArcGIS Pro 实机验收。实测记录见[第二阶段专项报告](../../docs/evidence/map-link-hybrid-2026-12-25.md)。

### Scene transfer (QGIS plugin 0.4.0)

Enable the bridge in the current desktop session. Check `qgis_status` and `qgis_layers` against the web URL and project ID. Preview with `qgis_scene` and review matched layers before sending the revision with `apply: true`. This one-way operation updates matched layer groups and visibility, creates project bookmarks from approximate 2D extents and stores camera metadata and history summaries in project properties. It does not save the QGIS project or populate its native undo stack.

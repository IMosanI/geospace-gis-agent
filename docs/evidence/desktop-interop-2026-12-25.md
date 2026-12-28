# 桌面 GIS 联动专项验收 · 2026-12-25

## 验收设计

基准为 `d58b74b10ba7cc463bd7dd93c8f6911e378d28dc` 上的桌面联动开发工作树，仍为源码开发预览。本轮验证目标是宿主上下文、审核后模型调度、精确版本成果回载，非商业 GIS 原生环境全面兼容或新遥感分类算法。

| 入口 | 测试环境 | 实测结果 |
|---|---|---|
| 本机 GeoSpace Web | 真实 Chromium + 本机 Web/GIS 服务，使用两个测试会话的元数据 | 匹配/仅元数据/失效、工程切换、窄屏和断线；会话不修改项目，未捕获 JS 异常 0 |
| 桌面 API | 真实网关与 GIS 服务 | 只读上下文、6/2 选择摘要、旧序列 409、关闭后迟到请求 409、项目隔离、旧输入回执拒绝 |
| QGIS 3.40.6 | 从 ZIP 取出的插件源码、真实 PyQGIS/Qt 画布、Processing 注册表和薄宿主测试夹具，真实 Web/GIS | 6 个合成点选择 2 个→显式快照 2→100 m 缓冲 2 个面；自动回载 1 次，无重复、不移动地图；8×6 栅格 47 有效、24 个 1，保留格网；关闭会话、卸载 Provider |
| ArcGIS Pro Python Toolbox | 实际 .pyt 入口、真实 Web/GIS；ArcPy 原生边界为测试替身 | 合成 6 点缓冲 6 个有效面；32×32 MNDWI→Otsu TIFF 1,023 有效、511 候选；FileGDB/ModelBuilder 和新版 .NET 侧栏未在 Windows Pro 原生验证 |
| 公共客户端 | 独立项目，真实 Web/GIS | 6 个缓冲面、合成 32×32 Otsu 1,023 有效、512 候选（与 Pro 合成输入不同）；安全版本流式 TIFF 回读 |

QGIS 完整 GUI 可见界面仍待真实桌面验收，真实 PyQGIS 组件运行不等于完整 QGIS GUI 的端到端使用。Pro 只发布工具箱源码预览，不发行未经原生编译验证的 add-in。

## 真实鄱阳湖样区：QGIS Processing 调用复算

运行打包插件的 `geospace:review_saved_model` → `geospace:run_saved_raster_model`，使用同一审查回执执行本地 Python GIS DAG：

`已准备 TIFF (B03,B11,B04,B02,B08) → MNDWI (band 1,2) → Otsu (256 bins, above) → GeoTIFF`。

用独立 GDAL 重新读取新输出与历史金标准：`EPSG:32650`、467 列 × 752 行，仿射变换及有效掩膜逐格一致；350,203 有效像元、42,188 候选水体像元，最大绝对数值差 0。投影像元 80×80 m，样区候选面积 270.0032 km²。

### 数据来源与处理卡（既有档案核对）

测试没有重新下载卫星原始 COG。读取了历史「鄱阳湖_复现与成果.zip」中的 `prep.py`、`inputs/stac_item.json`、`inputs/asset_urls.tsv`、`results/scene_metadata.json`，并检查独立「鄱阳湖_GeoSpace工程.geospace.zip」中 `resources/007.tif` 的 SHA-256 与本次准备输入完全一致。原始 COG 文件未装入两包；本轮验证不声称重建了完整上游流程。

| 项目 | 核对值 |
|---|---|
| 数据源 | Earth Search STAC collection `sentinel-2-l2a`；item `S2B_50RMT_20251121_0_L2A` |
| 时间 / 基线 | 2025-11-21T02:59:40.721Z；processing baseline 05.11；Sentinel-2B |
| 产品 URI | S2B_MSIL2A_20251121T024919_N0511_R132_T50RMT_20251121T044654.SAFE |
| 名义范围 | WGS84 `[116.08, 29.00, 116.46, 29.54]`（按格网对齐后超出名义边框） |
| 目标范围 | EPSG:32650 `[410360, 3208080, 447720, 3268240]` (m) |
| 原始波段 | B03/B04/B02/B08 10 m；B11 与 SCL 20 m |
| 标定 | STAC 光谱 scale 0.0001、offset −0.1；此 COG 的 `earthsearch:boa_offset_applied=true`，据标记本次有效偏移 0，避免重复扣除 |
| 预处理（原档案配方） | SCL 原生 20 m 格网，保留 4/5/6/7，光谱波段以 average 对齐 20 m，要求各波段有限；4×4 聚合到 80 m，每块至少 12/16 个有效 20 m 像元才保留，对其余有效像元求均值 |
| 准备输入读回 | GeoSpace 托管/工程归档版 5 波段 float64、NaN NoData、scale 1、offset 0；原始配方保存 float32、−9999 NoData，托管版已标定，不能二次校正 |
| 格网 | Rasterio 格式 affine `[80,0,410360,0,-80,3268240]`；矩阵 752 行 × 467 列 |
| 阈值 | 历史相同算法 0.18912334670312703；本次匹配候选数、掩膜、值 |
| 能复算的阶段 | 已准备托管 TIFF → 模型运行 → GeoTIFF 对照；未核实原始六个资产本体的校验值，也未本次重做从原始资产到托管 TIFF 的所有步骤 |

历史公开资产由 STAC 保存，资产主路径 `https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/50/R/MT/2025/11/S2B_50RMT_20251121_0_L2A/`，文件为 B03.tif、B11.tif、B04.tif、B02.tif、B08.tif、SCL.tif。

| 文件 SHA-256 | 值 |
|---|---|
| STAC JSON（历史包） | `16a8249612694cc66f1f7cac920c8bd0c5f1e97520937c0dff23822fd8faee52` |
| prep.py（历史包） | `95d02e7afd5c75c518febeae763e83020dfb38abc3b33a5b75ea5beb618a0e6c` |
| 已准备输入（工程包 007.tif 与实际测试同字节） | `af050387a55b6f8d57ef469685120b61e98780ab2b6543fc316e875e540f524f` |
| 历史 water_otsu.tif | `63aac027dd7ba905ab2613d3d6c46317004e307b8369293c87b8a6d9f84b6418` |
| 本次 QGIS Processing 回载 TIFF | `fcd5e98ce7f84a6f5befd00cf89fb9e0d09bc3d3abdd7f56b9ccd54a3ccb02d5` |

输出字节摘要不同不等于像元不同；本次独立比较的是 CRS、仿射网格、有效掩膜与实际有效值。公开仓库未附历史归档或完整图像，持有已授权输入文件的复核者可以按摘要确认同一测试输入。

**结论范围**：这是跨宿主调用、GeoSpace 共享 GIS 引擎、模型/输入版本核对和成果导出的可复算证据，不是全湖面积、科学分类精度或独立遥感真值验证。下一阶段应做 QGIS GUI 和 Windows Pro 真机（安装插件、切换项目/地图、ModelBuilder 连接后续原生工具）以及稳定全量回归；并另做双向地图范围与选择对照、引擎差异，不合并这些不同验收口径。

## 回归记录

本次工作树：共享 GIS Core **576/576**、独立 Web **30/30**、DSH **37/37**、MCP 相关 **7/7**；后端桌面会话与模型构建 **44/44**，另 workspace、资源、重绑定及研究/普通工程包 **76/76**。共享类型检查、生成契约检查和 Web 构建通过。共享 Python 桌面客户端 **10/10**，适配器包校验 **1/1**，QGIS 真实组件 **4/4** 及打包端到端 **1/1**，Pro 宿主契约 **12/12** 与实际 GIS 服务 + ArcPy 替身端到端 **2/2**。

这是与本轮变化相关的后端测试及前端全套回归，**未重新执行全部约两千项后端用例**，不能把上一轮完整套件中的超时记录说成已经全绿。测试未调用 LLM 或付费模型。

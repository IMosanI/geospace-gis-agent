# 赣州 RSEI 多引擎空间模型

在 GeoSpace 的「地理建模」中展开「QGIS Processing」，点击「赣州 RSEI · 四期统计」。这里的四个分支是三个观测年份和一幅变化量栅格。按唯一名称匹配赣州18县区、RSEI_2001、RSEI_2011、RSEI_2021、RSEI_delta。缺失或重名的图层需要手动绑定。载入后点击「回正」「检查」并核对版本，再保存运行。

![完成的县域模型](studio.png)

## 计算方法与结果

在原始工程的隔离副本运行，未修改源工程。模型有 19 个节点、22 条连线，包含 5 个输入、10 个处理工具、4 个矢量输出。县界跨 UTM 分带，修复与融合指定 EPSG:32650。QGIS Processing 4.4.0-Auckland 使用 native:fixgeometries 修复县界，native:dissolve 融合研究区。GeoSpace raster.clip_mask 按像元中心对原始栅格进行掩膜裁剪，保留原网格。native:zonalstatisticsfb 按修复后的县界在 EPSG:4326 中计算第一波段的有效像元数和均值。排除 NoData，期间不做栅格重采样。变化量使用项目提供的 delta.tif。

| 输入 | 有效像元 | 按像元数加权的县域均值 |
|---|---:|---:|
| 2001 | 175344 | 0.7265125993 |
| 2011 | 175344 | 0.7327827992 |
| 2021 | 175344 | 0.7440954785 |
| delta | 175344 | +0.0175828792 |

使用原始县界和原始 TIFF，由 Rasterio 逐县独立生成掩膜，用 NumPy float64 复算均值。按行政区划代码对齐 72 组结果，像元数和均值均无差异。此检验验证处理一致性，不评价原始 RSEI 的反演精度或变化显著性。17 个县区变化均值为正，章贡区为负。

## 文件与复现

- [可编辑模型](ganzhou.json) 已解除工程图层 ID 绑定，导入其他工程后请重选输入。单栅格模板可替换年度数据，异地应用须修改矢量计算坐标系。
- [逐县对照](counties.csv) 记录两种计算的原始数值。[运行记录](receipts.json) 保留输入文件 SHA-256、首次 MCP 执行和缓存复用的节点记录。全量计算和缓存复用返回相同的四个成果 ID。重复运行可重新发布图层。
- [QGIS 交换文件](ganzhou.model3) 已用 GeoSpace API 和 MCP 导出并读回，10 个工具和 22 条连线保留。桌面直接运行需要 GDAL 的 cliprasterbymasklayer，并应复核投影、裁剪与 NoData 参数。本机禁用插件的 Processing 命令行目录没有 GDAL 提供者，本次实际执行使用 GeoSpace 的掩膜工具。
- [参数面板](editor.png) 展示从本机目录拖入分区统计并连接上游图层。支持多个输出的算法通过独立分支选择目标，各分支分别执行。
- 在仓库根目录使用 `PYTHONPATH=backend .venv/bin/python scripts/check_processing_study.py 原始数据目录 运行目录 输出目录` 可重做对照。原始目录应含 county.geojson 及四幅 TIFF。运行目录应含模型运行响应 run.json 和对应的 gis-data/geospace.sqlite3。复算脚本通过只读连接获取实际成果。
- MCP 先用 gis_providers 的 qgis_algorithms 分页查询，指定 algorithm_id 读取 geospace_execution。支持的条目提供 model_node 草稿。用 gis_model 连接 sources:0 和 rasters:0，validate 时可设置 probe_engines，核对 input_review 后保存运行。import_model3、export_model3 用于 XML 交换。内置对话助手仍按原有流程由用户审核后运行。

## 兼容范围

目录来自本机 qgis_process，禁用外部插件。386 项中 native 361 项、PDAL 24 项、3D 1 项。只有满足原生算法参数契约、有工程输入和可管理空间输出的条目可加入画布。依赖外部路径、脚本、数据库、点云等未适配参数的条目仅浏览。单个节点最多绑定 8 个矢量和 8 个栅格资源。缓存复用限本模型采用的三种 QGIS 算法及掩膜裁剪，变更参数或输入版本会改变缓存键。更新外部引擎及其依赖后应核对版本、重新验证。

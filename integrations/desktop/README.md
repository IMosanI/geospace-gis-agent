# QGIS / ArcGIS Pro 桌面适配器

先启动[独立 GeoSpace Web](../../apps/geospace-web/README.md)，默认地址为 `http://127.0.0.1:18780`。客户端连接本机服务，QGIS 或 ArcGIS Pro 使用本机安装。

## QGIS

QGIS插件管理器 → 从ZIP安装 geospace-qgis-0.1.0.zip → GeoSpace菜单。
连接、选择/新建工程；发送活动图层或选择集快照；在侧栏提问/停止、生成模型草稿。点击“审查/运行模型”打开同一Web工程。选择工程图层后“回载选中成果”。
矢量通过GeoPackage保留源CRS、当前编辑缓冲区；空选择集拒绝，不误传整层。大TIFF分片传输原始像元，不发送WMS/屏幕预览。快照不会自动跟随后续桌面编辑。
插件声明最低3.34；本机实际验证QGIS4.0.3 / Qt6.11。QGIS3.x尚需实机回归，不能视作全部3.x已验收。

## ArcGIS Pro

解压 `geospace-arcgis-pro-<版本>.zip`，目录中保留GeoSpace.pyt和geospace_desktop。目录添加到Pro文件夹连接，打开Python工具箱，按1–5使用。工具箱支持工程列举、新建、图层快照、对话/模型生成、成果回载、Web模型审查。先明确保存编辑，再勾选核实；工具不会替用户保存/丢弃编辑。

可选 .NET 侧栏包 `geospace-pro-3.0-<版本>.esriAddinX` 面向 Pro 3.0 / .NET 6，使用宿主 WebView2。侧栏复用紧凑 Web 助手，模型在完整 Web 画板审查。其他版本的 Pro 应先核对 SDK 兼容性。已验证的操作见[Pro 3.0.1 实机记录](../../docs/archive/milestones/阶段H7-Pro侧栏实机验收.md)。

## 可选计算引擎

在启动独立服务的进程环境设置：

    GEOSPACE_QGIS_EXECUTABLE=C:/path/to/QGIS/bin/qgis_process-qgis.bat
    GEOSPACE_ARCPY_PYTHON=C:/path/to/Pro/bin/Python/envs/arcgispro-py3/python.exe

ArcPy仅在本机已许可Pro解释器中执行固定操作，不接受模型任意Python/GP命令。注册实现arcpy支持vector.buffer、vector.intersection（ArcPy Clip）、raster.stats、raster.reproject；Web表单/模型可选择引擎。缓冲使用区域UTM米制，输出WGS84；ArcPy曲线加密后回传。Clip与核心Shapely对边界相接/降维几何的处理可能不同，不承诺跨引擎逐顶点等价。统计使用一次标定后的单波段，重投影最近邻并核对明确网格。通用QGIS目录的每项可运行性取决于实际参数契约；目录数量不是全算法验收数量。

数据和模型通过统一服务交换。不导入qgz/aprx，不无损转换QGIS模型或Pro ModelBuilder。Pro回载矢量另存文件GDB，宿主可能规范字段名；原始GeoJSON下载保留。Web模型结果是持久化工程成果，桌面文件为下载副本。


### Pro成果显示

对话计算完成只表示成果已登记在GeoSpace。连接时会读取成果列表并优先选中已有分析成果；新分析完成后点击“刷新成果”，确认下拉框名称，再点击“回载选中成果”。矢量转入私有FileGDB、栅格下载真实GeoTIFF，自动恢复图层可见、置顶并在当前二维地图中定位；再次回载同一版本复用现有图层。模型保存为草稿后，需要在“模型审查”页面运行，尚未运行的草稿没有地图成果。

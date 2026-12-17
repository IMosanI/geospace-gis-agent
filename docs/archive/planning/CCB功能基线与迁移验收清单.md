# CCB GIS核心功能基线与迁移验收清单


2026-10-18 G1/G2增量：CCB-GIS-011补齐旧version=1 JSON工程导入、缺源逐层恢复与旧矢量/栅格样式；Web真实上传JSON并通过Shapefile/TIFF重新绑定，波段/热力色带/透明度保留。CCB-TOOL-021/022迁为python.run/python.env，工程资源输入、人工确认、报告/GeoJSON/GeoTIFF及持久任务完成；五平台原生、Windows本机和新版DSH Web验证通过。DSH 0.2.1-rc.2内嵌对话、语义引用草稿、九组件停启已适配；实现与边界见[阶段G1](../milestones/阶段G1-旧CCB工程与PythonGIS.md)和[阶段G2](../milestones/阶段G2-DSH新版适配.md)。本批交付不宣称47项整体或真实LLM实验全部完成。

版本V2.2，2026-10-07。用户最新澄清：只要求CCB的GIS核心能力，不要求OpenCode的分享、会话分叉、文件回滚、评论/review、终端、工作树或其他通用编程工作区逐项兼容。pi-geoagent继续排除。

必验旧功能现在为15个GIS界面功能组＋32个MCP工具接口，共47项；GIS环境支持保留，旧26个通用Agent/设置功能组退出迁移门禁。主模型GIS对话、必要配置、澄清及任务控制属于选题支撑能力，按项目自己的需求验收，不按OpenCode界面与行为复刻。原73项审查记录保存在history，机器清单保留排除项及原因。

源码审查与QGIS元信息验证完成于2026-10-06；来源为旧CCB活跃GIS代码和geoagent-tools。本次只修订范围，没有迁移实现或新增运行证据。详见[机器清单](../../requirements/ccb-functional-baseline.json)及[DSH插件路线](DSH插件路线与GIS核心范围.md)。

## 2026-10-08 制图实现增量

下表是冻结的原项目需求核对；实施证据另按阶段维护。制图矢量/栅格/概览能力已接入共同map.cartography模块，提供40/37参数与4种实际输出，分组窗口与认证预览已写入DSH插件。899后端/39插件检查及真实6Task通过；浏览器与主模型调用仍未验收，不能据此把47项迁移整体标完成。详见[制图阶段验收](../milestones/阶段C3-专题制图与多格式地图验收.md)。

## 2026-10-09 数据库实现增量

CCB六项db工具已对应人工连接API及五项db.*能力，CCB-GIS-013连接/断开/刷新/搜索/浏览/空间导入窗口已编码。1021后端（15实际PostGIS检查）、47插件与真实DSH7Task链通过；GUI鼠标/视觉未计作通过，47项仍未整体完成。详见[数据库验收](../milestones/阶段C2-PostGIS连接与空间导入验收.md)。冻结机器清单与编号保持不变。

## 统计与环境

2026-10-16 E3增量：CCB-TOOL-007—014的八项GeoServer能力已通过工程所属REST适配与人工发布窗口映射实现，涵盖连接、工作区、PostGIS/ZIP发布、目录、WMS信息与图层/要素类型下架；管理写操作与凭据不进入Agent工具参数。独立GeoServer2.28.2/PG18.6/PostGIS3.6.2及Web实际验证，CI1427后端/340插件/73原Web通过，3项真GeoServer在CI跳过、在本机通过。冻结原始清单不改写；不将全部47项或旧MCP参数行为认定为等价完成。详见[E3映射与证据](../milestones/阶段E3-GeoServer发布管理.md)。

2026-10-15 E1/E2增量：CCB-GIS-007矢量实时数值分级、008的WMS独立样式、014的公开服务连接/检索/加载/断开与重连已接入并通过独立Web交互。工程包新增WMS来源定义及断开恢复，011的旧CCB文件兼容仍待实施。公共WMS真实地图可显示，但演示服务存在瓦片502；GeoServer REST八项发布管理仍属E3，不能以WMS接入替代。参见[WMS与实时分级记录](../milestones/阶段E1-E2-WMS接入与实时分级方案.md)。

2026-10-15 B2.3增量：STAC由仅目录/足迹扩展到工程像元数据，小范围COG红光/NIR及校准保持、真实Web NDVI、断开上游后的工程包迁移再分析已验证。归入遥感多源数据与CCB-GIS-011工程移植支撑，不新增冻结编号或把STAC目录数量算作工具数量。旧CCB文件、GeoServer/WMS、实时分级及47项整体验收继续排期。详见[STAC阶段记录](../milestones/阶段B2.3-STAC像元接入与Web验收.md)。

2026-10-15 B2.2增量：当前受管工程已支持逐层缺源定位与文件重绑定，Web实际恢复验证通过。保留图层ID/顺序/样式，拒绝并发及不兼容替换，旧助手引用失效；历史任务不重写。旧CCB工程文件与WMS仍待完成，CCB-GIS-011保持部分完成。详见[重绑定记录](../milestones/阶段B2.2-缺源定位与重绑定.md)。

2026-10-15 B2.1增量：CCB-GIS-011新增自包含工程图层快照包保存/打开，携带矢量/原始TIFF、成果快照、完整图层样式与2D/3D视图，恢复到新工程及独立数据目录。48MiB级API/Web流式链路、元数据/像元校验与恢复后再分析通过；旧CCB工程文件、缺源重绑定和WMS仍待完成，该项不整体标为等价验收通过。详见[工程包记录](../milestones/阶段B2-工程图层快照包.md)。

7个FastMCP server，32个唯一注册工具ID，全部有实现体。Python2、QGIS3、RS7、preview2、map4、db6、GeoServer8。QGIS的list/help/run是动态算法适配器，不能把3接口当3算法。

本机实际发现C:/path/to/QGIS及C:/path/to/Miniconda/envs/geoagent。调用官方qgis_process-qgis.bat的JSON目录与native:buffer参数帮助，退出0；QGIS4.0.3，跳过插件加载时native333、pdal24、3d1，共358项。这是有界目录/参数验证，没有执行GIS算法，也不是全部启用插件的算法数。旧报告中的449属于历史环境，不作为当前数字。

## 已有功能的迁移基线

下列47个编号是GIS功能组/工具验收项，不是宣传性算法数量。全部状态为“源码已核对、迁移待验证”；已有GeoSpace基础能力仍需按旧版对应行为核对。

| 编号 | 必须保留的功能组 | 子功能与参数 | 源码证据 | 新项目归属 |
|---|---|---|---|---|
| CCB-GIS-001 | 多格式矢量加载 | shp/geojson/gpkg/kml/gml/gpx/fgb；多文件选择；转换WGS84 GeoJSON；失败提示与图层清理 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-002 | 栅格加载 | tif/tiff/img/vrt/jp2/dem/asc；PNG与地理范围；RGB或指定波段；伪彩色重渲染 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-003 | 多图层管理 | 添加与选中；显隐；上下排序；定位；移除；底图切换后恢复 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-004 | 底图与地图 | 空白/OSM/高德；缩放和平移；鼠标坐标；地图尺寸自适应 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-005 | 要素识别 | 点击要素；显示属性浮窗；关闭或点击空白清除 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-006 | 属性表 | 动态列；总条数；列头升降序；虚拟滚动 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-007 | 矢量样式 | 填色和透明度；边界色宽；数值字段专题；分位数/等间隔；图例；单色恢复 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-008 | 栅格与WMS样式 | 逐图层透明度；栅格波段；viridis/gray/terrain/heat；WMS无波段设置 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-009 | 点线面绘制 | 点单击；线面逐顶点；移动预览；双击完成；面闭合；最少顶点校验 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-010 | 绘制操作 | 停止；撤销上一完成要素；清除；绘制要素数；保存GeoJSON或受支持时复制 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-011 | 工程保存与打开 | 图层顺序/路径/类型/样式/可见性/WMS；中心与缩放；逐源恢复；缺源不阻断其他源 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-012 | 地图PNG导出 | 等待地图idle；保存canvas PNG；目标路径与失败提示 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-013 | PostGIS图形入口 | 连接/断开；当前连接；刷新；空间表搜索；schema/几何/SRID；导出GeoJSON并入图 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-014 | GeoServer图形入口 | 连接；图层列表；搜索；workspace:layer解析；加载WMS；界面断开 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-GIS-015 | 工作台操作 | 图层/样式/编辑/数据库/GeoServer面板；紧凑抽屉；横向工具栏；状态/加载/错误提示 | opencode/packages/app/src/pages/session/geo-preview.tsx | Project/Layer/Map/Workspace UI |
| CCB-TOOL-001 | db_connect | host；dbname；user；password；port | geoagent-tools/db_mcp/server.py:80 | ToolProvider/MCP adapter |
| CCB-TOOL-002 | db_status |  | geoagent-tools/db_mcp/server.py:127 | ToolProvider/MCP adapter |
| CCB-TOOL-003 | db_list_tables |  | geoagent-tools/db_mcp/server.py:138 | ToolProvider/MCP adapter |
| CCB-TOOL-004 | db_table_info | table；schema | geoagent-tools/db_mcp/server.py:167 | ToolProvider/MCP adapter |
| CCB-TOOL-005 | db_query | sql；limit | geoagent-tools/db_mcp/server.py:231 | ToolProvider/MCP adapter |
| CCB-TOOL-006 | db_export_layer | table；output；schema；where | geoagent-tools/db_mcp/server.py:283 | ToolProvider/MCP adapter |
| CCB-TOOL-007 | geoserver_connect | url；user；password | geoagent-tools/geoserver_mcp/server.py:70 | ToolProvider/MCP adapter |
| CCB-TOOL-008 | geoserver_list_workspaces |  | geoagent-tools/geoserver_mcp/server.py:101 | ToolProvider/MCP adapter |
| CCB-TOOL-009 | geoserver_create_workspace | name | geoagent-tools/geoserver_mcp/server.py:121 | ToolProvider/MCP adapter |
| CCB-TOOL-010 | geoserver_publish_postgis | workspace；store；table；host；port；dbname；user；password；schema；srs | geoagent-tools/geoserver_mcp/server.py:143 | ToolProvider/MCP adapter |
| CCB-TOOL-011 | geoserver_publish_shapefile | workspace；store；zip_path；srs | geoagent-tools/geoserver_mcp/server.py:235 | ToolProvider/MCP adapter |
| CCB-TOOL-012 | geoserver_list_layers | workspace | geoagent-tools/geoserver_mcp/server.py:284 | ToolProvider/MCP adapter |
| CCB-TOOL-013 | geoserver_layer_wms_url | workspace；layer | geoagent-tools/geoserver_mcp/server.py:309 | ToolProvider/MCP adapter |
| CCB-TOOL-014 | geoserver_delete_layer | workspace；layer；confirm | geoagent-tools/geoserver_mcp/server.py:336 | ToolProvider/MCP adapter |
| CCB-TOOL-015 | make_thematic_map | data_path；title；subtitle；field；scheme；classes；breaks；cmap；normalize_by；symbol；size_field；size_min；size_max；edge_color；edge_width；opacity；missing_color；label_field；projection；extent；basemap；overlay；legend；legend_title；legend_loc；scalebar；scalebar_position；scalebar_units；north_arrow；north_arrow_position；graticule；source；preset；figsize；dpi；fmt；font_scale；background；output；method | geoagent-tools/map_mcp/server.py:86 | ToolProvider/MCP adapter |
| CCB-TOOL-016 | make_raster_map | data_path；title；subtitle；band；rgb；cmap；categorical；stretch；stretch_pct；vmin；vmax；gamma；nodata；hillshade；hillshade_alpha；projection；extent；basemap；overlay；legend；legend_title；legend_loc；scalebar；scalebar_position；scalebar_units；north_arrow；north_arrow_position；graticule；source；preset；figsize；dpi；fmt；font_scale；background；opacity；output | geoagent-tools/map_mcp/server.py:227 | ToolProvider/MCP adapter |
| CCB-TOOL-017 | describe_layer | data_path；max_fields | geoagent-tools/map_mcp/server.py:321 | ToolProvider/MCP adapter |
| CCB-TOOL-018 | map_capabilities |  | geoagent-tools/map_mcp/server.py:422 | ToolProvider/MCP adapter |
| CCB-TOOL-019 | preview_vector | path；layer；max_features | geoagent-tools/preview_mcp/server.py:90 | ToolProvider/MCP adapter |
| CCB-TOOL-020 | preview_raster | path；band | geoagent-tools/preview_mcp/server.py:138 | ToolProvider/MCP adapter |
| CCB-TOOL-021 | run_python | code；timeout | geoagent-tools/python_mcp/server.py:73 | ToolProvider/MCP adapter |
| CCB-TOOL-022 | python_env_info |  | geoagent-tools/python_mcp/server.py:131 | ToolProvider/MCP adapter |
| CCB-TOOL-023 | qgis_list_algorithms | filter | geoagent-tools/qgis_mcp/server.py:63 | ToolProvider/MCP adapter |
| CCB-TOOL-024 | qgis_algorithm_help | algorithm_id | geoagent-tools/qgis_mcp/server.py:100 | ToolProvider/MCP adapter |
| CCB-TOOL-025 | qgis_run | algorithm_id；inputs | geoagent-tools/qgis_mcp/server.py:141 | ToolProvider/MCP adapter |
| CCB-TOOL-026 | rs_raster_info | path | geoagent-tools/rs_mcp/server.py:46 | ToolProvider/MCP adapter |
| CCB-TOOL-027 | rs_band_stats | path；band | geoagent-tools/rs_mcp/server.py:73 | ToolProvider/MCP adapter |
| CCB-TOOL-028 | rs_spectral_index | path；index；band_a；band_b；output | geoagent-tools/rs_mcp/server.py:102 | ToolProvider/MCP adapter |
| CCB-TOOL-029 | dem_info | path | geoagent-tools/rs_mcp/server.py:258 | ToolProvider/MCP adapter |
| CCB-TOOL-030 | dem_hillshade | path；output；azimuth；altitude；z_factor；multidirectional | geoagent-tools/rs_mcp/server.py:304 | ToolProvider/MCP adapter |
| CCB-TOOL-031 | dem_slope | path；output；unit；z_factor | geoagent-tools/rs_mcp/server.py:381 | ToolProvider/MCP adapter |
| CCB-TOOL-032 | dem_aspect | path；output；flat_slope_deg | geoagent-tools/rs_mcp/server.py:428 | ToolProvider/MCP adapter |

## 不能遗漏的制图细节

矢量制图保留字段归一化、12类分类方案（quantile/equal/natural_breaks/fisher_jenks/std_mean/percentiles/headtail/boxplot/geometric/pretty/manual/categorical）、比例符号、标签、填充/边界、叠加和投影。自然断点/高级分类的依赖缺失回退要如实标明，不能冒充同等算法。

栅格制图保留单波段/RGB、分类色带、百分位拉伸、vmin/vmax、gamma、NoData、山影混合、叠加与重采样。共同布局保留标题、副标题、来源、中文字体、图例位置、比例尺位置/单位、指北针、经纬网、图幅、dpi/格式/背景，以及web/print/a4_portrait/poster/slide/square/thumbnail七预设。输出PNG/SVG/PDF/JPG；不能用当前简易SVG替代全部旧制图功能。两工具完整公开参数已逐项保存在机器清单的mcp_tools中。

## 完整性与已知缺口

- 工作台分析菜单缓冲/裁剪/相交/联合/坡度/坡向仅提示“通过AI对话”，没有直接执行链：登记为应补实的分析入口，不计旧GUI已运行。
- GeoServer旧GUI是连接/浏览/加载WMS；发布PostGIS/shapefile、创建workspace、删除是MCP后端能力。迁移同时保留这两类入口，再建设清楚的发布表单。
- 旧工程保存不含basemap和drawnFeatures；绘制要单独存GeoJSON。新工程增加完整资源/底图/绘制恢复，并保留旧工程导入。
- 属性表只取首要素字段、没有行选中地图联动；新表采用字段并集并补联动。GIS矢量/栅格预览保留，通用源码、媒体查看或评论不属迁移门禁。
- 原环境向导遗漏preview服务；新项目须有GIS环境/连接诊断与配置，不要求复刻旧向导或自建Skill/Plugin商店。
- 宿主会话与GIS任务分开：流式聊天或后台任务目录不能替代持久GIS作业、产物和重连恢复。旧客户端followup队列不作兼容要求。
- 只保留GIS执行所需的澄清、权限和连接配置；不要求旧Agent模式与规则逐项一致，不引入废案SDK。
- Python有独立进程/超时但没有强OS沙箱；DEM使用np.gradient，不冒充与GDAL Horn完全等价。保留功能并改正这些边界，不复制已知缺陷。

## 迁移验收规则

每条记录维护实现commit、接口/界面路径、输入与产物、运行证据及失败项。注册工具不能用空实现、只显示目录或模拟回复通过验收。QGIS通用目录用真实list/help/run验证代表算法及参数类型；制图按全参数组与输出文件验证；GUI按实际按钮→服务→产物链验证。

全部GIS能力用GeoLibre式图层工作台、分类工具箱和通用参数窗口重组；默认面向地图与地理任务。DSH自身通用功能可直接使用，缺少与GIS无关的OpenCode能力不阻塞项目验收。后续阶段先后不改变47项GIS迁移范围。

## 项目新增核心验收

以下来自选题与GIS产品要求，不计入旧CCB工具数量；当前均待实施。

| 编号 | 能力 | 验收要求 |
|---|---|---|
| GS-CORE-001 | 主模型GIS自然语言闭环 | 多轮工程上下文、缺项澄清、真实工具调用与结果解释；不限3模板；Jev关闭后可工作 |
| GS-CORE-002 | 统一工程与空间资源 | Project/Layer/ResourceRef/ArtifactRef；资源版本、位置、来源与血缘；工程保存恢复 |
| GS-CORE-003 | 地理语义契约 | 几何、CRS、坐标顺序、距离单位、波段、网格、NoData、LOS单位/方向/参考校验 |
| GS-CORE-004 | GIS持久任务服务 | 真实状态/进度、查询/取消、重复提交、重连和服务重启恢复；区分UI关闭与计算取消 |
| GS-CORE-005 | 五类任务覆盖 | 自然语言遥感解析、空间查询、缓冲区分析、InSAR成果解析、地图制图及组合 |
| GS-CORE-006 | 跨端接入与执行位置 | Web/桌面/移动共享协议；本地和服务器工作器；Web优先、手机实机后验 |
| GS-CORE-007 | 可扩展工具与参数窗口 | 真实目录、参数说明/验证、注册与停用；Schema生成表单；手动与Agent同网关 |
| GS-CORE-008 | GIS配置与可用性诊断 | 模型连接使用宿主能力；GIS连接/执行环境配置、凭据隔离、不可用原因和产物导出 |

# CCB OpenCode版功能基线与迁移验收清单

日期：2026-10-07；源码审查与QGIS目录验证完成于2026-10-06。按用户要求，`pi-geoagent`是废案，完全排除。基线是`E:/.Down/ccb/opencode`、`geoagent-tools`及根启动/环境功能。

本清单保留活跃版本全部能力，功能可用性以源码调用链与后续运行验收分别记录。旧代码未修改；没有读取模型密钥、auth、实际聊天库或连接配置。审查参考根提交e8f38aa、OpenCode提交2128a74及当时工作目录文件；每项源码SHA保存在[机器清单](requirements/ccb-functional-baseline.json)。未用Pi能力填补OpenCode缺项。

## 统计与环境

7个FastMCP server，32个唯一注册工具ID，全部有实现体。Python2、QGIS3、RS7、preview2、map4、db6、GeoServer8。QGIS的list/help/run是动态算法适配器，不能把3接口当3算法。

本机实际发现E:/QGIS及D:/Miniconda/envs/geoagent。调用官方qgis_process-qgis.bat的JSON目录与native:buffer参数帮助，退出0；QGIS4.0.3，跳过插件加载时native333、pdal24、3d1，共358项。这是有界目录/参数验证，没有执行GIS算法，也不是全部启用插件的算法数。旧报告中的449属于历史环境，不作为当前数字。

## 已有功能的迁移基线

下列编号是功能组/工具验收项，不是宣传性算法数量。全部状态为“源码已核对、迁移待验证”；已有GeoSpace基础能力仍需按旧版对应行为核对。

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
| CCB-AGENT-001 | 项目与工作目录 | 选择目录；项目切换和命名；工作区/工作树选择；创建worktree；最近项目 | opencode/packages/app/src/pages/layout.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-002 | 会话管理 | 新建；历史列表；父子导航；未读导航；重命名；归档；确认后删除 | opencode/packages/app/src/pages/session/use-session-commands.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-003 | 会话分享 | 配置允许时分享；复制和查看链接；取消分享 | opencode/packages/app/src/pages/session/timeline/message-timeline.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-004 | 会话分叉与回滚 | 按消息Fork；新会话导航；revert/undo；unrevert/redo；恢复编辑草稿 | opencode/packages/app/src/pages/session/use-session-commands.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-005 | 多轮流式对话 | 真实主模型；用户/助手消息；工具卡；推理显示；上下文量与拆分 | opencode/packages/app/src/pages/session.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-006 | 输入与附件 | 图片粘贴/拖拽；移除附件；文件/目录/行上下文；@Agent；slash命令/MCP/skill；输入历史 | opencode/packages/app/src/components/prompt-input.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-007 | 模型与Agent选择 | Agent；provider/model；variant；运行时切换 | opencode/packages/app/src/components/prompt-input.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-008 | 运行控制 | 停止/abort；运行中追加提示；手动compact；模型重试状态 | opencode/packages/app/src/pages/session/use-session-commands.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-009 | 后续消息队列 | 客户端持久队列；编辑；手动发送；暂停/恢复；空闲发送；失败保留 | opencode/packages/app/src/pages/session.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-010 | 权限与澄清 | 权限请求；一次/总是/拒绝；autoaccept；问题阻塞与回答；build/plan Agent | opencode/packages/opencode/src/permission/index.ts | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-011 | Shell输入 | shell模式；专门历史；真实session.shell执行 | opencode/packages/app/src/components/prompt-input/submit.ts | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-012 | 文件工作区 | 文件树；文件/目录搜索；标签开关；代码展示；文本搜索；行选择；滚动恢复 | opencode/packages/app/src/pages/session/file-tabs.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-013 | 文件评论与review | 行级评论增删改；上下文注入；文件diff；review开关 | opencode/packages/app/src/pages/session/review-tab.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-014 | 媒体与GIS文件预览 | 图片/audio/SVG；GIS文件进入GeoPreview；制图MCP输出自动打开 | opencode/packages/app/src/pages/session/file-tabs.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-015 | 终端 | 真PTY/WebSocket；多终端tab；排序/关闭；可调高度；重连和buffer恢复 | opencode/packages/app/src/components/terminal.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-AGENT-016 | 外部应用联动 | 复制工作目录；可用外部应用打开目录 | opencode/packages/app/src/components/session/session-header.tsx | ModelRuntimeAdapter/Session/Workspace UI |
| CCB-CONFIG-001 | 提供者认证 | API key；OAuth；连接和断开；认证状态 | opencode/packages/app/src/components/dialog-connect-provider.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-002 | 自定义提供者 | ID/显示名/Base URL；模型ID/名称增删；额外HTTP headers；表单校验与保存 | opencode/packages/app/src/components/dialog-custom-provider.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-003 | 模型管理 | 搜索；显示/隐藏；模型选择；模型信息 | opencode/packages/app/src/components/settings-models.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-004 | 服务端选择 | 本地/远程服务器；添加/切换/移除；健康状态 | opencode/packages/app/src/components/settings-servers.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-005 | MCP管理实绩 | 已配置服务器搜索；连接/错误/禁用/认证状态；启停与认证 | opencode/packages/app/src/components/dialog-select-mcp.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-006 | Skill与Plugin实绩 | SKILL.md发现；slash技能调用；权限；自定义tool/plugin hooks；插件列表和诊断 | opencode/packages/opencode/src/tool/registry.ts | Settings/Extension/Platform adapters |
| CCB-CONFIG-007 | 外观与布局 | 旧/新布局能力并集；主题/颜色模式；UI/代码/终端字体；面板开关 | opencode/packages/app/src/components/settings-general.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-008 | 操作设置 | 语言；默认shell；推理摘要；工具内容展开；通知/提示音；快捷键搜索修改reset | opencode/packages/app/src/components/settings-general.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-009 | 桌面辅助 | 标题栏会话tab；导航；窗口菜单；版本/更新/发布说明；平台设置 | opencode/packages/app/src/components/titlebar.tsx | Settings/Extension/Platform adapters |
| CCB-CONFIG-010 | 环境与打包 | 独立应用身份/XDG配置；Python/QGIS环境检测与向导；开发/验收启动；封装与许可 | geoagent-tools/setup_wizard.py | Settings/Extension/Platform adapters |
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
- 属性表只取首要素字段、没有行选中地图联动；新表采用字段并集并补联动。旧文本FileTab是源码查看/评论，不能记作手动编辑器；无证据的PDF/视频专门预览不列为旧实绩。
- 原MCP已有配置可启停/认证；未见新增/编辑/删除专门GUI、在线Skill商店或Plugin安装GUI。原向导遗漏preview服务，需要修复；新项目可增加统一扩展管理，但不伪称旧版全部已有。
- OpenCode有流式/取消/模型重试、会话存储与客户端followup队列；无独立持久GIS作业队列/执行恢复/可靠SSE补播。不能将SDK状态与GIS任务恢复混为一谈。
- Plan/build与permission rules是活跃版本概念；不引入废案的模式、长期记忆、UI或SDK。
- Python有独立进程/超时但没有强OS沙箱；DEM使用np.gradient，不冒充与GDAL Horn完全等价。保留功能并改正这些边界，不复制已知缺陷。

## 迁移验收规则

每条记录维护实现commit、接口/界面路径、输入与产物、运行证据及失败项。注册工具不能用空实现、只显示目录或模拟回复通过验收。QGIS通用目录用真实list/help/run验证代表算法及参数类型；制图按全参数组与输出文件验证；GUI按实际按钮→服务→产物链验证。

先保留能力，再用GeoLibre式图层工作台、分类工具箱和通用参数窗口重组交互；不能因为功能不适合默认GIS界面就删除会话/文件/review/终端，放入可达的高级工作区。后续阶段先后不改变必须覆盖范围。

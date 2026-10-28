# GeoSpace GIS for DeepSeek Harness

一个可安装的组合插件：GIS地图工作台、工程上下文、主Agent工具和受控服务代理。GIS工具由浏览器或独立FastAPI服务执行，工程与持久任务统一保存到GIS服务；插件复用DSH原生Agent循环。

## 0.1.37 真实对话分析与 AI 模型验收

当前内置 GIS 服务为 0.18.0，已验证 DSH 0.2.0-rc.2、0.2.1-rc.2、0.2.1-rc.3。真实默认主模型在隔离 Web 完成五类合成任务及 AI 模型生成、人工审查运行，详见 [G7验收](../../docs/阶段G7-真实对话与AI分析模型验收.md)。

- 模型构建器使用页面内确认，保留取消草稿替换/删除。
- 查询支持严格大于/小于，服务与浏览器语义一致。
- gis_model catalog 提供图结构格式；保存前校验，生成草稿不自动执行。
- gis_task(action=list, search=名称) 检索当前工程历史任务；gis_result(save_map=true) 直接下载已登记地图文件到工程工作目录，返回真实路径，避免扫描磁盘。
- GeoAgent skill 按任务有目的地读取和调用工具，明确 CRS、分辨率、引用和成果核验；提示规则不保证模型完全遵循。

Windows 包：E:/geospace/releases/geospace-dsh-gis-0.1.37-win32-x64.tgz。安装不会改写用户 Desktop 配置或默认模型，QGIS/GeoServer/PostGIS 仍需可选外部环境。

## 0.1.33 DSH 0.2.1-rc.2适配

对应2026-10-17构建的新版Desktop，更新Cordis/Schemastery兼容约束及DSH工具/插槽SDK。工作台内嵌对话适配新版语义草稿持久化，保留GIS引用，修复引用菜单被滚动区域裁切；旧草稿引用恢复按会话过滤事件并转换已有引用的坐标。仍支持DSH 0.2.0-rc.2的普通文本草稿绑定。安装前完全退出DSH及托盘，安装后重新打开。

本包承接G1：工程菜单支持旧CCB version=1 JSON，恢复视角、图层顺序/可见性/样式，缺失矢量/栅格通过原文件重绑定，WMS定义先断开后重连。旧JSON不含原始数据，不会直接读取其中的任意旧路径。分析菜单新增Python GIS环境、脚本、输入顺序、日志及人工确认。报告/GeoJSON/GeoTIFF成果可继续在工程中使用；当前用户权限下的独立任务进程不是OS沙箱，不提供在线pip安装。最多8个输入/128MiB、120秒、32MiB空间输出。Python归分析与制图子系统，仍是主组件+8个粗粒度子系统。

具体Web、运行包与版本验证见docs/阶段G2-DSH新版适配.md；主模型仍使用用户DSH配置。更新包不改写Desktop配置或默认模型。

## 0.1.31 跨平台内置GIS核心（历史记录）

同一版本按win32-x64、linux-x64、linux-arm64、darwin-x64、darwin-arm64分别发布tgz；只安装与DSH宿主操作系统和CPU一致的包。Linux要求glibc 2.28+（不支持Alpine/musl），macOS要求15+。Web使用服务器所在平台的运行包，浏览器设备无需安装Python；macOS两架构分别提供Intel和Apple Silicon原生依赖。用户端不执行pip，不借用开发环境或用户site-packages。QGIS、PostGIS、GeoServer继续是可选外部引擎。

构建：npm ci、npm run build；在具备pip的构建环境运行python scripts/build-runtime.py --platform linux-x64（或其他目标），再node scripts/pack-runtime.mjs linux-x64 输出目录。runtime各平台lock固定解释器与47个wheel摘要。POSIX使用python-build-standalone 20261013 / CPython 3.14.8，Windows使用官方3.14.4嵌入式包。独立打包器保留执行权限并包含符号链接对应的实际文件，避免npm丢失解释器或共享库。各平台最低系统要求在启动前检查；不兼容时可改用受支持系统或显式配置外接服务。

原生验证从tgz解压到新路径后执行，检查解释器及全部核心原生模块均来自包内，再执行真实Shapefile/TIFF导入、服务缓冲/栅格统计/制图及停止重启保持。具体已验证平台、CI与Web证据以仓库docs/阶段F3-跨平台GIS运行包.md为准；CI通过不代替各平台Desktop交互验收。

## 0.1.30 内置GIS核心运行时（Windows x64，历史记录）

完整包包含CPython 3.14.4、固定GIS依赖、PROJ/GDAL数据和后端代码。安装后由插件启动、检查就绪并管理停止，无需系统Python、pip或WSL；首次启动不会在线安装依赖。默认工程目录为用户主目录下.geospace/gis-data，插件升级/禁用不会删除工程和原文件。状态窗口显示“插件内置 · 自动管理”、版本、实际临时端口、数据目录和运行日志。启动中自动等待；失败可点击“重新连接”再次启动。

新安装没有backendUrl时自动使用内置服务。已有backendUrl或GEOSPACE_BACKEND_URL继续外接原服务；要切到内置，在主组件配置将serviceMode设为bundled，GEOSPACE_BACKEND_URL环境覆盖仍优先。先将旧服务工程保存为工程包，再切换并打开工程包；不自动移动WSL数据库。serviceMode=external显式外接已有服务。不同管理profile选择独立dataDirectory；同一数据目录禁止两个内置服务同时打开。

关闭主组件或退出宿主会停止内置服务，已保存成果保留，后台任务按原租约机制恢复；外接服务不由插件终止。QGIS、PostGIS和GeoServer仍按需连接独立引擎/服务；内置包包含其接入模块。其他操作系统当前使用已有服务，独立Linux开发runtime仅用于Web生命周期验证，不进入Windows交付包。Desktop由用户自行更新；本轮不修改其配置或默认模型。

构建完整包：npm ci、npm run build，再使用具备pip的构建环境执行python scripts/build-runtime.py，最后npm pack。runtime/win32-x64.lock.json固定解释器和全部wheel摘要；包中保留CPython许可证及wheel的dist-info/licenses。构建器首次需联网，用户使用内置GIS核心时不下载环境。发布前必须运行原生verify_bundled_runtime脚本。

## 0.1.29 原生功能组件

在DSH侧栏打开“插件 → GeoSpace GIS → 包含的组件”。一个组合包提供主工作台和8个按功能大类划分的扩展：分析与制图、数据库、GeoServer、QGIS、在线数据源、模型构建器、GIS助手、三维地图。缓冲区、坡度、NDVI等算法留在工具箱，不单独占管理开关。主组件包含工程、图层、文件、绘制、工程包和统一任务网关。无需另装8个包，各组件有中文名称和说明，默认全开。

开关由DSH profile持久化，影响该profile的所有会话。每个大类统一启停所属能力：数据库管理PostGIS，GeoServer同时管理WMS接入与发布，在线数据源管理要素服务与STAC。Host同步到GIS服务后，关闭的能力从工具发现/搜索/模型目录移除并拒绝新操作；已有任务、模型续跑、地图图层及成果保留。关闭助手会卸载其Host工具、系统提示、工程绑定及引用入口；三维关闭临时按二维显示，保留原相机。关闭主组件撤销工作台，子组件等待主组件。窗口入口在数秒内响应原生开关，服务端在新操作前检查状态。

需GIS服务0.15.0或更新版本。0.1.29原包仍不包含Python运行时；0.1.30的Windows完整包见上节。QGIS/GeoServer/PostGIS保持外部可选。一台个人GIS服务对应一个管理profile；不同profile需要独立服务与数据目录。用户Desktop配置和默认模型不由更新包改写。

## 固定验证版本

- DSH：0.2.1-rc.2（当前用户Desktop对应版本）；保留0.2.0-rc.2兼容分支。
- 当前SDK：Cordis 4.0.5、Schemastery 3.18.5、dsh-tools/ui-slots 0.2.1-rc.2；Cordis/Schemastery允许同minor补丁，DSH工具限定两个已核对版本。
- Node.js 24；共享宿主React；OpenLayers 10.11.0 + Proj4 2.20.9（二维EPSG）+ MapLibre GL 6.11.2（三维地球）
- GIS服务：Python 3.12及仓库backend/requirements-dev.txt

## 构建和本地安装

在插件目录执行npm ci、npm test、npm run build、npm pack。Desktop 请通过 DSH 的“插件 → 添加插件”安装生成的 tar 包；Desktop profile 由应用管理。独立 Web profile 可使用公开 CLI：

    DSH_HOME=/path/to/isolated-dsh-home dsh plugin --profile web add /path/to/geospace-dsh-gis-0.1.30.tgz

插件配置模板默认连接http://127.0.0.1:8768；按DSH配置机制修改backendUrl。C1仅接受本机HTTP origin，不接受凭据、任意服务URL或路径。当前GIS服务仅供本机使用，远程部署需在后续接入适配层加入身份与资源权限，不能直接向公网暴露该端口。

在仓库根目录启动独立服务：

    GEOSPACE_STATE_DIR=/path/to/gis-state PYTHONPATH=backend .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8768

DSH Web启动后点击“GIS工作台”，新建工程、导入矢量或栅格文件，打开分析工具，提交任务。完成的空间成果成为图层；关闭工具窗或停止观察不会取消任务。在右侧“GIS助手”直接使用宿主原生会话，不自动跳转页面。主模型在DSH中独立配置；Jev不参与必需主流程。不要把密钥写入本插件、前端或Git。

## 0.1.27 GeoServer发布管理

GIS服务需0.14.0。“数据 → GeoServer 发布管理”连接已有GeoServer、新建/选择工作区、上传单个Shapefile ZIP，或选择当前工程已连接的PostGIS表发布。发布后回读实际要素类型和图层；选中目录图层后可“添加 WMS 到地图”。管理员密码只保留在GIS服务内存，断开或服务重启后需重连；表单提交后清空密码。认证WMS复用现有二维/三维显示和图片代理，不向前端传递密码。

ZIP最大16MiB、解压合计32MiB，仅一个同名SHP/SHX/DBF及实际PRJ等组件；保持原始投影，当前要求可识别EPSG。不接受服务器任意文件路径。PostGIS需单注册geometry列、主键和一致的已知SRID；GeoServer必须能按同一主机/端口访问数据库。发布前需勾选同意转交数据库凭据，GeoServer将自行保存该连接；GIS任务、模型与工程包不保存密码。

不覆盖已有存储。发布结果不明时保留阶段回执；同请求只继续已确认身份的存储，否则要求人工核对，不能通过改重试标识接管同名存储。关闭窗口或中断等待不撤销服务端已经执行的操作；重新打开请刷新目录核对，未确认存储不会自动删除。下架需输入完整workspace:layer，仅非递归删除该图层及要素类型，保留源表、源文件和datastore，图层组引用会阻止删除。

默认GeoServer仅允许localhost/127.0.0.1/::1。远程服务由GEOSPACE_GEOSERVER_HOSTS列出允许主机并使用HTTPS，不跟随重定向。GeoServer为独立服务，不包含在tgz内；本轮在隔离GeoServer2.28.2/PG18.6/PostGIS3.6.2上验证。工程包只保存无凭据WMS定义，打开后到发布管理连接同一服务；下架的地图引用会标记不可用。

gis_source新增geoserver_list/geoserver_workspaces/geoserver_layers/geoserver_wms_info只读动作。Agent不接收管理密码，也不能直接发布或下架；这些写操作由发布窗口明确执行。GIS逻辑工具仍35项、浏览器11项、Agent桥接工具11个。

## 0.1.26 WMS地图服务与实时矢量分级

GIS服务需0.13.0。“数据 → GeoServer / WMS”连接公开HTTPS服务、读取和搜索命名图层、添加在线地图、断开和重新连接。支持WMS 1.3.0/1.1.1及二维/三维地图；图层样式面板提供服务样式和透明度。WMS是渲染后的地图，不提供可分析要素或原始像元，没有波段和属性表。工程包只保存来源定义，打开后先断开，需主动重连；本地数据仍可正常使用。gis_source提供wms_list/wms_connect/wms_add/wms_reconnect/wms_disconnect，仍共11个Agent桥接工具。

选中矢量图层后点击“样式”，选择“按数值字段分级”：等间隔或R-7分位数、2–9级、三种色带及无数值颜色，地图和计数图例即时更新并自动保存。字符串、布尔值和空值不按数值参与分级。二维和三维共用分级模型，切换回单色即可取消分级。当前视图PNG包含地图着色，HTML图例不随画布导出；带版式图例请使用专题制图工具。

默认公开WMS演示为terrestris；公共演示可能限速或超时，单瓦片502仅重试一次，持续失败可在连接窗口刷新/重连。自有公开服务需由GIS服务的GEOSPACE_SOURCE_HOSTS允许；此变量显式设置时替换默认白名单。当前不接收登录参数、私有服务凭据或任意代理URL。GeoServer REST发布/删除/workspace管理另行实施。

## 0.1.25 工程恢复与遥感像元

GIS服务需0.12.0：缺源图层可通过“选择源文件…”或“重新绑定”恢复，保留图层ID/名称/顺序/样式。数据菜单的“STAC 遥感影像”支持工程独立目录、小范围COG按需读取、真实红光/NIR组合与后续NDVI；保留NoData和校准信息。当前支持稳定ETag的公共HTTPS TIFF/COG，每资源64MiB/合计128MiB传输、最多1048576像元/4194304通道像元；多资源需同网格，超限请缩小范围。工程包保存的是已导入像元，不依赖原在线地址。gis_source增加stac_search/stac_list/stac_import，仍共11个Agent桥接工具。

## 当前接口

主Agent注册gis_status、gis_projects、gis_context、gis_source、gis_tools、gis_qgis_tools、gis_model、gis_run、gis_task、gis_import_geojson、gis_result。工具目录和参数取自GIS服务；gis_run提交持久Task并短时观察，长任务用gis_task继续查看。自然语言内容与工程元数据分别提交；上下文绑定实际Agent实例，不把全工程数据混入提示。

客户端通过DSH认证后的精确路由/api/geospace/request访问允许的GIS操作，不占用宿主通用RPC拦截器。浏览器预览、矢量属性、结果导出与地图状态使用共同Project/Layer/Resource/Task协议。

## 验证状态与限制

已验证插件实际装载、公开defineTool编译、匿名请求401/认证请求200、路径限制及metadata上下文，真实GIS缓冲区由独立任务服务完成。自动测试与打包通过。

本机 Desktop 已显示旧版工作台与在线服务。0.1.12 包含新建工程原生表单、DSH主题、源CRS纠正/几何修复、直接Shapefile组件、多EPSG地图显示及可调/隐藏面板；新版实际视觉、地图操作和PNG落盘由用户安装后验收。主模型真实自然语言执行、插件禁用/重装生命周期、桌面及手机实机也未计作通过。工具参数面板正在补全，当前尚未迁移全部CCB GIS功能；QGIS目录和米制缓冲双实现已接入；制图、受控通用QGIS与PostGIS已接入；复杂算法参数、GeoServer与其余GIS行为继续逐项补齐。

Cartography: map.thematic / map.raster expose classified vector and calibrated raster layouts, four formats, offline Natural Earth context and project-owned overlays. Map previews and downloads stay behind the authenticated gateway. CJK labels require an installed font; no system fonts are redistributed.

QGIS Processing: installed native algorithm help supplies controlled parameter windows. qgis.run binds current project vector/raster resources and returns typed spatial results; scripts/expressions/database/file parameters are not implicitly enabled. Catalog counts remain metadata counts.

When a local port is occupied, launch the dedicated GIS service on a free loopback port and set GEOSPACE_BACKEND_URL for the DSH process. This explicit environment override passes the same loopback-origin validation; it does not grant remote proxy access.

## PostGIS 数据库

工作台“数据库”打开独立窗口：新建/重新连接、断开、刷新和搜索空间表、字段/主键/SRID/范围、只读 SQL 与空间导入。密码只在 GIS 服务父进程内存保存，服务重启后需重新连接；不进入 Task、Run、Agent 上下文、前端持久存储或 Git。主模型仅引用工程拥有的 connection ID，使用 db.status/db.tables/db.table_info/db.query/db.export。

默认只接受本地主机，远程数据库由服务进程 GEOSPACE_DB_HOSTS 显式列出主机名；请使用只读数据库账号。重连保留连接 ID 和数据库身份，改变主机/库/账号/SSL 模式请新建连接，避免排队任务指向其他库。原型不管理数据库建表、写入或账号授权。

查询限定单条 SELECT，常用聚合/空间函数和受限类型转换，禁止写 CTE、系统表、锁、外部函数及多语句；不代表完整 SQL 或数据库操作系统沙箱。事务只读、5秒语句/1秒锁等待，单结果2MiB，查询最多1000行、空间导入最多10000要素；达到行数上限会明确标记截断。带重复列名的查询需要别名。

空间导入变换为WGS84并生成持久图层，记录连接版本与结果快照hash。未知SRID需要显式提供原始坐标系，混合SRID拒绝导入。目前仅选择单个注册空间列的表；外部认证、多空间列选择和大规模流式导入另行验收。返回GeoJSON采用下载资产，不要求模型填写服务器任意文件路径。

开发者可用两个私有测试配置运行真实PostGIS回归：GEOSPACE_TEST_POSTGIS_ADMIN_CONFIG、GEOSPACE_TEST_POSTGIS_CONFIG；测试只允许名称以geospace_test开头的隔离数据库。CI自建PostGIS服务及只读角色，不读取用户数据库配置。

工作台菜单按工程/数据/分析/制图展开。属性表显示全量要素，字段排序与虚拟行滚动不改变数据；底图可切换OSM/空白并保留视图。当前视图PNG与专题地图产物导出分开：前者等待最新图层预览与地图idle，工程切换会取消，不能用未加载栅格的画布冒充完整导出。上述UI代码与状态测试已通过，浏览器交互/下载落盘仍需验收。

### DSH appearance

The workbench inherits the host font and appearance. Its surfaces, labels, borders, controls, hover states, status colors and radii use the official DSH --dsw-alias-* and --dsw-radius-* tokens, matching the installed Button, Input, MenuSurface and Modal primitives. No separate GIS dark palette is forced; the host controls light and dark modes. If tokens are unavailable, CSS system colors provide a neutral fallback. Layout sizes and resize behavior are maintained separately in the workbench layout stylesheet.

0.1.12 import limits: uploaded file/components total 16 MiB; JSON envelope 24 MiB; normalized vector data 64 MiB (GEOSPACE_MAX_DATASET_BYTES can reduce this), with existing feature/geometry limits. Shapefile requires same-name SHP/SHX/DBF and available PRJ/CPG. Missing CRS, erroneous declared CRS and invalid topology are separate cases; correction and repair require explicit choices and preserve provenance.

## 0.1.13 栅格显示、地图稳定性与大 TIFF

栅格样式独立于矢量：单波段、RGB 波段组合、灰度/色带、最小最大/2–98%/手动拉伸、Gamma 和透明度；原成果预览保留原工具选定的波段。显示设置保存到工程，NoData透明，源像元不被显示拉伸修改。显示统计明确使用最多512×512采样。

视图保存、平移缩放、透明度、显隐和图层排序复用现有地图源；仅资源/波段显示发生变化时准备并替换对应图层，失败保留旧预览并阻止错误PNG导出。比例尺在地图下方状态栏，与EPSG显示并列。

TIFF现在走最高1GiB的4MiB分片上传，保留完整原文件、原尺寸和校准；其他普通文件/组件仍使用16MiB通路。上传有偏移与重试检查、校验值、取消和24小时闲置清理。大TIFF有界显示，不把预览替代定量分析；超过现有数组预算的算法仍需裁剪/分块。图层导出原TIFF走认证后的流式下载，不经过32MiB JSON二进制封装。

1094后端、116插件检查与build/pack通过；89MB Landsat和432MB DEM真实分片API导入/预览及原文件/像元一致性通过。Desktop波段切换、地图拖动观感、比例尺与原文件下载落盘仍需用户安装后验收。

## 0.1.14 世界循环、坐标系选择与三维地球

世界副本共用规范位置：经纬度、投影XY与绘制输入始终转换到同一主世界；二维矢量wrapX，栅格先重投影至当前CRS再绘制相交世界副本。拖动结束后才归一视图中心，连续跨日期线不打断惯性。区域投影不套用全球循环，适用区和分析单位保持明确。

坐标系窗口提供地理/投影两类本地EPSG目录、名称/编码搜索、分页、单位、地理基准和适用范围；额外网格、非度角度单位及浏览器不支持的投影方法显示不可选。主世界的坐标信息与WGS84经纬度分别显示，不重新标记源数据。

顶部“视图”可切换二维地图/三维地球，支持旋转倾斜、按窗口大小显示全球、正北俯视。三维与二维共用工程图层、栅格样式、拾取、绘制和PNG导出，camera持久化；三维显示WGS84，返回二维通常保留原CRS。若三维位置超出原二维CRS适用区，明确提示并退回WGS84二维地图。当前三维为球面底图与现有空间图层，未接入DEM地形、倾斜摄影或三维建筑服务。

窗口共用拖动控制器：工具、QGIS目录/运行、制图、导入、数据库、绘制、地图预览、新建工程、坐标系、分析工具箱及要素信息可拖标题移动；方向键/Shift可移动，关闭/取消清理捕获，面板或视口缩小时保留窗口在可见区域。

1121后端检查（1106全量非数据库项＋15真实PostGIS）、141插件检查、73原Web检查和两前端build通过；独立本机Chrome离线实测Globe/WebGL2、4326/3857世界副本、矢量＋栅格、点位拾取、PNG与反复切换清理通过。此证据不代替DSH真实视觉与鼠标验收。更新后必须完全退出DSH（包括托盘）再打开，Host白名单与客户端才会同时载入新版。用户模型/配置未改。

## 0.1.15 工作台内 GIS 对话

右侧助手复用DSH公开conversation.content Factory的embedded variant，显式SessionProvider绑定当前GIS工程的会话。原生Chat/Composer负责流式内容、工具卡片、排队/插话/停止、审批和追问；普通发送保持地图工作台，只有“完整会话”按钮主动打开原会话。使用已有DSH模型配置，没有新增模型SDK或复制密钥。

每工程记住默认会话ID，恢复前核对存续/归档/子会话和工作目录，避免串到其它工程或普通聊天。快速切换共用在途创建，关闭本地载入会释放引用；切到图层样式或隐藏右侧栏仍保持对话挂载。GIS任务/成果折叠区继续定位、下载和取消。停止Agent与取消已提交的GIS后台Task是两个独立操作，Task仍可在成果区取消。

Host在每次模型请求组装时刷新该Agent的工程metadata；普通会话不额外取数，宿主抑制runtime context时不恢复它。数据源内容/像元和数据库密码仍不进入该上下文。会话scope或工程变更导致刷新不安全时明确失败，不能拿旧快照继续推理。

157插件自动检查、公开DSH SlotCore真实注册契约与build/pack通过；测试覆盖范围是会话归属、竞态/引用清理、工作台不跳转/隐藏不卸载、scoped embedded Factory调用、metadata刷新与失败。真实DSH Desktop视觉、流式内容/审批/追问交互、用户默认模型自然语言任务闭环待安装后验收；未调用用户模型或改变配置。更新后完全退出DSH（包括托盘）再打开。


## 0.1.16 地理处理模型构建器

打开“分析 → 模型构建器”。左侧添加输入、工具与输出；选择输入图层和工具参数，点击/拖动输出端口到下一步输入，输出节点填写成果名称。窗口、节点和面板均可调整；窄窗口通过工具库/参数按钮切换。先保存，再检查和运行，图中错误会定位节点；工具的真实输入 schema 和矢量/栅格端口由服务目录提供。

模型保存属于工程，使用修订版本防止覆盖另一窗口的修改。JSON 导入后必须重新选择输入图层，文件是 GeoSpace version 1 图，不承诺兼容 GeoLibre 的模型文件。上限 256 KiB、64 节点、128 连接、每工程 100 个保存模型和 4 个同时运行的模型。Python 导出使用标准库调用同一 REST 协议；默认地址 http://127.0.0.1:18768，可用 GEOSPACE_URL / GEOSPACE_PROJECT 修改。不得把模型凭据放在导出图中。

运行会冻结图、资源引用和工具版本，按依赖创建现有 GIS Task。中间成果保留在任务记录，但仅输出节点新增地图图层；统计和制图输出可下载。关闭窗口不取消计算，取消按钮显式停止后续步骤和活动子任务；服务重启由现有 worker lease 恢复。GIS 助手的 gis_model 只提供目录、查询、检查和保存草稿，没有执行动作，由人检查后运行。

首版 23 个核心工具可进入画板；QGIS 通用算法的动态/多输出端口、数据库连接节点、循环/条件/迭代器未接入。QGIS 和 PostGIS 现有独立工具窗口继续可用，数据库数据先导出工程图层再建模。完整 Desktop 主模型对话、草稿生成与真实研究数据验收仍待用户安装，不把浏览器合成环境当作实际 Desktop 通过。


## 0.1.17 共同检索与服务检查

工具的中文名称、说明与检索别名由共同GeoToolSpec声明，助手gis_tools和工具箱使用POST /v1/tools/search；支持中文任务词、混合表达与多步骤候选，未知请求返回空候选。扩展模块自行声明localizations，无需修改DSH搜索代码。当前为确定性lexical-v1，尚未接Jev重排。

“工程 → GIS 服务检查”显示地址、GIS/插件版本、存储/依赖和可选引擎。Host新增gis_status只读工具；检查有明确超时，旧服务、协议缺失、登录失效与未重启插件会给提示，服务未就绪时禁止初始化写操作。需要GIS服务0.5.0 / 协议1，旧/错误地址不默认为可用。

本机服务入口为scripts/gis_service.py：doctor/start/serve/status/stop，明确port/state-dir，受管理启动核对实例并避免重复，停止只操作匹配的实例。tgz仍仅包含插件，不包含Python/QGIS；详见仓库docs/本地GIS服务运行与诊断.md。服务/插件必须同时更新，用户默认模型与DSH配置不由此包改写。

## 0.1.19 浏览器 GIS 计算

“分析 → 常用分析工具”中的缓冲区、空间与属性查询、区域裁剪默认选择“浏览器 · 无需 QGIS”，也可切换 GIS 服务；缓冲保留 QGIS 服务选项。浏览器使用随包发布的 JSTS 2.12.1 / Proj4 2.20.9 Worker，不在运行时从 CDN 下载引擎。

先“运行分析”，查看要素数量和计算坐标系，可直接下载完整 GeoJSON；“保存到工程”将成果加入图层和任务记录。保存失败不丢计算结果，重试去重。取消计算或关闭窗口会终止 Worker；刷新会丢失尚未保存的临时结果，已保存成果可重新打开。算出结果不代表已保存。

本轮限输入总计 8 MiB、输出 8 MiB、10,000要素、100,000顶点，缓冲最多1,000来源、100 km和单UTM分带/半球，计算最多30秒。区域裁剪只接受面掩膜；浏览器相交仅处理二维坐标，含高程数据请选择GIS服务。保存依赖GIS **0.7.0**，需要插件更新后完全退出DSH（包括托盘）再打开，使Host网关加载新接口。

已在独立DSH Web验证三工具及后端停止时的缓存数据计算/下载、恢复保存。工具协议共用现有版本；成果标记client_computed_structurally_validated，服务校验工程归属/资源版本/结构/拓扑，未在服务重算。主Agent与模型构建器仍由服务端执行；WASM工具库、浏览器栅格和纯离线工程后续推进。开源依赖声明见THIRD_PARTY_NOTICES.md。

## 0.1.18 工程数据入口与原生文件引用

工作台“数据 → 在线要素服务”支持 OGC API Features、ArcGIS FeatureServer 和在线 GeoJSON。连接按工程保存；完整查询快照、来源及图层一次提交，重复请求去重。查询范围为 WGS84 西、南、东、北；超过要素上限拒绝导入，请缩小范围。服务继续使用公共 HTTPS 主机策略，不接受任意内网地址或 URL 凭据。

GIS 助手现在显式加载 DSH 原生文件、附件、上传展示和 @ 引用模块。输入 @ 检索工作目录文件；输入框“＋ → 文件”选择本地文件，Web 上传至独立 Host，Desktop 使用其原生路径桥接。普通附件不会自动成为 GIS 图层；空间文件仍通过“添加矢量 / 栅格文件”导入。

“引用工程数据”提供当前工程的图层和分析成果，发送前校验所属工程及资源版本。聊天中显示简洁引用名称，资源 ID、版本、字段、波段和来源放入绑定会话的模型上下文。重启恢复草稿通过公开的原生引用事件和编辑修订守卫，不覆盖后续输入；失效引用保留草稿并提示重新选择。大栅格的工程上下文只读取描述信息，不加载像元 BLOB。

组合版本：DSH 插件 0.1.18 / GIS 服务 0.6.0。安装后完全退出 DSH（包括托盘）再打开。独立 DSH Web 验收使用另一个 DSH_HOME 和 GIS 状态目录；实际 Desktop 模型配置、密钥和用户 profile 未改。主模型五类任务实证、STAC 像元链、跨机器重绑定、Jev 消融及手机实机仍是后续工作。


## 0.1.20 浏览器矢量工具扩展

常用分析工具共35项，其中9项可在浏览器中计算。新增逐要素质心、全局凸包、全局外包矩形、多部件拆分、多边形全局融合、多边形差集。凸包、外包矩形和拆分使用固定版本GeoLibre WASM 1.5.9，其他六项使用JSTS。服务端Agent与模型构建器也能按同一逻辑工具协议调用新增六项Python实现。

WASM二进制随插件打包，首次使用通过DSH已认证连接加载约24 MB；按SHA-256校验，成功后仅在当前页面缓存，取消或失败后可重试。每页最多运行一个WASM任务，30秒计算时限，结束时销毁Worker；不依赖CDN、本机QGIS或sidecar。输入/输出均限8 MiB、10,000要素、100,000顶点。新六项只接受二维WGS84平面几何，不输出米制面积或距离；凸包非空输入须能形成面，外包矩形须有正宽高，融合和差集只接受面。融合不做字段分组，融合结果属性为空；其余逐要素操作保留完整JSON属性和来源。

安装本包后需GIS服务0.8.0，完全退出DSH（包括托盘）再打开，以加载Host内置引擎资源接口。已有C5工程与三工具协议兼容。保存仍需GIS服务；暂存成果先计算、可下载，再显式保存。主助手与模型暂时在GIS服务执行，浏览器栅格和纯离线工程尚未接入。

上游清单1065项不等于本项目已开放工具数。针对质心、退化凸包和孔洞融合的语义差异，只开放上述已核对映射。构建会检查二进制大小与SHA-256，许可证见THIRD_PARTY_NOTICES.md。开发核对可执行node scripts/probe-operations.mjs，输出21组固定合成输入的真实浏览器引擎结果。


## 0.1.21 浏览器栅格分析

统一目录35项，浏览器可执行11项。归一化光谱指数支持NDVI/NDWI/NDBI的明确波段选择；InSAR规范化要求明确形变量类型、单位、参考基准和LOS方向。读取完整分辨率真实波段、原始有效掩膜与一次标定后的有界像元，浏览器Worker计算并输出可直接下载的Float32 GeoTIFF。首次读取和保存需要GIS服务0.9.0，已加载的同版本输入可复用，不需要QGIS。最多262,144像元、2个选中波段、标准北向EPSG网格；超限可裁剪或切换GIS服务。保存按源版本和网格校验，并原子记录成果、任务、来源。主助手与模型仍在GIS服务执行，纯离线工程尚未接入。安装后完全退出DSH（包括托盘）再打开。


## 0.1.22 助手与模型的浏览器执行

11项浏览器工具接入统一持久任务。助手选择浏览器实现后，在工作台上方的待执行任务中确认运行；也可取消或显式改用GIS服务。模型节点可选择执行位置，运行模型后当前工作台接续浏览器步骤，支持与服务节点混合、复用中间成果，仅输出节点加入地图。工作台关闭后保留未完成任务，重新打开可继续；同一任务采用租约和幂等提交，不重复发布。超预算输入可在原任务上切换到GIS服务。需要GIS服务0.10.0；安装后完全退出DSH（包括托盘）再打开。


## 0.1.23 三维导航收纳

移除地图左上角的三维说明横条。全球视图改为地球图标，与放大、缩小和正北俯视指南针共用右上角导航栏；悬停查看操作说明，坐标系信息保留在底部状态栏。图标使用DSH主题文字色，支持键盘焦点和中文无障碍名称。GIS服务继续使用0.10.0。


## 0.1.24 工程图层快照包

工程菜单可保存和打开自包含.geospace.zip，携带当前矢量/原始TIFF、分析成果快照、图层顺序/名称/显隐/样式及二维三维视图。打开时创建新工程，保留CRS、波段、NoData、标定和单位，支持同请求重试去重。数据在浏览器和Host间直接流式传输，不将大文件整体转base64；最多100图层/100资源，包及展开总量2GiB，单TIFF1GiB。

需要GIS服务0.11.0，较旧服务的工程包菜单保持不可用。工程包不包含DSH会话、任务/模型历史和连接密码，在线/数据库数据只携带已导入的快照。缺源重绑定、旧CCB工程和WMS仍是后续增量；本包不代表47项全部迁移完成。安装更新后完全退出DSH再打开。


## 0.1.34：本机 QGIS 路径

内置 GIS 核心不包含完整 QGIS。需要 QGIS 算法时，在主组件配置中设置 qgisExecutable 为宿主的 qgis_process 或官方启动脚本绝对路径。例如本机 Windows 为 E:/QGIS/bin/qgis_process-qgis.bat；Linux 为其实际 qgis_process 路径。配置传入内置服务；外接服务仍由其管理员设置 GEOSPACE_QGIS_EXECUTABLE。WSL 访问 Windows 安装时使用 /mnt/e/QGIS/bin/qgis_process-qgis.bat。

工具目录加载成功不等于全部算法输入输出均已支持；以具体算法的执行参数说明为准。路径变更后重新加载插件，使内置服务使用新配置。本批未更改用户 Desktop 配置。


## DSH版本兼容（0.1.36）

已核对本机Desktop 0.2.1-rc.3，并在同版隔离Web验证。当前支持0.2.0-rc.2、0.2.1-rc.2、0.2.1-rc.3；CI对每个版本分别安装其真实工具与插槽包，执行插件测试和构建。没有以宽泛版本范围宣称支持未经验证的未来版本。

GIS复用宿主公开的会话、对话、文件引用与插槽接口，使用稳定data属性和自身CSS，避免依赖DSH生成的样式类名。旧版草稿镜像与新版语义草稿绑定均保留。内置GIS仍为0.17.1；本批无需迁移工程数据。

用户升级本地包后重新加载插件；若宿主仍缓存旧客户端，完全退出DSH及托盘再打开。仅DSH新版本自身新增的侧栏收纳/固定入口由宿主管理。

# E3 GeoServer发布管理

2026-10-16，接续E1/E2。Web优先，按接口/界面/真实服务验证与发布分步提交。

本轮覆盖旧CCB八项GeoServer能力：认证连接、工作区列表与创建、PostGIS表发布、单Shapefile ZIP上传发布、图层列表、WMS信息与加载地图、图层及要素类型下架。使用独立发布管理窗口，复用工程所属连接、现有PostGIS连接、WMS资源和认证图片网关；不提供任意URL、服务器文件路径或REST透传。

GeoServer密码仅保留在GIS服务父进程内存，重启需重连。PostGIS发布由人勾选同意后将现有连接的数据库凭据交给指定GeoServer持久化，GIS工程/任务/模型不保存密码。默认仅本机GeoServer，远程需服务允许主机并使用HTTPS。不静默覆盖已有存储；同一发布请求保留稳定标识、阶段及回读结果，失败不伪报成功。删除只下架所选图层和要素类型，不删除datastore、底层数据库表或源文件，不递归修改图层组。

实施顺序：

1. GeoServer REST适配器、工程所属连接、受控发布及持久操作回执；定向契约验证后提交。
2. DSH样式发布窗口、工作区/目录/两种发布/明确下架确认、认证WMS地图和工程恢复；Web交互后提交。
3. 隔离真实GeoServer 2.28.2验收（官方二进制+独立JRE，无系统安装），实际Shapefile与PostGIS发布及地图；完整CI、文档、更新包。

测试必须区分隔离契约、真实GeoServer和真实数据库；检查201空响应、权限/超时/部分发布、同请求重试、项目隔离、密码不落盘/不进Agent、已有存储冲突、图层组保护、服务重启后重连及当前地图/工程包行为。仅使用自建合成数据及隔离服务；用户原工程与DSH模型保持。

依据：[工作区](https://docs.geoserver.org/main/en/user/rest/api/workspaces/)、[数据存储](https://docs.geoserver.org/main/en/user/rest/api/datastores/)、[PostGIS示例](https://docs.geoserver.org/latest/en/user/rest/stores/)、[固定版本FeatureTypeController](https://github.com/geoserver/geoserver/blob/2.28.2/src/restconfig/src/main/java/org/geoserver/rest/catalog/FeatureTypeController.java)、[固定版本LayerController](https://github.com/geoserver/geoserver/blob/2.28.2/src/restconfig/src/main/java/org/geoserver/rest/catalog/LayerController.java)。真实结果和边界在各步骤完成后补记，不提前计为通过。

## 步骤1

GeoServer工程所属连接、内存凭据、REST适配、工作区、ZIP/PostGIS发布及回读、非递归下架和阶段回执已实现。未知/占用存储拒绝覆盖；POST/PUT接受201空响应；中断后同请求核对已确认的存储公开身份，不再次上传覆盖。若上传结果不明且没有身份回读，重试拒绝接管同名存储，明确要求人工核对；不会把开始创建当成拥有存储。GeoServer认证地图复用WMS资源/图片协议，工程包不含管理凭据，恢复后需人为连接同一服务。普通公共WMS通路保持独立。

82项关联后端检查通过，包含40项新契约与3项真实GeoServer/PostGIS链路：有投影的真实Shapefile上传、PostGIS表发布、非透明地图、工程包恢复/重连、原表保持及图层组引用阻止删除。运行环境是.state内的官方GeoServer2.28.2、独立JRE17与仅解压软件包的PostGIS3.6.2/PG18.6，没有系统安装。GIS服务0.14.0，Web实际交互与完整CI继续进行中；Agent仅增加目录元数据读取动作，不接收密码或直接执行发布/删除。

复查补充：修正上传未确认时同名存储可能被他人创建的接管问题；43项契约及3项真实GeoServer链路复验通过。完整本机回归1426项（含真实PostGIS/GeoServer）通过，新增存储身份案例再由最终CI核对。没有启动额外通用锁服务或改变发布范围。

## 步骤2 Web验收

独立DSH Web18770/GIS18769实测：新建验收工程、连接GeoServer18080、创建e3_web_1016工作区、文件选择器上传真实EPSG:3857三合成面ZIP、回读districts及加载2D/3D；另选当前工程已连接的隔离只读PostGIS15432/public.e3_points，明确勾选转交数据库凭据，发布并显示两点。输入完整名称下架该点图层后，数据库仍2行、datastore保留，另一个Shapefile发布仍正常。

实际重启GIS服务和DSH Web后，工程/地图来源保留，管理认证失效；通过图层提示重新认证可恢复健康地图，下架图层显示确切原因。多工作区时不自动选择第一个，切换目标GeoServer会清空数据库凭据转交确认。管理窗口和图片请求均经过宿主认证网关；gis_source四个新增动作仅读连接/工作区/目录/WMS元数据。

最终插件340项与构建通过；44项GeoServer契约（含HTTP参数错误不泄漏输入）通过。证据见docs/evidence/e3-web-publication.json及C:/path/to/geospace/releases/evidence/E3截图。Web使用自建合成数据与测试凭据，没有调用用户模型、访问用户原数据库或安装Desktop插件。完整最终CI和0.1.27包继续核对。

## 步骤3交付

方案cfa8561、后端7b23513、存储身份修复2591dd6、Web集成5468c93已分步推送。[CI 38833968083](https://github.com/IMosanI/geospace-gis-agent/actions/runs/38833968083)三个作业全部success：1427后端含真实PostGIS、340插件、73原Web及构建通过。CI未运行GeoServer，3条GeoServer真服务用例明确跳过；本机隔离GeoServer/PostGIS已实际通过这3条，不将它们计作CI通过。

安装包C:/path/to/geospace/releases/geospace-dsh-gis-0.1.27.tgz，9172196字节，SHA256 e17fbe9b6c9fae0c9f76a0d24f59b1769018f3d7c76ce0325cefea5ae4ec369c。7个成员与当前构建逐字节一致。原18768此前未监听，已备份原数据并通过Windows隐藏WSL会话恢复GIS0.14.0，Windows端ready=true，原14个工程ID全部保留；用户配置和默认模型未改。Desktop插件由用户自行安装，完全退出DSH（含托盘）后重开。

| CCB原能力 | 当前入口 | 验证 |
|---|---|---|
| connect | 连接/重连/断开API与Web凭据表单 | Web与凭据生命周期测试 |
| list/create workspaces | 工作区目录及显式创建 | 真服务+Web |
| publish_postgis | 工程数据库连接、表选择与凭据转交确认 | 真PostGIS/GeoServer+Web |
| publish_shapefile | 受控ZIP上传与原投影确认 | 实际EPSG:3857 ZIP+Web |
| list_layers | 工作区目录、搜索与刷新 | 真服务+Web |
| layer_wms_url | 无凭据WMS信息及认证地图引用 | API契约、2D/3D及包恢复 |
| delete_layer | 完整名称确认、非递归下架 | Web、原表/存储保持及组引用拒绝 |

八项是能力映射，不是直接装载原MCP实现：凭据与管理写操作放在人工窗口，Agent仅取得元数据。GeoServer/PostGIS是独立服务，不包含在插件tgz内；本轮测试依赖只放.state，无系统安装。当前ZIP限制单Shapefile、16MiB上传/32MiB解压及已知EPSG；PostGIS要求可复用的只读连接、主键及一致SRID。窗口关闭不撤销远端已执行操作；上传结果不明确时拒绝自动接管存储，应刷新目录并人工核对，源存储不自动清理。

本轮E3完成；完整GIS47项不整体标完成。下一阶段继续旧CCB工程文件兼容、Python GIS需求的受控实现方案和逐项差距核对，再做默认主模型五类任务实证与跨端实验；手机仍后置。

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

最终插件340项与构建通过；44项GeoServer契约（含HTTP参数错误不泄漏输入）通过。证据见docs/evidence/e3-web-publication.json及E:/geospace/releases/evidence/E3截图。Web使用自建合成数据与测试凭据，没有调用用户模型、访问用户原数据库或安装Desktop插件。完整最终CI和0.1.27包继续核对。

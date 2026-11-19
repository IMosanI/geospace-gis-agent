# Web-W3 在线矢量数据接入实施契约

日期：2026-10-03；基线c2cdeb2。Web优先，本轮完成两类匿名只读服务的发现、取数、快照、追溯与既有分析联通。子代理继续使用GPT-6.1 Sol。

## 本轮范围

连接器kind=ogc_features或arcgis_features。OGC API Features Part1默认WGS84经纬度顺序；ArcGIS FeatureServer查询使用f=geojson、outSR=4326、returnGeometry=true，并关闭Z/M。本轮不发送任意SQL/CQL、认证令牌或服务器文件路径。协议依据：[OGC Part1](https://docs.ogc.org/is/17-069r4/17-069r4.html)、[ArcGIS Query](https://developers.arcgis.com/rest/services-reference/enterprise/query-feature-service-layer/)。不宣称完整标准认证或已完成所有多源连接器。

默认允许主机：demo.pygeoapi.io、sampleserver6.arcgisonline.com；服务端GEOSPACE_SOURCE_HOSTS可配置精确主机名白名单，不提供HTTP修改白名单入口。URL只允许HTTPS/443、无用户名密码/查询/片段/控制字符/IP字面值，拒绝本地和私有地址。每次请求验证主机和全部DNS地址为公共地址，连接固定到已验证IP并保留原Host/TLS SNI与证书校验，重定向不自动跟随；分页只能在原主机、原items路径，不能转向其他资源。网络超时/错误信息规范化，不回显上游正文或凭据。

## 固定API与模型

- SourceCreate={name:string(1..200非空),kind,endpoint:string(1..2048)}；OGC endpoint为API根（例如https://demo.pygeoapi.io/stable），ArcGIS为FeatureServer根（例如https://sampleserver6.arcgisonline.com/arcgis/rest/services/Earthquakes_Since1970/FeatureServer）。未知字段拒绝。
- SourceCollection={id:string,title:string,description?:string,bbox?:[w,s,e,n],geometry_type?:string}。仅支持要素类集合/图层；描述/标题有长度限制，bbox仅在可明确表达WGS84时提供，不能把投影米值冒充经纬度。
- SourceRecord={id,name,kind,endpoint,created_at,collections:SourceCollection[],collections_truncated:boolean}。最多100集合/图层并明确是否截断；SourceCreate仅在发现成功后持久化。
- POST /v1/sources ->201 SourceRecord；GET /v1/sources ->{sources:SourceRecord[]}；GET /v1/sources/{id}->SourceRecord或404。注册与导入请求体上限16KiB。
- SourceImport={collection_id:string(1..128),name:string(1..200非空),bbox?:[w,s,e,n],max_features:int(1..10000默认1000)}；bbox正面积、有限经纬度，bool/字符串数值拒绝。无任意where/SQL/CQL。
- POST /v1/sources/{id}/import ->201 DatasetDescriptor；不存在source404，错误参数422，服务/数据错误502，超限413。必须先完整取数和校验后写数据集，不写部分成功快照。
- DatasetDescriptor增加source?:SourceProvenance|null（旧数据缺失仍能读取）。SourceProvenance={source_id,kind,endpoint,collection_id,query_bbox?:[w,s,e,n]|null,fetched_at:string,feature_count:int,page_count:int,complete:true}。数据内容SHA仍只取GeoJSON快照，数据/任务ID保持旧兼容。
- 产物GeoJSON只存规范FC+原features，不存未审查上游links等顶层字段。保留Feature IDs与属性；必须经过现有5MiB/10000要素/有效拓扑/安全数值校验。来源信息放descriptor.source。
- 数据集Run sources在远端快照存在source时增加origin，保留来源版本和原取数条件；本地导入不新增origin。Jev compact summary排除source，只发送已有派生字段/范围等，不附带连接元信息。

## 分页、完整性与资源

默认页面1000，最多10页、聚合响应5MiB，发现单响应1MiB。HTTP客户端10秒单次超时、总获取截止60秒。支持JSON/GeoJSON媒体；拒绝HTML/XML/非对象/上游error、非法计数/重复next/循环分页/重复有ID要素、超限和不完整响应；合法0条保存空FC。误差或服务变动导致数量不一致要失败，不假装完整。

max_features是完整查询的资源上限，不是静默截取数量。OGC检查numberMatched/numberReturned（若提供）、rel=next并追到结尾；声明数量与最终不符、限额到达而仍有next必须拒绝。若服务不提供numberMatched，分页结束定义为服务声明的范围完成，不能声称独立核实远端全部数据。

ArcGIS先读所选layer元信息，检查Query/GeoJSON能力、objectIdField及分页能力；以固定where=1=1+bbox取得count，超max立即拒绝。按受控OID升序、resultOffset/resultRecordCount取完；不支持分页且数量超单页限额时明确拒绝。最终唯一要素数须与count一致，exceededTransferLimit不能静默忽略；零count无需分页。

本轮不提供实时远程图层：获取并保存指定查询的本地快照，随后同一个DataRef供摘要、查询、缓冲和工作流使用。来源服务后来改变不自动改写旧快照。

## Web入口

沿用独立窗口风格，新增“在线数据源”窗口：选择kind/服务根URL/连接名，发现后显示集合；注册连接可在服务重启后列出；按集合、名称、可选bbox和资源上限取数。提供两个已核验示例的快捷填入，用户显式点击发现/导入。

返回的数据集加入同一目录，自动选择并显示真实图层/属性。旧工具窗口的独立来源不被强制改写，仍可在下拉列表选择新快照。Descriptor及输入字段显示快照来源/集合/条件/时间/完整标记。输入变化、窗口关闭/重置和选择其他目录时，晚到结果仍保存服务端但不抢走当前选择；保存连接与数据集刷新可重读。加载和错误不伪装成功。

kind切换或URL编辑清除不匹配的发现结果；按source.id操作，不能把另一个连接集合发往当前连接。此数据接入窗口不计入GIS分析工具数量。独立窗口ID=sources，标题“在线数据源”，尺寸约820×620；项目/数据菜单与浏览器面板可进入。

## 实际验收

OGC公开例：demo.pygeoapi.io/stable，obs集合，5条观察点。ArcGIS公开例：Earthquakes_Since1970/FeatureServer，layer0，可用加州bbox[-125,32,-114,42]缩小查询。这些是公开服务示例，记录来源与读取日期，不冒充本科正式研究数据。

检查：两类模拟与真实HTTP、分页/计数/循环/超限/恶意URL/重定向/DNS私有地址、0条、错CRS/非法几何/安全数值；无失败快照写入；重启source/dataset可查；Web发现→取数→地图/属性→既有工具真实计算；迟到导航不抢占；必要测试/构建/独立复查/CI，更新进度并commit/push。

## 文件所有权

backend worker：backend/（连接器、schema、存储、API、测试），不碰frontend/docs或.env/.state。frontend worker：frontend/（窗口、状态、API/types、来源展示、测试），不碰backend/docs。root：契约、样例与真实验收、文档、Git/GitHub；reviewer只读。DsDemo保持隔离。不得回滚同伴改动。

## 本机网络适配补充

2026-10-03实测系统DNS对公开示例返回198.18合成地址；这些地址仍被拒绝，不加入允许列表。服务配置GEOSPACE_SOURCE_DNS默认system，可显式选择google_doh，用固定Google HTTPS JSON解析器读取A/AAAA（64KiB、10秒、无重定向、证书校验、关闭EDNS子网信息），再要求全部结果为公网并固定连接。仅解析已配置服务主机，不修改系统DNS或用户.env。此公共解析和原主机TLS固定连接已真实验证。官方接口依据：[Google DoH JSON](https://developers.google.com/speed/public-dns/docs/doh/json)。

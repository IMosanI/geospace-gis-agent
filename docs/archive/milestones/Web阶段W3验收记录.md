# Web-W3 在线矢量数据接入验收记录

日期：2026-10-03；基线c2cdeb2。两连接器、本地快照及Web联通已通过验收并上传，实现提交`d9ce113`及GitHub自动检查均通过。

## 已交付

OGC API Features和ArcGIS FeatureServer通过统一SourceRecord/SourceCollection接口发现，以完整查询快照进入既有DatasetDescriptor/DataRef目录。新增在线数据源浮窗、公开示例预填、保存连接、集合/图层选择、bbox与数量资源上限，以及快照来源显示。四项GIS工具与任务图继续使用同一数据引用，不增加平台专属GIS分支。

API新增POST/GET /v1/sources、GET /v1/sources/{id}和POST /v1/sources/{id}/import。SourceRecord保存在SQLite；旧descriptor缺source仍可读取，GeoJSON内容SHA不受名称/获取时间影响。远端数据集Run.sources增加origin，Jev compact不发送来源连接字段。

## 实际验证

| 检查 | 证据 |
|---|---|
| OGC真实HTTP与Web | 公开pygeoapi obs集合，发现/导入均201；5条Point，地图/原属性与Feature IDs显示；快照可重读 |
| ArcGIS真实HTTP与Web | Earthquakes_Since1970/FeatureServer layer0，bbox[-125,32,-114,42]（加州及邻近矩形范围）；201取回42条Point |
| 既有工具复用 | Web对ArcGIS快照magnitude>=数值6查询得到22条；OGC快照bbox[-76,44,-74,46]筛到2条，产物引用做1000m融合缓冲得1条，计算EPSG:32618；摘要Run保存origin |
| 完整查询上限 | ArcGIS同范围max_features=10返回413，无新增数据集；不是返回前10条并伪装完整 |
| 合法0条 | 在服务要素范围之外的北极bbox[179.9,89.8,179.99,89.9]取回0条，201保存空FC，不定位虚构范围 |
| 关闭期间后台保存 | 浏览器取数后立即关闭Source窗；服务器保存42条新快照，当前选择仍为先前数据ID，窗口未重开 |
| 刷新与重启 | 后端重启后Source和Dataset原ID可取回；页面刷新后4个保存连接重读，选ArcGIS仍绑定layer0；旧快照内容保持不变 |
| 前端检查 | 56项全部通过（原40+16源控制器/helper），生产构建与diff-check通过；非所有场景均为自动DOM集成测试 |
| 后端与复查 | 312项全部通过（原199+113源测试）；GPT-6.1 Sol独立只读复查Go；测试不访问真实网络、密钥或运行数据库 |

源/快照证明ID：

- OGC API连接 `9a65fa55-225f-4dd0-8b03-26767b38a14f`，快照 `82403320-d7b0-47ff-8b80-1822a8d81004`，5条；Web连接 `34142bbe-7fc7-4f39-8790-874fa2962182`，Web快照 `3c4af3da-a948-4604-b233-cf409f8143e2`。

- ArcGIS API连接 `55457902-2f8f-4b61-8830-fefad155cdf8`，快照 `0aca3773-86ea-44e3-8fbe-95541f18362b`，42条；Web连接 `d609a5ad-fb38-416a-8fec-3b6302c4f791`，Web快照 `893aef1e-5909-431e-85aa-a91851a1ffa9`。

- Web阈值查询Run `453fd583-ed85-4578-9215-b7b558ec328a`；后台保存快照 `dd0ea530-654f-43c8-9d46-927d4736569e`。完整本地证据位于Git忽略的 .state/w3-qa-evidence.json。

本轮是真实公开服务读取与工程验证；示例包含历史观测/地震数据，不代表正式研究数据包已完成。完整标记表示协议与服务声明的该次查询已取完，不宣称独立核实远端所有数据。

## 复查修复与约束

分页现在保留原bbox/f/受限limit，拒绝改写查询、未知/重复参数及SQL/CQL/auth参数；下一页只限同主机同items路径。逐响应检查Content-Crs及body CRS，投影/冲突声明拒绝。正文read1与绝对时间watchdog覆盖慢滴响应头、分块framing、正文；TLS及DNS使用剩余截止时间。对应回归采用真实HTTPResponse/socketpair与注入DNS，无外部网络。

匿名HTTPS/443、精确主机白名单、全DNS地址公共性、验证IP固定连接、原Host/TLS SNI及证书校验、禁止重定向。注册/导入请求16KiB；发现响应1MiB、导入聚合5MiB、最多10000要素/10页、总60秒与单HTTP10秒；超限/错误在数据保存之前返回受控错误。有效拓扑、六类几何、WGS84、安全数值与本地导入规则一致。

本机系统DNS返回198.18合成地址，仍被拒绝；运行服务显式配置GEOSPACE_SOURCE_DNS=google_doh。固定Google解析器有A/AAAA、64KiB/10秒与证书验证，并拒绝任何私有结果，再固定连接真实公网IP。未修改系统DNS、用户.env或凭据；服务启动说明已更新。

## 界面证据

![在线数据源与实际地图](../../assets/web-w3-sources.jpg)

![在线快照接入原查询窗口](../../assets/web-w3-query.jpg)

## 范围边界

当前支持匿名OGC要素/ArcGIS FeatureServer的默认WGS84查询快照；发现的集合在取数时再次验证必须返回受支持FC，不支持栅格/记录集合。不是完整OGC认证、实时远程图层、通用SQL/CQL、认证连接、STAC/PostGIS/WFS专用连接器或开放LLM规划。默认主机列表可由服务端部署配置扩展，HTTP调用不能修改允许列表。移动/QGIS按Web稳定后推进。

公网服务短暂连接失败会返回规范化错误，可显式重试；本轮出现过临时网络失败，重试后实际取数通过。默认UI完整数量是资源上限，不是截断数量。已有MapLibre包大小构建提示保留。导出落盘沿用此前限制，不声称内置浏览器已验证完整下载落盘。

## 提交与同步

实现提交`d9ce113`已推送到私有仓库main；[Project checks / 37104380169](https://github.com/IMosanI/geospace-gis-agent/actions/runs/37104380169) 的backend/frontend均成功。文档补记同步同一main；数据快照、运行证据和凭据保持Git忽略。

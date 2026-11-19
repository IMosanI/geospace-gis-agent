# Web-W5 数据源适配验收记录

日期：2026-10-03。对应Web阶段W5数据源适配实施契约；新增第三项实际在线矢量来源协议，真实分析工具仍为四项。

## 实现

OGC/ArcGIS协议拆为独立适配器，GeoJSON静态文档新增发现与完整获取。OnlineSources统一管理注册查找、URL、预算、集合绑定、最终校验和来源，已没有协议kind分支。只读GET /v1/source-adapters列出三项1.0.0适配器；未知kind在访问网络前422，HTTP不能安装处理器。

SourceRecord与SourceProvenance保存可选adapter_version，旧记录缺省null，无数据库迁移。前端纯贡献提供标签、预设、提示与说明；未知后端kind明确阻止使用。text/plain仅在GeoJSON文档显式启用，原OGC/ArcGIS严格MIME和共用公网DNS/TLS/期限约束保留。

## 验证结果

| 项目 | 实际结果 |
|---|---|
| 后端全量 | **385项通过**，含344项基线与41项新适配器/共用守卫检查 |
| 前端/生产构建 | **65项通过**，含61项基线和4项新增贡献/控制器检查；构建通过；既有MapLibre大包提示仍在 |
| 独立复查 | GPT-6.1 Sol只读复查 **Go**；独立154项来源测试通过；3项共用边界修复并回归 |
| 实际GeoJSON完整快照 | 固定文件版本，HTTP200/text/plain、25793原始字节；**109城市点**，版本1.0.0 |
| bbox快照 | [-125,32,-114,42]得 **12条**；与完整文档独立逐点判断一致；API/Web内容版本相同 |
| 属性查询 | region=字符串West得 **46条**，API和实际Web一致，来源可追溯 |
| 上限/空集 | 109点完整查询max_features=10返回413且目录无新增；[0,0,1,1]得到0条合法快照 |
| 统一三步流程 | 查询San Bernardino→3km融合缓冲→城市相交得 **1→1→1**，CRS **EPSG:32611** |
| 原协议实际迁移回归 | 原保存连接重新取数：OGC **5条**、ArcGIS矩形查询 **42条**，均记录适配器1.0.0 |
| 刷新与服务重启 | Web刷新恢复6条连接，可选择GeoJSON的data集合和12点快照；服务重启后来源、109/12快照和流程原ID可读取 |
| 界面/diff | TUI、三预设、对应协议说明、来源版本、地图属性正常；控制台无error，diff-check通过 |

65项前端检查为辅助逻辑/控制器测试，不等同于65条浏览器E2E。测试隔离数据库；真实API/Web记录保存在Git忽略的 `.state/w5-qa-evidence.json`。

## 复查修复

- 受控扩展绕过HTTP生成数据时，下载预算无法限制内存结果；最终归一化快照新增绝对5MiB检查，不能提高通用数据上限绕过。
- 扩展返回101集合/未截断时，中央裁剪曾漏标志；现在同步补collections_truncated并检查布尔类型。
- 扩展返回11页/错误页数曾进入来源记录；统一检查严格整数0..10，非空至少1页；空GeoJSON/OGC允许1页，空ArcGIS允许0页。

整个静态文档在bbox筛选前验证；框外非法要素、部分响应提示、重复ID/JSON成员、错误CRS和安全整数溢出被拒绝，失败无部分快照。

## 数据与证据

公开验证文件：[leafmap固定版本](https://github.com/opengeos/leafmap/blob/8629c620422fb0159285872f0c9437002a4de689/examples/data/us_cities.geojson)，最后修改该文件的提交日期2022-03-13。历史示例用于连接与分析，不使用pop_max作为当前人口数据或正式研究结论。

Web来源：`2cf596c4-7d68-4822-937f-b937bb73e789`；完整快照：`4be0404f-d39d-4122-a477-9f32b984307e`；矩形快照：`9c1b1596-ad64-4f80-a0a9-ff626ac5b8ca`；查询：`bfa2f8e6-da08-48fa-9289-47b9f151e975`；流程：`a5dcee56-d522-4873-98a5-fc7d78d07714`。

![完整GeoJSON](../../assets/web-w5-geojson.jpg)

![属性查询](../../assets/web-w5-query.jpg)

![矩形快照](../../assets/web-w5-bbox.jpg)

## 后续范围与提交

三项均为在线矢量协议；STAC/PostGIS及遥感栅格未实现，不标记四类研究连接器全部完成。发现静态文档限1MiB，较大文件发现另行设计；认证、带查询参数URL、实时刷新和远程脚本不在本轮。

Jev仍负责工具选择，来源元信息排除测试通过，本轮未重做正式对照实验。手机实机和QGIS后置；下一阶段推进遥感资源描述与STAC接入。实现提交 `6fe15bc` 已上传；[Project checks / 37119479536](https://github.com/IMosanI/geospace-gis-agent/actions/runs/37119479536) 的backend/frontend均成功，对应实现提交。随后仅更新验收与上传记录，主分支同步。

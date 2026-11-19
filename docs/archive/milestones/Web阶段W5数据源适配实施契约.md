# Web-W5 数据源适配与 GeoJSON 快照实施契约

日期：2026-10-03。延续 Web 优先、黑灰 TUI 和受控模块扩展。

## 目标

将在线源的协议逻辑与下载/资源/产物基础设施分离，迁移 OGC API Features 和 ArcGIS FeatureServer，新增 HTTPS GeoJSON 文档适配器作为第三项实际接入实现。得到矢量快照后继续使用同一 DatasetRef、查询、缓冲、相交、摘要与工作流。

GeoJSON 结构参考 [RFC 7946](https://datatracker.ietf.org/doc/html/rfc7946)。公开验证样例选自 [opengeos/leafmap](https://github.com/opengeos/leafmap/blob/8629c620422fb0159285872f0c9437002a4de689/examples/data/us_cities.geojson)，固定最后修改该文件的提交，防止演示内容随 master 改变。样例包含109个历史城市点，仅作为连接与分析验证，非当前统计或正式论文研究数据。

## 边界

1. 每协议适配器声明 kind、名称、版本、发现和获取处理器；登记仅由受控源码组合入口完成。OnlineSources 负责注册查找、URL策略、预算、集合绑定、统一快照归一化和来源，Store 负责最终持久化。
2. 共用现有 HTTPS/443、精确主机白名单、公网DNS、连接IP固定、原域名TLS证书、不跟随跳转、响应CRS和绝对期限约束。
3. 连接 kind 由受控注册表判定，不把未知值默认为ArcGIS。Schema限定标识格式，HTTP不能登记任意适配器。
4. GeoJSON文档只有集合 `data`。发现读取不超过1MiB；导入完整下载不超过5MiB/10000要素，验证整个来源后按bbox做精确几何相交筛选。max_features限制完整筛选结果，不静默截断。
5. 静态文档不接受分页/部分响应声明；不跟随 next 链接。WGS84/CRS84、拓扑、完整性、重复ID、安全数值等在保存前检查，包括bbox以外的来源要素。
6. 原始ID和属性保留，保存endpoint、集合、bbox、时间、实际结果数和内容版本。GeoJSON内容的text/plain响应仅在文档适配器显式开启；OGC/ArcGIS继续使用原严格MIME规则。
7. 前端标签、示例、输入提示和说明从纯适配器贡献声明派生；新增GeoJSON预设只填表，不自动访问远端。后端专属kind在Web中明确说明尚无适配，不崩溃、不误归类。
8. 默认增加精确主机raw.githubusercontent.com；密钥与系统DNS配置不改动。认证源、带查询参数URL、STAC/PostGIS、远程栅格和实时刷新不列入本轮。

## 验收

- 原OGC/ArcGIS测试、内容/血缘与现有保存连接兼容；公共传输安全约束不回退。
- 受控第四测试适配器经登记即可通过同一发现/快照服务，不修改OnlineSources协议分支；错误登记原子失败，未知kind在网络访问前422。
- GeoJSON正常/空集、bbox边界与几何精确相交、超限、错误CRS/拓扑/数值/重复ID/部分文档案例覆盖；失败没有部分数据记录。
- 实际Web完成GeoJSON发现与保存、完整109点/筛选快照、属性查询和历史恢复；复用既有分析接口并保持视图旧响应门控。
- 后端全量、前端控制器/贡献测试、生产构建、独立复查通过；更新进度、提交推送与GitHub检查后再标记完成。

# Web 阶段实施契约 W1：空间数据导入、查询与持久化

日期：2026-09-30  
优先级调整：先形成 WebGIS 的主要数据与分析闭环，再开展手机实机、QGIS 和其他终端验证。继续采用 GPT-6.1 Sol 子代理。

## 本轮交付

1. 浏览器导入小型 GeoJSON FeatureCollection，进入统一数据目录并在地图显示。
2. 查看真实数据摘要与属性表；字段类型、要素数、几何类型、范围和版本明确。
3. 执行属性筛选与 bbox 精确相交查询；结果显示为图层与表格，合法零命中是成功结果。
4. 注册三项真实能力：既有 vector.buffer、新增 data.describe 与 vector.query。
5. Jev 根据工具候选和已选数据的简短元信息选择工具，建议可改变 Web 表单的当前工具；执行仍需显式点击，开放参数仍来自表单。
6. 本地 SQLite 持久化目录、任务与产物，服务重启后仍能通过同一 ID 取回；运行数据不进入 Git。

GeoJSON 按 RFC 7946 的 WGS84 经度/纬度语义处理。本轮只接受 FeatureCollection 中的 Point/MultiPoint/LineString/MultiLineString/Polygon/MultiPolygon，明确拒绝未实现的 GeometryCollection、空几何、非法拓扑、非有限坐标和其他 CRS。实现的这些限制须显示于文档，不能称为完整 GeoJSON 格式覆盖。[RFC 7946](https://datatracker.ietf.org/doc/html/rfc7946)

## 输入与持久化边界

- 单次上传上限 5 MiB、10000 个要素，作为可配置原型限制；前后端均检查。不要接受服务端任意路径、执行代码或表达式。
- 保留原始属性与 Feature ID，元信息从数据计算，不能依赖用户声明的 bbox。
- Web 数值必须有限；具有整数值的数字须在 ±9007199254740991 内，指数或小数写法不能绕过此范围。更大的 ID/属性请使用字符串；前后端明确拒绝，不能静默舍入后成功导入。空字符串字段名仍保留，并以独立的 null 状态表达“未筛选字段”。
- 文件不含 CRS 字段时按 RFC 7946 处理；明确其他 CRS 的旧式文件应返回说明并要求先转换。
- 采用项目根 .state/ 中的 SQLite；支持测试目录覆盖，数据库、WAL 和运行产物均忽略提交。
- 开发样例使用明确标注的合成设施数据，不当作真实研究数据或模型评估证据。研究区及遥感/InSAR 成果仍需后续补齐。

## 前后端冻结接口

DatasetDescriptor：id、name、version、feature_count、geometry_types（字符串数组）、fields（name/type 对象数组）、bbox（四数数组或 null）、byte_size、created_at。字段类型为 string/number/boolean/null/mixed；列名保留原始形式。

| 接口 | 输入 / 输出 |
|---|---|
| POST /v1/datasets | {name, geojson: FeatureCollection}；201 返回 DatasetDescriptor |
| GET /v1/datasets | {datasets: DatasetDescriptor[]} |
| GET /v1/datasets/{id} | DatasetDescriptor |
| GET /v1/datasets/{id}/features | 原始 FeatureCollection，GeoJSON 媒体类型 |
| POST /v1/runs | 保持既有 {tool_id,input,prompt?,context?} 外壳，按真实注册工具校验 input |
| GET /v1/runs | {runs: RunRecord[]}，最多最近 50 条 |
| GET /v1/runs/{id} | 兼容现有 RunRecord，可增加 input 字段用于复现 |
| GET /v1/artifacts/{id} | buffer 为既有 Feature；query 为 FeatureCollection；describe 为 DatasetSummary |
| POST /v1/decisions/tool | {goal,dataset_id?}；返回现有 Choice 契约。没有数据时排除依赖数据的工具；选定数据仅附带摘要，不发送要素/完整属性 |

各工具 input：

- vector.buffer：保留现有 geometry/coordinate、distance、unit 输入和地理边界限制。
- data.describe：{dataset_id}。
- vector.query：{dataset_id,bbox?,field?,operator?,value?}。bbox 与属性条件可独立或组合；operator 支持 eq/contains/gte/lte。字段未知、缺少 value、非法比较类型均明确报错。eq 使用类型一致的比较，contains 为不区分大小写的字符串匹配，数值比较不把布尔当数值。无条件表示返回全部要素。

query 产物为 GeoJSON FeatureCollection，添加 metadata：dataset_id、total_count、matched_count、filters；保留匹配要素。bbox 判断采用几何的真实 intersects，边界接触计入，不能只比较几何包围框。

describe 产物为 {type:"DatasetSummary",dataset:DatasetDescriptor}，媒体类型 application/json。不能将摘要假装为地图几何。

## Web 操作与保持的能力

- 项目/浏览器中提供导入 GeoJSON 与加载合成样例入口，导入后选中数据并定位其范围；刷新页面可重新从目录加载，当前不承诺完整工程自动恢复。
- 图层面板显示导入源数据、缓冲/查询成果及可见性。支持点、线、面显示，不修改整幅地图的分析色彩。
- 分析面板有真实工具选择和当前数据选择；三工具使用对应表单。选定数据、工具、查询条件或目标点变更时使相关旧任务结果失效，异步晚返回不覆盖新状态。
- Jev 选择映射至对应工具表单，仍保留手工选择。披露发送的是任务文字与数据元信息；不声称传输文字中不存在用户自行输入的坐标。
- 底部属性区可查看源数据/查询成果表格及摘要；大表可仅显示前 200 行，但明确标记总数，完整成果导出不截断。空结果显示 0 条，保留成功状态。
- 保持 TUI 工作台、顶部展开菜单、停靠面板、可见的执行按钮、真实日志和默认大地图。

## 验收

1. 导入合法文件后目录、元信息、图层和属性表一致；不合法 CRS、几何、超限文件被拒绝。
2. 合成样例查询 category=hospital、capacity>=100、bbox 条件及零命中得到预期结果；边界、相交精度和类型比较具有有意义的测试。
3. 既有 buffer 流程通过回归；描述、查询都有真实任务与可取回产物。
4. Jev 在三项已实现工具之间真实选择；没有数据时不选择需数据的能力；结果进入对应表单，不伪造执行。
5. 重启服务后数据、任务和产物仍按原 ID 可用。测试使用独立临时数据库，避免污染用户数据。
6. 前端构建、后端测试、Web 浏览器流程和只读复查通过；更新进度表、提交并同步至 GitHub。

所有实现者遵守文件所有权，root 负责文档、样例与 Git/GitHub；后端 worker 负责 backend/ 和 protocols/；前端 worker 负责 frontend/。不读取、打印或修改 API 密钥。DsDemo 保持隔离。

# Web 阶段 W2：矢量工具组合与可验证任务图

日期：2026-10-01  
实现基线：Web-W1 的数据目录、类型边界、Jev 与 SQLite。继续 Web 优先；实施和复查子代理采用 GPT-6.1 Sol。

## 本轮目标

完成“筛选来源对象—区域米制缓冲—筛选目标对象—面掩膜叠加”的真实工作流，支持查看中间产物。扩展统一工具执行入口，使用有类型的数据/产物引用和受约束任务图，保持现有单步 API、数据与任务 ID 兼容。

本期任务图来自显式表单和固定模板，尚不宣称由生成式大模型开放规划。Jev 继续选择已注册工具；后续 LLM Planner 可对接同一任务图协议。

## 数据引用和工具输入

DataRef = {kind:"dataset"|"artifact",id:string}。Artifact 必须为 Feature 或 FeatureCollection，DatasetSummary 不可作为几何输入。NodeRef = {node_id:string}，仅可用于工具的 source / left / right 引用槽位，不能解释属性比较 value 中的普通对象。

| 工具 | 新输入 | 兼容要求与产物 |
|---|---|---|
| vector.buffer | 既有 geometry/coordinate，或 source:DataRef；distance、unit；数据模式 dissolve:boolean，默认 true | 三种来源仅可选一个。既有单点返回 Feature；数据模式返回 FeatureCollection，记录投影、单位、来源及融合方式 |
| vector.query | 既有 dataset_id，或 source:DataRef；原 field/operator/value/bbox | 二选一，原始字段及 safe-number 规则保持；产物为 FeatureCollection |
| data.describe | 既有 dataset_id，或 source:DataRef | 二选一，可描述几何产物；返回 DatasetSummary，来源明确，不能伪造新持久化数据集 |
| vector.intersection | left:DataRef，right:DataRef | left 为矢量，right 为 Polygon/MultiPolygon 面掩膜；先合并掩膜再逐个裁剪来源，避免重叠掩膜造成重复结果 |

工具注册同时描述版本、输入模型、输出种类与执行处理器。统一 dispatcher 供单步和工作流调用，不在两个入口维护两份工具逻辑。开发者可以登记受控处理器；模型和请求不能执行任意 Python 或注册任意脚本。

### 米制缓冲与叠加语义

- 数据缓冲先转换到适合研究区的米制投影，再计算，返回 WGS84，显式使用经度/纬度轴顺序。MVP 采用中心 UTM 分带，要求来源处于同一分带、同一半球、纬度范围 -80—84°，范围跨度不超过 5°；不满足时明确拒绝。已有单点 AEQD 算法保持。
- 距离为正、最大 100 km。数据模式最多 1000 个来源要素，作为原型资源上限；空输入返回合法空 FeatureCollection，不伪造投影或失败。
- dissolve=true 返回融合的面；false 保留每个来源对应结果。原属性不静默覆盖，追溯信息用清楚的 metadata/foreign members 表达。距离与计算 CRS 必须可查。
- 反投影结果须有限、拓扑有效；跨日期变更线或包含极点等当前不可表示场景明确拒绝。缓冲不是给经纬度数值直接加米。
- intersection 的边界接触计入，点/线/面按真实几何裁剪，原属性保留。不输出面积/长度风险推断。GeometryCollection 结果应展开成六类受支持几何，保留来源与拆分标识，不静默丢失低维结果。
- 掩膜为空或来源为空可合法返回 0 条。掩膜非空但含非面几何必须拒绝；不能为了零命中跳过不兼容类型校验。
- 产物设置明确的资源限制，超限返回受控错误，不写半成品。

## TaskGraph 协议与接口

WorkflowRequest：schema_version="1.0.0"、name、nodes、context?、output_node_id?。

Node：id、tool_id、input、depends_on?。id 唯一且不超过 64 字符；节点最多 12 项，请求体最多 128 KiB。source/left/right 槽位可使用 DataRef 或 NodeRef。其余 input 按注册工具的模型严格校验。

| 接口 | 行为 |
|---|---|
| POST /v1/workflows | 校验并同步执行有效任务图；201 返回 WorkflowRecord。结构/参数错误在执行前返回 422，不产生工具运行记录 |
| GET /v1/workflows | {workflows:WorkflowRecord[]}，最近 20 项 |
| GET /v1/workflows/{id} | 取回持久化任务图、各步状态与产物引用 |

WorkflowRecord：id、name、status(running/succeeded/failed)、created_at、context、graph（原始请求）、nodes（逐步记录）、execution_order、final_artifact_id、error?。

StepRecord：id、tool_id、status(pending/running/succeeded/failed/skipped)、run_id?、artifact_id?、error?。每步使用现有 /v1/runs 与 /v1/artifacts 格式保存，记录工具版本、实际输入与来源。

编译阶段检查注册工具、未知参数、重复/悬空 ID、依赖环、引用槽位、资源与输出种类兼容；把 NodeRef 替换为受类型约束的产物引用后执行。对普通属性 value 不进行变量替换或表达式求值。禁止 DatasetSummary → buffer 等非几何连线。

执行遇到节点错误时保留已完成记录，失败节点标 failed，后续未执行节点标 skipped，整个工作流 failed，不允许文字解释覆盖硬错误。成功工作流的 final_artifact_id 指定输出节点（默认原始 nodes 最后项）的真实产物。各阶段写入 SQLite；重启后可以查看完成/失败记录，暂不自动恢复续跑。若进程中断，旧 running 状态应标明中断，不持续假装运行。

## Web 工作台

1. 分析面板增加 buffer 数据来源模式与 intersection 输入选择，保持现有单步操作。
2. 新增“流程”标签/菜单入口，提供来源数据与筛选、缓冲距离/单位、目标数据与筛选的表单，构造四步模板。保持 TUI 风格和独立底部执行按钮。
3. 展示当前模板的依赖和参数摘要；运行中只显示真实请求状态，不模拟每步进度。服务返回后显示实际逐步状态、执行顺序、错误、运行与产物 ID。
4. 选中某一步可取回真实产物并在现有地图/属性区显示或导出；摘要使用 JSON，几何使用 GeoJSON。改变模板输入时旧执行结果明确失效，晚返回不能覆盖新输入。
5. 任务记录可从服务取回，页面刷新后通过已保存记录查看状态和成果；不宣称完整工程自动恢复或自动续跑。
6. ToolRouteRequest 可以增加 secondary_dataset_id。只有两个合法数据输入且右侧为面（或合法空集）时允许 Jev 候选包含 intersection；只发送简短元信息。没有第二输入时不虚构能力已满足。

## 基准演示与验收

使用现有明确标注的合成设施数据：来源 category=school（2 条），目标 category=hospital（3 条），3 km 融合缓冲后叠加预计匹配 2 条目标。模板节点可使用 source_filter、target_filter、buffer、overlay；输出节点 overlay。

| 检查 | 必须提供的证据 |
|---|---|
| 缓冲 | 既有点回归；数据点/线/面与融合结果；米制距离合理、投影可查；跨带/半球/超限拒绝；空集成功 |
| 相交 | 点/线/面实际裁剪、边界、孔洞、重叠 mask 不重复、混合维结果不丢失；不兼容面掩膜拒绝 |
| 编译 | 环、悬空引用、非几何输出、未知工具/参数及节点上限拒绝，执行前没有副作用 |
| 工作流 | 四步实际运行、可复现的中间产物和最终 2 条目标；零源/零命中仍成功；故障后的 failed/skipped 记录真实 |
| 持久化 | 重启后同一 workflow/run/artifact ID 可查；中断状态明确 |
| Web | 表单、流程步骤查看、地图、属性、导出与保存记录联通，无过期响应和旧成果误导 |
| 收尾 | 适当测试、构建、只读复查、Web 实际验收；更新计划与记录，commit、推送 GitHub、自动检查通过 |

root 负责 docs/examples/验收与 Git/GitHub；后端 worker 负责 backend/protocols；前端 worker 负责 frontend。双方先协调冻结接口再变更。不得读取或复制密钥；DsDemo 保持隔离。

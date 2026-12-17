# GIS 助手工作台内对话方案（0.1.15）

日期：2026-10-10；按用户提出的两条路线核对已安装DSH 0.2.0-rc.2公开接口。本文先确立实施范围，随后记录实现与验证；代码已完成，主模型和真实Desktop交互仍待用户验收。

| 路线 | 适用方式 | 影响 |
| --- | --- | --- |
| 把地图工作台放在常规对话旁的工作栏 | 对话为主体，地图为辅助；使用DSH右侧布局能力 | 地图可用空间随对话布局变化，GIS工程与当前会话关联需要额外维护；地图工具窗口、属性表需要同时适配窄区域 |
| 工作台助手嵌入对话 | 地图为主体，原右侧助手展示原生Conversation | 保留GIS布局，利用原生会话/流式内容/工具卡片/输入/停止/审批/追问；改动集中在接入适配层 |

本阶段选择第二条。用户未要求某一条必须优先，第一条作为之后可选工作区布局；不同时建设两套聊天系统。

## 契约

- 使用DSH公开SessionReference、SessionProvider和conversation.content Factory的embedded variant，避免导入私有对话组件或创建第二个React root。
- 每工程一条持久会话；记住会话ID，恢复时核对宿主目录和存续状态，不串到其它GIS工程或常规对话。切换地图/样式/隐藏助手不取消Agent或GIS Task。
- 原生Chat负责流式文本、工具信息与失败提示；原生Composer负责发送、排队、插话、停止、审批和追问。模型仍用DSH默认配置；不复制凭据或自行直接调用模型。
- GIS metadata绑定独立Agent作用域，每次模型组装请求刷新数据资源/工程/图层状态；图层内容、像元和敏感凭据不混入上下文。GIS执行通过既有统一工具与Task API。
- 所选工程变化时释放旧本地引用，旧工程消息与任务持久保存；取消本地载入不等于取消宿主运行。
- 工具任务列表保留为GIS成果视图，并与助手聊天分开布局；用户可明确打开原会话继续完整DSH操作，正常发送保持工作台。
- 工作台样式规则不覆盖原生Conversation内部控件，右侧继续可调宽度/隐藏。

## 验收项

实际Factory注册及作用域正确；旧会话恢复/删后重建/错误重试；并发与工程切换不晚到污染；本地引用和监听释放；收发留在工作台；原生流式消息/工具卡片、审批与追问在显式SessionProvider内可见；任务结果由工程刷新加入地图。全部自动检查、build/pack与文档/提交完成后提供安装包。真实用户默认模型与DSH Desktop鼠标体验由用户安装后验收，不把测试fixture响应冒充真实模型结果。

## 已核对来源

已安装的官方包：@deepseek-ai/dsh-client-ui-conversation（公开Factory及README.zh）、dsh-client-ui-session（显式SessionProvider引用）、dsh-api-session-controller（retain/ready/release）、dsh-client-ui-approval和dsh-client-ui-user-questions（conversation.composer链）。公共GitHub页面本轮404，使用实际安装版本的官方发布包契约，而非推测新版接口。

## 实现与验证记录

- 新增projectSession生命周期适配、GisAssistant会话壳和ScopedGisConversation、独立assistant.css；Workbench保留右侧DOM和会话引用，样式页/隐藏不会卸载助手。
- main组件只声明自己的geospace.assistant严格Session子槽位，通过明确持有的SessionReference建立SessionProvider，内部调用原生Factory。原生Factory拥有它的slots，GIS不覆盖conversation.composer或主会话入口，不导入私有组件或复制聊天记录。
- 工作台控件样式排除gs-native-conversation子树；原生Markdown/按钮/输入/消息和Composer使用DSH样式。任务记录改成独立可折叠成果区，原地图工具与数据界面保留。
- openProjectSession按原工程和cwd共用在途创建，旧完成结果只属于原工程；历史或绑定失败释放引用，重新连接可恢复。完整会话是明确按钮操作，普通发送及初始化不导航。常规提交helper也默认不导航。
- Host的system-prompt/assemble合作式waterfall刷新metadata；绑定变为另一工程或GIS服务不可用时明确失败。没有GIS绑定、或原GIS context被宿主抑制时不取数也不强行添加context。
- 插件157项通过，包含已发布DSH 0.2.0-rc.2 SlotCore注册/作用域/原生Factory保持和卸载契约；组件测试验证明确引用、工程刷新/切换、失败重试、晚到处理、原生Factory参数和只有按钮导航；工程助手在样式/隐藏间保持挂载；HTTP测试验证最新metadata在后续处理前生效、非GIS/抑制场景隔离及不可用时阻止旧快照。
- build与包内容检查通过。后端源码与原Web没有改变，本轮没有重复其已过检查；GitHub仍会运行全部三个job，其真实结果在收尾补记。
- 没有安装到用户Desktop，没有修改用户配置/模型/密钥，没有调用用户默认模型。暂不声称真实原生流式消息、审批/追问、Desktop鼠标或自然语言GIS闭环已实际验收。它们沿用原生DSH的组件和Agent接口，待用户安装后验证。

交付：C:/path/to/geospace/releases/geospace-dsh-gis-0.1.15.tgz。完全退出DSH和托盘后重新打开，以同时载入Host和Client新实现。GIS服务沿用18768、原工程与图层持久状态保留。

安装包检查：823019 字节；SHA256 bd4414fe28450d062b6f80388f6ce7e14173e809035c520361d9e0e7a91a83e0。

客户端依赖明确包含原生Chat、Approval和User Questions模块，避免未先打开常规对话时依赖隐式加载。已对照当前发布包模块元数据核对，没有跨插件值导入。

2026-10-10：GIS 工作台原生助手对话实现 655d9fa、客户端依赖补充 ec72cb4 已推送；Project checks 38061082332 和 38061763383 的 backend / frontend / dsh-plugin 三作业均成功。0.1.15 安装包 823019 字节，SHA256 bd4414fe28450d062b6f80388f6ce7e14173e809035c520361d9e0e7a91a83e0。保留实际 Desktop 原生流式对话、审批和自然语言 GIS 联动由用户安装后验收，不冒称已实机通过。

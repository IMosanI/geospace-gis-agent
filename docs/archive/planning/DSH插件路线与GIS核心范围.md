# DSH插件路线与GIS核心范围

版本V2.3，2026-10-08。用户明确只要求CCB的GIS核心功能；通用编程工作区不再是兼容门禁。DSH 0.2.0-rc.2已在隔离测试目录实际安装并装载GIS组合插件；认证代理/工具注册已验证，界面、真实主模型和完整生命周期门禁仍待验收。

## 当前必需范围

继承15个GIS界面功能组和32个工具接口，完整参数与对应产物行为保留：[功能清单](CCB功能基线与迁移验收清单.md)、[机器清单](../../requirements/ccb-functional-baseline.json)。覆盖矢量/栅格加载、多图层、底图、识别/属性、样式、点线面绘制、工程保存打开、地图导出、QGIS动态算法、遥感/DEM、Python处理、完整专题制图、PostGIS与GeoServer。

新增主模型自然语言遥感/查询/缓冲/InSAR成果/制图闭环，以及共同资源、地理约束、持久任务、可扩展目录和跨端调度。InSAR不扩展为原始SAR干涉处理。Jev为可关闭的检索/排序辅助。

分享、会话分叉、文件回滚、评论/review、通用终端、工作树、源码工作区、通用媒体预览、旧快捷键/主题/模型管理界面的逐项复刻均不要求。DSH已有功能直接采用；需要的是能配置主模型、提出GIS任务、澄清参数、查看进度和取得地理产物。

## 已核对的宿主边界

官方仓库取样提交`5badb15009ae1756c3afe0ae0cef1faafc290ccc`，源码包版本`0.2.1-alpha.1`。宿主接口、包版本与测试结论分开记录，实施前固定可获取并可运行的完整版本组合。

| 边界 | 已核对事实 | 对本项目的含义 |
|---|---|---|
| Cordis | 插件贡献服务与事件，依赖和生命周期由框架管理 | 薄DSH适配器提供GIS工具、上下文和结果接口 |
| Web/桌面 | 官方桌面为Electron壳，复用Web应用 | 优先一套GIS前端，分别验证宿主与操作系统能力 |
| 主工作台 | root-scoped `main` keyed slot及`ctx.layout.selectPanel` | 可注册GIS主面板，不必限定为聊天附件 |
| 文件与工具窗 | 扩展tab类型、分栏、浮窗及自定义正文 | GIS文件预览和独立分析窗口有接入点；浮窗不是已证明的OS独立窗口 |
| 前后端 | Client Modules和Typert Remote接口 | 可接入资源/任务/成果API；无需修改宿主私有源码 |
| 后台任务 | 默认LocalJobRegistry为进程内实现；owner/service disposal取消关联工作 | GIS持久任务由独立核心管理，关闭UI/中止订阅不等于取消计算 |
| MCP | 支持stdio与Streamable HTTP；当前不支持task-based execution | 可接入旧服务；长任务由GIS任务API受理、查询及取消 |

依据：[官方架构](https://deepseek-harness.github.io/deepseek-harness/reference/)、[官方桌面](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/desktop/README.md)、[UI Layout](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-layout/README.md)、[Sidebar](https://deepseek-harness.github.io/deepseek-harness/reference/subsystems/sidebar-right)、[Client Modules](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/client-modules)、[API Gateway](https://deepseek-harness.github.io/deepseek-harness/en/reference/api-gateway)、[Jobs](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/jobs)、[MCP](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/mcp.md)。插件构建、实际宿主加载、公开工具编译与认证代理已验证；工作台浏览器验收和真实模型执行仍待完成。

## 模块边界与交付

用户安装一个组合包；开发、测试与内部依赖分模块维护，不要求所有模块独立部署。

| 模块 | 拥有的职责 |
|---|---|
| dsh-geospace | 组合包入口、配置与可用性诊断 |
| geospace-dsh-adapter | 工具注册、工程上下文注入、会话/任务关联、产物呈现 |
| geospace-workbench | 黑灰TUI地图工作台、图层/属性/绘制/分析/制图窗口 |
| geospace-core | Project/Layer/Resource/Task/Artifact、地理契约、持久状态与血缘 |
| geospace-providers | 旧32接口兼容、QGIS发现/描述/执行及栅格/DB/GeoServer提供者 |
| geospace-worker | 本地或服务器GIS执行、环境/版本/资源可达性、取消与进度 |

现有FastAPI/Python数值处理和React/MapLibre代码按边界复用。地理契约和核心业务类型不依赖Cordis或DSH Agent对象；宿主身份映射在适配器。DSH提供推理循环与通用会话，不同时叠加另一套LangGraph Agent循环。

GIS工作台采用“工程/添加数据/分析/视图/导出”，左图层、中地图、右GIS助手、下属性/任务。全局GIS主面板与原生会话嵌入方式须用公开服务/slot实证；若原生会话组件不可嵌入，用公开会话接口呈现GIS任务，不导入私有组件。现有React与宿主共享依赖先做兼容核验，避免重复打包React。

QGIS/GDAL及Python GIS环境按工作器配置，不能假定DSH自带。Web访问的是Host/工作器资源，不能把手机上传路径或浏览器路径当服务器路径。大文件按窗口、版本和执行位置准备；凭据只在连接管理/工作器侧保存。

## 技术验证与阶段退出条件

| 阶段 | 验收 |
|---|---|
| C1宿主验证 | 固定版本组合；安装/禁用/重装；GIS主面板和独立工具窗；真实导入、手动及自然语言缓冲；成果成为图层 |
| C1生命周期门禁 | 刷新/断连后取回TaskRef；服务重启有真实恢复策略；关窗与取消区分；插件卸载不遗留注册/订阅；状态不冒充成功 |
| C2主链 | 共同网关、主LLM、参数/地理校验、真实进度；不限3模板，Jev关闭可工作 |
| C3完整GIS | 逐项核对47个旧GIS验收项及完整制图输出；不考核26个通用工作区功能组 |
| C4跨端/多源 | Web稳定后桌面本地和服务器工作器、移动Web；同协议任务与成果，数据准备/位置调度 |
| C5论文实验 | 两种执行实现的语义对照、跨端/多源复用、插件扩展、易用性及Jev辅助消融 |

C1通过才把DSH宿主记作实现已接入；接口缺口先用公开扩展解决，不以长期fork宿主私有代码填补。独立GIS核心保留现有Web/API访问通路，用相同任务/资源协议进行解耦验证。

## 研究贡献与边界

主要拟研究贡献仍为“地理语义约束的跨引擎任务契约”和“数据位置与终端能力联合调度”；Jev候选排序为辅助。DSH的插件架构、Agent循环、UI框架属于复用基础，不宣称为本项目原创。宿主多平台不等于GIS环境已跨平台验收；手机实机按用户要求后置。

2026-10-07范围修订未运行宿主；2026-10-08已新增插件源码、实际安装和装载隔离DSH测试宿主。用户真实配置/凭据未读取或修改。详见[DSH接入验收](../milestones/阶段C1-DSH插件接入验收.md)。

2026-10-09：用户确认沿用DSH当前默认主模型，插件继续调用宿主原生会话，不另设模型。通用QGIS参数/执行增量见阶段C2-QGIS通用执行与参数窗口验收；24逻辑工具与358目录项分别统计。浏览器、真实自然语言和其余GIS核心迁移继续。

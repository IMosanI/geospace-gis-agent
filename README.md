# GeoSpace：跨平台 GIS Agent 毕业设计

**2026-11-02 桌面兼容：** 独立Web0.3.0 / GIS0.20.0新增可选ArcPy固定实现、QGIS原生侧栏、Pro工具箱、同工程对话/模型审查深链接。真实快照、主模型查询、ArcPy模型运行与成果回载已实测；Pro.NET侧栏仅编译/Schema验证，GUI仍待安装验收。见[H6记录](docs/阶段H6-QGIS与ArcGISPro兼容.md)与[安装说明](integrations/desktop/README.md)。

**2026-11-01 GEE助手与云本地模型：** 独立应用0.2.0 / GIS0.19.0已支持助手发现当前注册的Sentinel-2目录、真实检索、云端NDVI自动入图及本地分析。AI生成固定云场景→阈值→统计模型，Web人工运行全部完成；1776有效像元、182选中像元/18200平方米均独立核验。1478后端、385共享界面/助手、6宿主检查及11个CI作业通过。[H5验收与边界](docs/阶段H5-GEE助手工具与混合分析模型.md) · [安装与可选GEE配置](apps/geospace-web/README.md)。新应用和Linux/Windows运行包位于E:/geospace/releases。

**2026-11-01 GEE真实闭环验收：** 本机授权后完成Sentinel-2场景检索、明确SCL质量/10米网格的云端NDVI、小范围GeoTIFF物化与Web入图。真实默认主模型本地复算/统计通过，云本地最大像元差5.96e-08、掩膜与网格一致。[验收与边界](docs/阶段H4-GEE接入与自主数据发现方案.md) · [可重复验证入口](integrations/earthengine/README.md)。GEE生产提供者/自主目录/云DAG继续实施，核心运行包版本不变。

**2026-10-30 独立 Web 0.1.1 / GIS 0.18.1：** 使用指定课程目录的 6 个真实数据集完成导入、RGB 波段样式、实际对话查询及 AI 模型运行；432 MB DEM 的小窗口裁剪与原图逐像元一致。修复独立样式窗口白屏和大源小窗预算误拒。新应用与 Windows/Linux GIS 运行包已镜像至 E:/geospace/releases，11 个 CI 作业全部成功。[真实数据验收与边界](docs/阶段H3-课程真实数据验收.md) · [使用与安装](apps/geospace-web/README.md)。异常 Zone 0 Landsat 未猜改 CRS、未计作 NDVI 通过。

**2026-10-29 独立GeoSpace Web 0.1.0 / GIS 0.18.0：** 已从DSH产品独立启动，内部复用固定版本DSH Agent核心模块。真实默认主模型完成缓冲、引用查询、AI模型草稿→Web审查运行，成果入图及几何核验通过。应用与GIS运行包分开下载，Linux/Windows原生解包启动通过。5项宿主集成检查、381项共享插件回归及首轮11个CI作业成功。[使用与安装](apps/geospace-web/README.md) · [H1验收](docs/阶段H1-独立GIS应用与Agent内核复用.md) · [分包交付](docs/阶段H2-应用与GIS运行包拆分交付.md)。应用首次启动需要Node.js24与联网安装Agent依赖；QGIS/PostGIS/GeoServer仍按需外接。


**2026-10-28 插件0.1.37 / GIS0.18.0：** 真实默认主模型在隔离Web完成缓冲、严格查询、NDVI、InSAR解析、PNG制图及AI模型生成→人工审查运行。修复模型载入确认阻塞，补齐严格比较、历史任务检索和地图直接导出；380项插件检查及10作业CI通过。Windows包已交付至E:/geospace/releases，用户自行安装。[验收与边界](docs/阶段G7-真实对话与AI分析模型验收.md)；合成验收不替代真实研究样区和跨端实机。

**2026-10-17 DSH0.1.31 / GIS0.16.0：** 补齐Linux x64/ARM64、macOS Intel/Apple Silicon自包含GIS运行包，每个平台独立tgz，Windows包同步更新。无需系统Python或开发虚拟环境；Web按DSH服务器平台安装。Linux glibc 2.28+、macOS 15+。4个POSIX原生CI均从解压包验证真实导入、缓冲/统计/制图与重启保持，Windows回归通过；[CI](https://github.com/IMosanI/geospace-gis-agent/actions/runs/39002005447)8作业全成功，1440后端/353插件/73旧Web与构建，3项真实GeoServer跳过。独立Linux DSH Web验证原工程恢复、新建、Shapefile/TIFF和包内100米缓冲及主组件启停保持。安装包在E:/geospace/releases，按平台后缀选择；Desktop用户自行安装，macOS Desktop交互仍需实机验收。[F3验收](docs/阶段F3-跨平台GIS运行包.md) · [选择与迁移](docs/本地GIS服务运行与诊断.md)。

**2026-10-17 DSH0.1.30 / GIS0.16.0：** Windows x64完整插件自带Python与GIS依赖，由主组件自动启动和停止，不需手工开WSL；工程独立保存。原有服务地址继续外接，切内置可设置serviceMode=bundled，旧工程通过工程包迁移。原生插件页按主组件+8个功能大类管理。Windows真实缓冲/栅格/制图和Web生命周期通过，[CI](https://github.com/IMosanI/geospace-gis-agent/actions/runs/38988964352)四作业成功，1440后端/352插件/73旧Web及Windows运行包验证；3项GeoServer真服务跳过。完整包E:/geospace/releases/geospace-dsh-gis-0.1.30.tgz约182MB，Desktop由用户自行安装。QGIS/PostGIS/GeoServer仍为可选外部引擎。[F2验收](docs/阶段F2-插件内置GIS运行时.md) · [使用与迁移](docs/本地GIS服务运行与诊断.md)。

**2026-10-16 DSH0.1.27 / GIS0.14.0：** 新增“数据 → GeoServer 发布管理”，支持工程所属认证连接、工作区、PostGIS与Shapefile ZIP发布、目录、认证WMS及完整名称确认下架。Web真实发布/二维/三维/重启重连通过，原表和其他图层保留。[CI 38833968083](https://github.com/IMosanI/geospace-gis-agent/actions/runs/38833968083)1427后端含PostGIS、340插件、73原Web与构建通过；3项真GeoServer用例在本机通过、CI跳过。用户自行安装E:/geospace/releases/geospace-dsh-gis-0.1.27.tgz并完全退出DSH后重开，原服务与14工程保留。GeoServer是独立服务，管理写操作由人工窗口完成。[E3验收](docs/阶段E3-GeoServer发布管理.md)。

**2026-10-16 DSH 0.1.26 / GIS 0.13.0：** 新增公开GeoServer/WMS连接、目录检索、在线图层、独立样式与断开重连；矢量支持实时等间隔/R-7分位数、图例与无数值颜色，二维/三维共用模型。混合工程包恢复后本地数据直接可用、WMS显式重连。独立Web交互与[CI 38765031470](https://github.com/IMosanI/geospace-gis-agent/actions/runs/38765031470)通过：1383后端含PostGIS、329插件、73原Web及构建；原14工程保持。用户自行安装E:/geospace/releases/geospace-dsh-gis-0.1.26.tgz并完全退出DSH后重开。公共WMS演示偶发瓦片502，GeoServer REST发布管理继续E3。[实施与验收](docs/阶段E1-E2-WMS接入与实时分级方案.md)。


**2026-10-14 DSH 0.1.22 / GIS 0.10.0：** 助手和模型复用11项浏览器工具，统一持久任务、工作台执行与取消、显式服务回退；模型支持浏览器/服务混合与不落图层的中间成果。独立Web完成两套模型和超预算回退，1333后端、300插件检查通过。安装包E:/geospace/releases/geospace-dsh-gis-0.1.22.tgz。[C8实施与验收](docs/阶段C8-统一任务与浏览器执行桥.md)。

**2026-10-14 DSH 0.1.21 / GIS 0.9.0：** 浏览器执行扩展到归一化光谱指数（NDVI/NDWI/NDBI）和InSAR LOS单位/方向规范化，共11项。完整分辨率波段、有界像元、原始掩膜与一次标定；Float32 GeoTIFF下载和原子工程保存。12组真实Python/Rasterio对照及独立DSH Web计算、断服复用/下载、恢复保存、成果复用通过；1313后端含真实PostGIS、287插件、73旧Web与构建通过。安装包E:/geospace/releases/geospace-dsh-gis-0.1.21.tgz，由用户自行安装，完全退出DSH后重开。[C7实施与验收](docs/阶段C7-浏览器栅格分析.md)。

**2026-10-13 DSH 0.1.20 / GIS 0.8.0：** 新增质心、全局凸包、外包矩形、多部件拆分、融合和差集，统一目录35项、浏览器可执行9项。固定版本GeoLibre WASM随插件打包，按需校验加载；独立DSH Web完成六工具保存、成果复用、孔洞与属性保持及下载。主助手和模型复用新增六项服务端实现。安装包见E:/geospace/releases/geospace-dsh-gis-0.1.20.tgz，安装后完全退出DSH再重开。[C6实施与验收](docs/阶段C6-浏览器工具扩展.md)。

**2026-10-07范围更新：** 按用户最新澄清，只继承CCB的GIS核心：15个GIS功能组＋32个工具接口共47项；OpenCode通用编程工作区退出兼容门禁，Pi废案继续排除。主模型GIS对话与必要配置保留，Jev辅助。DSH插件套件为优先技术验证路线，已接入本机Desktop，实际视觉/主LLM继续验收；GIS资源与任务核心保持独立。详见[GIS基线](docs/CCB功能基线与迁移验收清单.md)、[DSH路线](docs/DSH插件路线与GIS核心范围.md)、[创新方案](docs/CCB整合架构与毕业设计创新方案.md)。

**2026-10-13 DSH 0.1.19 / GIS 0.7.0：** 缓冲、空间/属性查询和面掩膜裁剪加入浏览器Worker执行，无需本机QGIS；统一参数、可取消计算、结果下载和版本校验/原子工程保存。独立DSH Web完成三工具及停止GIS后的计算/下载、恢复保存；234插件/1191后端（15真实库本机跳过）/73旧Web及构建通过。原18768保留14工程。用户自行安装E:/geospace/releases/geospace-dsh-gis-0.1.19.tgz并完全退出DSH后重开。[C5方案与验收](docs/阶段C5-浏览器GIS执行引擎.md)。WASM工具库、浏览器栅格、纯离线工程和主助手/模型浏览器调度继续推进。

**2026-10-12 DSH 0.1.18 / GIS 0.6.0：** 原生文件/附件与工程图层、成果引用，发送前校验、简洁引用文本、刷新恢复和失效提示；工作台加入工程所属在线要素源和完整快照原子发布。独立DSH Web实际验证文件上传和OGC5点；196插件/1171本机后端/73旧Web及构建通过，模型缺少密钥的失败与真实推理分开统计。[B1方案与验收](docs/阶段B1-工程数据入口与助手文件引用.md)。用户自行安装 E:/geospace/releases/geospace-dsh-gis-0.1.18.tgz，完全退出DSH后重开；原Desktop配置/模型未改。

**2026-10-11 DSH 0.1.17 / GIS 0.5.0：** 共同中文目录与工具搜索、版本/环境诊断、连接超时与本地服务控制器已实现；原18768与14工程保留。185插件检查/构建、真实HTTP缓冲/停启/发布Host验证通过，默认主模型与实际Desktop继续验收。[A1检索](docs/阶段A1-共同工具目录与中文检索.md)、[A2诊断](docs/阶段A2-服务诊断与本地运行验收.md)、[启动/恢复](docs/本地GIS服务运行与诊断.md)。用户自行安装E:/geospace/releases/geospace-dsh-gis-0.1.17.tgz并完全退出DSH后重开。

**2026-10-11架构审视：** 完整审查跨平台部署/接入、异构实现与资源调度、GIS47项、主模型闭环和Jev应用；新增[完整报告](docs/全项目审视-跨平台架构与Jev应用-2026-10-11.md)与[离线证据/逐项映射](docs/evidence/全项目审视-离线证据-2026-10-11.json)。下一阶段先补服务诊断、中文工具召回和五类主模型验证，再推进资源准备/位置调度与Jev消融。未更新业务源码或安装包，仍为0.1.16。

**2026-10-08 C1基础：** 已实现工程、多图层与持久GIS任务API；原511后端回归＋31新增测试、真实HTTP缓冲和独立review通过。[验收记录](docs/阶段C1-工程图层与持久任务验收.md)。DSH工作台与主LLM接入继续实施，未宣称C1或完整GIS迁移完成。

**2026-10-10 DSH 0.1.16：** 新增地理处理模型构建器：23 个核心工具、输入/工具/输出节点、连线与参数检查、工程保存/修订、JSON 导入导出、Python 调用脚本、服务端持久模型执行和输出成果。DSH 助手可保存待审查草稿。浏览器合成数据链路已完成，实际 Desktop 安装与真实主模型仍待用户验收。[方案与验收](docs/阶段C4-地理处理模型构建器方案.md)。

**2026-10-10 DSH 0.1.15：** 右侧GIS助手嵌入DSH原生对话，每工程恢复会话，普通发送不跳页，隐藏/样式页保留会话；每次模型请求刷新工程metadata。157插件检查、SDK公开注册契约与build/pack通过。用户模型/配置未改，真实Desktop对话和自然语言GIS闭环仍待安装后验收。[方案及实现记录](docs/阶段C3-GIS助手嵌入方案.md)。

**2026-10-10 DSH 0.1.14：** 修复横向世界循环的坐标/图层显示，加入地理与投影CRS目录选择、独立三维地球渲染和通用可拖动浮窗。1121后端/141插件/73原Web与build通过；独立Chrome真实二维/三维与混合图层通过。安装包在E:/geospace/releases；用户自行更新，Desktop整体交互继续验收。[地图与窗口记录](docs/阶段C3-世界循环坐标与三维地图.md)。以下Web-W1—W7说明保留早期独立Web的历史路线；G7历史入口为DSH工作台；H1起主线入口转为独立GeoSpace Web。

本仓库研究并实现分层解耦的跨平台GIS Agent服务架构：主大模型理解/规划/解释，统一工具协议与执行适配复用异构GIS引擎，资源层定位/准备/调度数据，Web/桌面/移动通过同一网关接入。Jev是可选辅助检索/候选决策组件。最终目标是支持 WebGIS、桌面GIS宿主与本地工作器、移动Web/PWA，并完成遥感解析、空间查询、缓冲区、InSAR 成果解析与地图制图。

当前拥有 **Web-W1—W7工程基础原型**：15项可执行GIS工具、独立非模态TUI工具窗、三种在线矢量协议、GeoTIFF栅格资源、STAC元信息、NDVI/质量掩膜、LOS成果分析与SVG制图。自然语言窗口用Jev在满足输入条件的三条模板中选择，代码绑定可审核的任务图；明确执行后产生真实GIS结果。统一工具入口和SQLite保存输入、版本、来源、逐步运行与二进制产物，网页刷新/服务重启可取回。2026-10-05用户明确指出工具复用路线、易用性和Jev定位不符合主体要求；目前未通过总体需求验收。实施依据已改为V2.2与CCB GIS核心基线，先建设工程/图层、提供者、主LLM和资源/任务服务，再延伸QGIS与手机实机。

早期Web曾采用**Jev有界模板选择**；G7和H1现已验证真实主模型自然语言闭环，Jev仅为可选辅助；合成数据用于公式与流程验算，正式研究样本与模型对照实验尚待补齐。
在线接入支持OGC API Features、ArcGIS FeatureServer和HTTPS GeoJSON文档的匿名WGS84快照：发现集合/图层，按bbox和资源上限完整取数，校验后登记；来源、查询条件、获取时间与内容版本可追溯。导入后复用原分析工具，无需更换接口。

模块化接入已实现：后端工具模块拥有处理器、工作流预检与 Jev 候选资格；前端工具提供独立契约和参数组件，由宿主生成菜单与工具窗口。工具箱可展开查看只读模块清单。新增受控工具经组合入口接入，执行校验与会话控制器无需新增工具 ID 分支。

GitHub 私有仓库：[IMosanI/geospace-gis-agent](https://github.com/IMosanI/geospace-gis-agent)。通过验收的里程碑提交持续同步。

## 工作目录

Git 仓库位于 WSL Ubuntu：`/home/mosan/geospace`。Windows 文件管理器可通过 `\\wsl.localhost\Ubuntu\home\mosan\geospace` 访问。源码和依赖保留在 Linux 文件系统，原始研究文件仍保留在 `E:\geospace`。

## 资料

- [GeoLibre对照与当前问题复核](docs/GeoLibre对照复核与现有原型问题-2026-10-05.md)

- [项目实施计划书](docs/跨平台GIS-Agent项目实施计划书.md)
- [项目进度计划表](docs/项目进度计划表.md)
- [参考项目借鉴与前端设计建议](docs/参考项目借鉴与前端设计建议.md)
- [研究报告原文](docs/deep-research-report.md)
- [Jev 可行性记录](docs/jev-可行性记录.md)
- [TUI 工作台重构方案](docs/UI重构方案-TUI工作台.md)
- [TUI 工作台验收记录](docs/UI重构验收记录.md)
- [Web 阶段实施契约](docs/Web阶段实施契约.md)
- [Web-W1 验收记录](docs/Web阶段W1验收记录.md)
- [Web-W2 实施契约](docs/Web阶段W2实施契约.md)
- [Web-W2 验收记录](docs/Web阶段W2验收记录.md)
- [GitHub 上传记录](docs/GitHub上传记录.md)
- [GeoLibre 实操观察与工具窗口方案](docs/GeoLibre实操观察与工具窗口实施方案.md)
- [独立工具窗口验收记录](docs/独立工具窗口验收记录.md)
- [Web-W3 实施契约](docs/Web阶段W3实施契约.md)
- [Web-W3 验收记录](docs/Web阶段W3验收记录.md)
- [Web-W4 模块化实施契约](docs/Web阶段W4模块化实施契约.md)
- [Web-W4 模块化验收记录](docs/Web阶段W4模块化验收记录.md)
- [模块扩展开发指南](docs/模块扩展开发指南.md)
- [Web-W5 数据源适配实施契约](docs/Web阶段W5数据源适配实施契约.md)
- [Web-W5 数据源适配验收记录](docs/Web阶段W5数据源适配验收记录.md)
- [Web-W6 栅格核心验收记录](docs/Web阶段W6栅格核心验收记录.md)
- [Web-W7 集成与规划验收记录](docs/Web阶段W7集成与规划验收记录.md)
- [整体验收清单](docs/整体验收清单-Web原型.md)

## 启动与验证

以下命令均在 WSL Ubuntu 的 `/home/mosan/geospace` 运行。当前 WSL Python 缺少 `venv` 模块，后端依赖安装在仓库内被 Git 忽略的 `.deps/` 目录：

```bash
cd /home/mosan/geospace
python3 -m pip install --target .deps -r backend/requirements-dev.txt
GEOSPACE_SOURCE_DNS=google_doh PYTHONPATH=.deps:backend python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

本机DNS提供代理合成地址，在线服务使用显式google_doh解析模式，保留公网IP校验和原主机TLS证书验证；该进程配置不修改系统DNS。普通公网DNS环境可省略GEOSPACE_SOURCE_DNS（默认system）。默认在线主机为demo.pygeoapi.io、sampleserver6.arcgisonline.com、raw.githubusercontent.com、earth-search.aws.element84.com；GEOSPACE_SOURCE_HOSTS可设置逗号分隔的精确公开主机名，HTTP入口不能修改。

另开一个终端启动前端：

```bash
cd /home/mosan/geospace/frontend
npm ci
npm run dev
```

打开 http://localhost:5173，从“处理 → 缓冲区 / 空间·属性查询 / 面掩膜相交 / 数据摘要”打开独立参数窗口。标题可拖动、右下角缩放；“窗口”菜单恢复已关闭或最小化的窗口。同工具保留一个草稿，工具来源首次取自当前目录选择，之后独立；计算需显式点击运行。点缓冲点击“在地图上选点”后暂收起窗口，选点完成或取消后恢复；普通地图点击不改变草稿。成功结果可用“查看成果”切换至地图/属性并导出完整文件。Jev建议在右侧助手中操作，建议打开对应工具窗，不自动计算。前端开发服务器将 /health 与 /v1 转发给本机后端。

数据流程从“项目 → 导入 GeoJSON / 加载合成样例”或浏览器面板开始。选择数据后查看“源数据属性”，通过“处理 → 空间 / 属性查询”设置该窗的数据、字段、比较类型及可选 bbox。合成样例 category=字符串 hospital 命中 3 条，capacity>=数值 100 命中 4 条；它不是实际研究数据。摘要工具输出 JSON，查询输出 GeoJSON。Jev 建议打开或聚焦工具窗口，保持已有草稿，执行需再次显式点击。

四步演示：加载合成样例后打开右侧“流程”或“处理 → 四步流程模板”，点击“当前数据套用演示条件”再运行。来源筛选 school=2，目标 hospital=3，3 km 融合缓冲=1，最终相交=2（demo-001/demo-002）。服务返回后参数区折叠，步骤按钮可查看地图和属性；“已保存流程”可在刷新后取回。数据缓冲要求同一 UTM 分带与半球、纬度 -80—84°、范围跨度不超过 5°；最多 1000 条来源和 100 km。相交的右输入为面掩膜或合法空集。

在线数据：从“项目 → 在线数据源”或浏览器按钮打开窗口，填入OGC/ArcGIS示例并显式发现，选择集合/图层、快照名称、可选bbox和完整查询资源上限后导入。成功后源图层和属性加载，来源保存在目录与运行记录。OGC obs实测5条；ArcGIS预设矩形实测42条，magnitude>=数值6查询得22条。max_features是完整查询上限，超限失败，不静默截断；可以缩小bbox重试。两种示例都是公开服务验证数据，非正式研究数据。

GeoJSON文档：在线数据源窗口选择GeoJSON预设，显式发现后选择data集合并取数。固定公开示例为109个历史城市点，矩形[-125,32,-114,42]得12条，region=West查询得46条。先校验全源再本地bbox精确相交筛选；1MiB发现、5MiB导入、全源10000要素，结果上限超出时失败，不截断。来源保存适配器版本，旧记录兼容；仅GeoJSON文档允许text/plain，详见W5验收。

检查命令：

```bash
cd /home/mosan/geospace
PYTHONPATH=.deps:backend python3 -m pytest -q backend/tests
cd frontend
npm test
npm run build
```

当前已验证：后端511项、前端73项检查及构建通过，独立复查Go。模块启动接入、原子配置、停用与历史兼容、扩展字段/掩膜预检、前端第五描述注入已覆盖。真实Web窗口操作、草稿隔离、点位归属、1280/1440视口及3条5秒HTTP延迟场景通过。实际 Web 四步流程取得 2→3→1→2 条中间/最终结果；查看步骤、地图/属性、页面刷新和服务重启取回通过。Jev双输入门控与适配器通过隔离测试；2026-10-01真实扩展调用曾返回503，2026-10-02—03的真实工具选择烟测恢复HTTP200（jev-1.13.0）；本轮浏览器建议已进入对应工具窗。完整请求与响应见[接口协议说明](protocols/README.md)。

2026-09-30 完成 TUI 工作台重构，桌面 1440 px 与手机 390 px 视口已检查。100 km 任务在侧栏关闭、底部成果展开后完整定位；手机执行区保持可见。导出操作已触发，但内置浏览器未返回下载落盘路径，详见验收记录。

## 当前实现与限制

| 模块 | 已实现 |
|---|---|
| 后端 | GeoJSON 导入/目录/摘要、参数与地理校验、OGC/ArcGIS在线快照与来源登记、15工具统一执行、区域数据缓冲/面掩膜裁剪、有类型引用与任务图预检、SQLite 逐步保存与中断标记、按输入条件过滤的 Jev 候选 |
| WebGIS | TUI 工作台、导入和目录、点线面源图层、属性表、独立工具窗/草稿与运行隔离、窗口与工具箱菜单、流程浮窗/保存记录/步骤产物、JSON/GeoJSON导出、Jev助手建议打开工具窗 |
| 协议 | 统一任务外壳、数据描述、DataRef/NodeRef、TaskGraph 1.0.0、工具版本/输入 Schema 与五类产物 |

模块状态由GET /v1/modules读取；默认启用vector.analysis/data.catalog/raster.analysis/insar.analysis/map.cartography。启动进程可通过GEOSPACE_DISABLED_MODULES=data.catalog停用摘要，多个模块用逗号分隔。配置失败阻止启动，停用不删除历史成果。仅有受控源码模块，无Web启停或远程脚本加载，详见模块扩展开发指南。

本地目录、任务和产物存于 Git 忽略的 `.state/geospace.sqlite3`，可用 `GEOSPACE_STATE_DIR` 改变目录。页面刷新后可重新选择数据，或在流程面板取回保存记录及产物；完整工程自动恢复、任务自动续跑尚未实现。

GeoJSON 当前限 5 MiB / 10000 要素，支持 WGS84 的六类非空点线面，其他 CRS/GeometryCollection/非法拓扑需先转换或修复。数值须有限，具有整数值的数字在 ±9007199254740991 内；更大 ID 或精确数值使用字符串，系统明确拒绝超界而不静默舍入。属性表仅显示前 200 行并标明总数，完整导出不截断。

STAC元信息、GeoTIFF、遥感/InSAR与SVG制图已接通；开放自然语言规划、Jev跨执行环境/数据路由、PostGIS、自动STAC像元资产调度、WMS和正式研究样本继续实施。QGIS与实际手机验证在Web整体验收后开展。服务为单机研究原型，尚无部署级用户认证、分布式队列或完整工程恢复。


## 遥感、InSAR与自然语言流程试用

项目→遥感与栅格资源可上传带CRS的GeoTIFF，或加载两份明确标注合成的栅格和4条邻近设施。处理菜单各工具打开独立窗口，栅格结果有真实透明PNG预览、全分辨率统计和TIFF下载。NDVI对raw×scale+offset校准一次，独立质量/NoData掩膜相交；InSAR须声明数量、单位、方向与参考，统一为正值toward、mm或mm/year，不自动判断垂直沉降。

处理→自然语言流程规划，先选资源、输入目标，再生成计划草稿并核对所有步骤。支持三个模板：NDVI筛选/统计/制图、LOS异常缓冲/邻近设施/制图、学校缓冲医院/制图。生成草稿不执行GIS，点击“执行已检查的任务图”后才计算；修改输入会禁用旧图。计划与工作流历史独立保存。专题图为自包含SVG，含网格、图例、北箭头、来源与近似比例尺，普通浏览器可独立打开或打印。

GeoTIFF上限32MiB/1048576像元/4194304波段单元/16波段，GTiff全部目录与解码块预检；像元点输出完整上限2000。STAC在Earth Search检索最多20条/1MiB元信息；资产 URI与校准值只作元信息，未自动下载像元。详细核对步骤和预期4000/1968/2要素结果见整体验收清单。

生产入口验证命令：

```bash
cd /home/mosan/geospace/frontend
npm run build
npm run preview -- --host 127.0.0.1 --port 5174
```

打开 http://localhost:5174/ 。生产构建注册应用外壳service worker，只缓存应用资源，不缓存/v1、用户数据或像元。PWA的manifest与图标已提供，实际安装、离线启动、升级和手机实机尚未验证。


DSH组合插件位于plugins/dsh-geospace，独立GIS服务仍可由Web/API访问。QGIS真实目录、算法参数与米制缓冲第二实现已接入；安装和范围见[插件说明](plugins/dsh-geospace/README.md)及[QGIS增量验收](docs/阶段C2-QGIS目录与双引擎缓冲验收.md)。运行数据/认证信息不进入Git，完整主模型/UI/跨端验收仍在推进。

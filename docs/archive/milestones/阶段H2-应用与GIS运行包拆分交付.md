# H2 应用与 GIS 运行包拆分交付

2026-10-29。H1实现提交5a1420b已推送，按计划先验独立Web真实对话及AI模型，再进行分包。当前交付无需安装DSH产品，Agent仍使用DSH公开核心接口。

## 交付内容

| 压缩包 | 大小（十进制MB） | 内容 |
|---|---:|---|
| geospace-web-0.1.0.zip | 9.05 | 独立Web、Node宿主、锁定的Agent依赖清单、启动器、GeoAgent约束、浏览器WASM |
| geospace-gis-0.18.0-win32-x64.zip | 175.01 | Windows x64 Python及GIS库、服务源码、许可与分发清单 |
| geospace-gis-0.18.0-linux-x64.zip | 271.79 | Linux x64 Python及GIS库、服务源码、许可与分发清单 |

全部包位于C:/path/to/geospace/releases，同名.zip.json记录SHA256/大小/文件数。应用包不含Node.js与node_modules；首次启动用npm ci --omit=dev安装锁定的139左右个生产依赖，本机Linux安装后约125MiB，平台依赖数有差异。Python GIS运行时的科学库体积仍存在，收益是应用升级不重复下载它，也不再需要DSH界面/通用编程工具。Node尚未捆绑，当前不是完全离线单文件应用。

## 安装与配置

将应用包与本机GIS包解压到同一目录，合并为geospace文件夹。结构为dist、scripts、runtimes/平台；运行包可升级替换，不覆盖用户数据。Windows双击start.cmd，其他平台执行node scripts/start.mjs。安装Node.js24，首启需联网；浏览器打开终端显示的127.0.0.1:18780。

模型配置文件默认放用户目录.geospace/standalone/model.json，样例见应用内model.example.json；主模型提供商和模型ID可沿用DSH，密钥用启动环境变量。无模型配置时手动GIS照常可用，发送对话明确提示缺少配置。浏览器不接收密钥。本次真实测试沿用已授权主模型，但未将其凭据写进交付包，也未修改用户Desktop配置。

默认工程数据与会话放用户目录.geospace/standalone。已有工程通过工程包导出/导入；不要将两个运行中的宿主指向同一数据目录。GEOSPACE_HOME可选独立数据根，GEOSPACE_MODEL_CONFIG、GEOSPACE_RUNTIME_ROOT、GEOSPACE_PORT可分别覆盖模型配置/运行目录/端口，已有GIS服务可通过GEOSPACE_BACKEND_URL选择。

QGIS仍是可选外部引擎；GEOSPACE_QGIS_EXECUTABLE指向本机官方qgis_process。内置分析/遥感/InSAR/制图不要求QGIS或PostGIS/GeoServer。全部平台GIS构建继续沿用原先固定分发与原生CI；本批单独发布及重定位实测为Linux x64和Windows x64。

## 实际验证

- 应用与运行包分别解压至新目录，生产依赖全新安装，从仓库外工作目录启动，没有DSH CLI/Web/Desktop宿主。
- Linux：内置GIS0.18.0就绪，新建工程、独立Agent、缺模型诊断正常。
- Windows：本机Node24.18、全新Windows依赖、原生Python0.18.0启动成功；新建工程并完成100米缓冲，状态succeeded，发布真实成果图层。
- 每个ZIP完整性检查；应用内server/app/skill/锁文件/启动器/说明逐字节对照，GIS包关键后端文件与0.18.0源码逐字节核验，复制E盘前后SHA256一致。
- H1真实模型三轮：缓冲、AI模型草稿、引用严格查询；按工程对话恢复和五节点模型人工运行已验证。见h1-web-acceptance.json、h1-web-dialogue.png、h1-model-run.png。
- 自动检查5项宿主集成、381项共享插件全通过。首批远端[独立Web](https://github.com/IMosanI/geospace-gis-agent/actions/runs/40847477531)与[原项目10作业](https://github.com/IMosanI/geospace-gis-agent/actions/runs/40847477489)全部成功。最终代码402ffb7对应的[独立Web打包](https://github.com/IMosanI/geospace-gis-agent/actions/runs/40850461962)和[10作业检查](https://github.com/IMosanI/geospace-gis-agent/actions/runs/40850461685)也全部成功。

摘要、实测平台/任务编号和大小见evidence/h1-release.json。包内许可保留DSH核心MIT及共享GIS依赖声明。

## 后续边界

真实对话目前在Linux独立Web中验收；Windows完成原生应用/运行包和手动算法，尚未冒称Windows真实主模型、macOS/ARM独立界面或移动实机已验收。受控合成样例不替代真实论文样区、多模型/Jev对照。后续优先打磨独立应用配置体验、桌面封装和按功能安装可选运行扩展；本批不扩大为远程多用户服务。

最终界面检查补修：省略位置的AI模型按拓扑自动排列，空标题显示真实图层/工具名；对编辑视图与保存基准做相同规范化，避免服务默认null字段或补布局造成假“未保存”。新增回归覆盖重新载入、实际编辑及原始保存图不被修改，插件检查共381项通过。

阶段提交：a01de7d方案、5a1420b独立宿主/真实Web、844ad8c分包交付、d214bf0/402ffb7模型载入与编辑修复。最终包SHA与最新CI写入evidence/h1-release.json。

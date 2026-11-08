# GeoSpace 独立 Web

使用独立地图工作台和聊天界面，内部复用 DSH Agent 核心包 0.2.1-rc.3；无需安装 DSH 产品。现有 Python GIS 服务、统一工具、GeoAgent流程、图层/成果引用与模型构建器继续共用。

## 发布包启动

1. 安装 Node.js 24（含 npm）。解压应用包和本机平台的 GIS 运行包到同一目录，应用解压为 geospace 文件夹；独立 GIS 运行包中的 runtimes 解压到用户目录 .geospace 下（也兼容应用旁的 runtimes）。不要把 Windows Python 包用于 WSL/Linux。
2. Windows 双击 start.cmd；Linux/macOS 运行 node scripts/start.mjs。第一次联网安装锁定的 Agent 依赖，后续启动复用。Python GIS 环境已经在运行包中，不需要 pip 或 QGIS 才能使用内置分析。
3. 浏览器打开终端显示的 http://127.0.0.1:18780/。服务只监听本机。

应用和 GIS 运行包独立更新。应用不附带 Node.js 和 node_modules；首次依赖安装需要网络。本批发行 Linux x64、Windows x64 GIS包，其余平台继续沿用已有构建管线，独立应用实机验收另行记录。

独立运行包可与 DSH 插件共用，默认查找 `~/.geospace/runtimes/平台/manifest.json`，自定义目录使用 `GEOSPACE_RUNTIME_ROOT`。QGIS 工具库和 GIS 服务检查中的“QGIS 环境与路径”支持自动检测与验证后保存路径。

## 模型配置

将 model.example.json 复制到用户目录 .geospace/standalone/model.json，填写提供商地址、协议和模型 ID。apiKeyEnv 仅为环境变量名称；密钥通过启动环境提供，不写到浏览器或公开配置示例。可直接复用 DSH 中同提供商的 providers 字段和默认 provider/model，但本应用不自动读取 DSH 私人凭据。

也可以用 GEOSPACE_MODEL_CONFIG 指定配置文件。配置后重新启动应用。无模型配置时地图、数据导入和手动工具仍可用。

## 数据与可选引擎

默认工程、托管影像及对话保存在用户目录 .geospace/standalone，应用升级保留。已有 DSH 工程通过“工程→导出/导入工程包”迁移；不要将运行中的两个服务指向同一数据目录。原 Desktop 配置和数据不会自动迁移或删除。

GEOSPACE_HOME 指定独立数据根目录；GEOSPACE_RUNTIME_ROOT 指定解压后含 manifest.json 的平台运行目录。已有服务可以用 GEOSPACE_BACKEND_URL 连接，必须是本机回环 HTTP 地址。

QGIS 为可选外部引擎：GEOSPACE_QGIS_EXECUTABLE 指向本机 qgis_process 官方可执行文件或启动脚本。PostGIS/GeoServer 为可选服务器；在扩展管理中按模块启停。内置矢量、栅格、遥感、InSAR及制图功能不要求这些外部服务。

## 可选 Earth Engine

0.2.0应用与0.19.0 GIS增加GEE独立扩展。首批支持官方Sentinel-2 SR Harmonized目录、按AOI/日期查询，以及云端NDVI→GeoTIFF→本地分析/制图。对话中直接说明研究范围、时间与目标，助手可使用已配置来源检索场景，无需手工下载上传。

服务端启动环境配置 GEOSPACE_GEE_PROJECT 为已登记Cloud项目ID；通过 GEOSPACE_GEE_SITE 指向安装Earth Engine SDK的可选Python site-packages目录。SDK与GIS服务使用同一操作系统及兼容Python版本；认证由服务运行账号通过官方 ee.Authenticate 在本机完成，已有本人凭据可复用。聊天、模型与工程包不接受密钥。

可用单独Python虚拟环境安装 earthengine-api==1.7.50，再将该环境site-packages路径赋给GEOSPACE_GEE_SITE；源码仓库有 integrations/earthengine/sdk-requirements.txt。核心GIS运行包不要求安装此SDK。发布包也附带同一SDK版本清单，可用服务端自己的Python/pip安装至独立目录；不要把其他操作系统或Python版本的完整site-packages目录复制过来。服务启动后在“扩展管理”启用Earth Engine；配置和认证失败只影响云功能。

当前默认最多返回5景，后端上限10景；日期结束日不含，查询最长366日。云算NDVI只对已检索的工程场景执行，原10米B4/B8网格、反射率一次标定、SCL4/5/6掩膜（20米分类最近邻对齐），向外对齐矩形最多262144像元。超预算不会自动降分辨率。当前不支持任意EE代码、任意集合或大范围异步导出。

助手可保存“固定云场景→GEE NDVI→本地栅格工具”的模型；在模型构建器选择云节点可审查场景、日期、范围和投影，再由用户运行。云场景元数据版本不等同GEE提供方永久锁定的像元版本；真实成果的文件摘要和方法来源会保存。跨环境导入模型JSON会清空固定引用，需在目标工程重新检索并绑定场景。

## 对话与模型

每个工程使用独立持久会话。刷新或服务重启后重新打开工程可恢复消息，未发送草稿与引用保存在当前浏览器。引用在提交时重新校验资源版本，失效会阻止发送。停止助手会取消模型请求；已经提交的 GIS 任务需在任务列表单独取消。

聊天首次连接读取历史快照，之后只推送新增文本、消息和工具状态。断线按游标补发，游标过期或服务重启时重新同步快照。工作台在活动任务期间快速刷新，空闲与后台页面降低频率；重新聚焦会检查更新。

“生成分析模型”填入草稿，助手按真实目录校验并保存模型。模型构建器载入审查后由用户点击运行。模型保存不代表计算完成，最终成果在任务与成果中查看并定位。

## 源码开发

先在 packages/gis-core 运行 npm ci，再在本目录 npm ci、npm test、npm run build。共享工作台、样式、Worker、WASM 与 Agent 工具由 @geospace/gis-core 的公共接口提供，独立 Web 构建不要求安装或构建 DSH 插件。通过 GEOSPACE_RUNTIME_ROOT 指定现有平台运行目录，npm start 启动。公共契约见 packages/gis-core/README.md。

构建后运行 node scripts/verify-release.mjs，可在仓库外仅安装生产依赖并验证 HTTP、服务诊断和 WASM 资源。应用打包使用 python3 scripts/pack.py --output <目录>；独立通用 GIS 运行包使用仓库脚本 `python3 scripts/pack_gis_runtime.py <平台> --output <目录>`；旧 Web 合并布局仍可通过本脚本平台参数构建。

当前为本机单用户 Web，尚不提供远程多用户认证、桌面安装器或离线 Node依赖整包。许可见 THIRD_PARTY_NOTICES.md。

## QGIS与ArcGIS Pro桌面兼容

应用0.3.0 / GIS0.20.0提供同工程助手与模型深链接，配套QGIS原生Qt插件和Pro Python工具箱。Pro3.0/.NET6侧栏为编译预览，GUI仍待安装验收。桌面快照与成果均通过服务API交换，样式、视图与原生工程/模型不做无损互转。使用见 integrations/desktop/README.md（源码仓库）或各适配器包内README。

ArcPy为可选已许可本机环境。在启动进程设置 GEOSPACE_ARCPY_PYTHON 指向Pro原生Python，例如 E:/Pro/bin/Python/envs/arcgispro-py3/python.exe；在扩展管理启用ArcGIS Pro。用户可在工具/模型中选择注册的四项ArcPy实现，默认内置分析不依赖该环境。不附带或自动安装ArcPy，不自动读取用户Pro账户。

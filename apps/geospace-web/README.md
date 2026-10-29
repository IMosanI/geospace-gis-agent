# GeoSpace 独立 Web

使用独立地图工作台和聊天界面，内部复用 DSH Agent 核心包 0.2.1-rc.3；无需安装 DSH 产品。现有 Python GIS 服务、统一工具、GeoAgent流程、图层/成果引用与模型构建器继续共用。

## 发布包启动

1. 安装 Node.js 24（含 npm）。解压应用包和本机平台的 GIS 运行包到同一目录，两者合并为 geospace 文件夹。不要把 Windows Python 包用于 WSL/Linux。
2. Windows 双击 start.cmd；Linux/macOS 运行 node scripts/start.mjs。第一次联网安装锁定的 Agent 依赖，后续启动复用。Python GIS 环境已经在运行包中，不需要 pip 或 QGIS 才能使用内置分析。
3. 浏览器打开终端显示的 http://127.0.0.1:18780/。服务只监听本机。

应用和 GIS 运行包独立更新。应用不附带 Node.js 和 node_modules；首次依赖安装需要网络。本批发行 Linux x64、Windows x64 GIS包，其余平台继续沿用已有构建管线，独立应用实机验收另行记录。

## 模型配置

将 model.example.json 复制到用户目录 .geospace/standalone/model.json，填写提供商地址、协议和模型 ID。apiKeyEnv 仅为环境变量名称；密钥通过启动环境提供，不写到浏览器或公开配置示例。可直接复用 DSH 中同提供商的 providers 字段和默认 provider/model，但本应用不自动读取 DSH 私人凭据。

也可以用 GEOSPACE_MODEL_CONFIG 指定配置文件。配置后重新启动应用。无模型配置时地图、数据导入和手动工具仍可用。

## 数据与可选引擎

默认工程、托管影像及对话保存在用户目录 .geospace/standalone，应用升级保留。已有 DSH 工程通过“工程→导出/导入工程包”迁移；不要将运行中的两个服务指向同一数据目录。原 Desktop 配置和数据不会自动迁移或删除。

GEOSPACE_HOME 指定独立数据根目录；GEOSPACE_RUNTIME_ROOT 指定解压后含 manifest.json 的平台运行目录。已有服务可以用 GEOSPACE_BACKEND_URL 连接，必须是本机回环 HTTP 地址。

QGIS 为可选外部引擎：GEOSPACE_QGIS_EXECUTABLE 指向本机 qgis_process 官方可执行文件或启动脚本。PostGIS/GeoServer 为可选服务器；在扩展管理中按模块启停。内置矢量、栅格、遥感、InSAR及制图功能不要求这些外部服务。

## 对话与模型

每个工程使用独立持久会话。刷新或服务重启后重新打开工程可恢复消息，未发送草稿与引用保存在当前浏览器。引用在提交时重新校验资源版本，失效会阻止发送。停止助手会取消模型请求；已经提交的 GIS 任务需在任务列表单独取消。

“生成分析模型”填入草稿，助手按真实目录校验并保存模型。模型构建器载入审查后由用户点击运行。模型保存不代表计算完成，最终成果在任务与成果中查看并定位。

## 源码开发

先在 plugins/dsh-geospace 安装依赖并构建共享工作台/WASM，再在本目录 npm ci、npm test、npm run build。通过 GEOSPACE_RUNTIME_ROOT 指定现有平台运行目录，npm start 启动。

当前为本机单用户 Web，尚不提供远程多用户认证、桌面安装器或离线 Node依赖整包。许可见 THIRD_PARTY_NOTICES.md。

# G6 DSH 0.2.1-rc.3版本兼容

2026-10-27。插件0.1.36，GIS核心0.17.1。目标为兼容本机新版DSH，同时保留已验收的旧版接口。

## 接口核对

本机C:/path/to/dsh/resources/app.asar确认Desktop 0.2.1-rc.3，构建be72761。提取本地发布物对照rc.2：dsh-tools注册/执行、Session Controller、SessionProvider、引用编解码实现保持一致。Input Trigger变动主要为构建样式类；Conversation新增appendDraft/whenDraftExists和视图收纳，Sidebar新增入口固定/更多菜单。

现有GIS使用公开插槽、工程会话引用与语义草稿绑定，未发现需要改写的破坏性接口变化。继续保留旧版bindDraftMirror及新版bindDraftPersistence路径，沿用GIS自己的CSS与稳定data属性，不依赖生成类名。本次没有为了适配而重写GIS计算或DSH对话组件。

## 实现和验证

- dsh-tools peer明确支持0.2.0-rc.2、0.2.1-rc.2、0.2.1-rc.3。Slots开发依赖固定rc.3。
- CI插件作业改为三个版本矩阵，每个分别安装真实tools/slots包后测试和构建。未来版本仍需验证后加入，未用通配范围宣称兼容。
- 本地三个版本分别运行全部367项插件检查，全部通过；恢复锁文件依赖后构建通过。
- 独立安装0.2.1-rc.3 CLI，在新的测试profile、GIS工程库副本和18772端口验证。实际Web加载既有3图层、工程助手、GIS引用菜单；选择schools芯片后刷新并重新打开工程，引用草稿恢复；三维地图定位显示学校及缓冲。
- 新原生插件管理显示主组件与8子组件运行。停用主组件后8子组件等待依赖；启用后9组件恢复，GIS服务在线、工程3图层和历史2任务保持。
- 隔离Web未配置主模型，以上验证覆盖宿主兼容和GIS运行链路，不作为真实LLM分析质量验收。

证据：evidence/g6-dsh-compat.json；截图：evidence/g6-rc3-web.png。

## 交付

Windows用户安装C:/path/to/geospace/releases/geospace-dsh-gis-0.1.36-win32-x64.tgz。升级后重新加载插件；若仍显示旧版客户端，完全退出DSH和托盘再打开。GIS核心仍为0.17.1，继承G5成果显示修复。

用户Desktop配置、默认模型及原工程库没有修改。仅新建隔离测试profile；测试停启前备份其cordis.patch.yml，最终主组件恢复启用。未在用户Desktop上代装。

远端Project checks 40457062430共10作业全部成功，包含三个DSH版本测试/构建、后端、旧Web和Windows/Linux x64/ARM64/macOS Intel/Apple Silicon原生运行包检查。发布包逐成员与SHA-256核对通过，摘要见evidence/g6-release.json。异常NDVI源CRS核实和真实主模型五类任务仍按G5待办推进。

# G2 DSH 0.2.1-rc.2适配

2026-10-18，本批适配与Web/原生验证完成。用户本机C:/path/to/dsh/resources/app.asar中的Desktop与内置CLI均为0.2.1-rc.2，构建332895e0f7c9d4dbfb29729f5eb367fa263ff986。Electron version文件44.7.0并非DSH版本。开发测试原为0.2.0-rc.2；本轮使用同版本独立Web运行时核对实际接口，用户Desktop配置与默认模型不改写。

核对重点为主工作台插槽/SessionProvider、工程会话、内嵌对话、输入引用与新语义草稿、Host工具和流式代理、9个原生组件启停及内置服务。Cordis为4.0.5，Schemastery为3.18.5，DSH工具/客户端模块0.2.1-rc.2；只修改真实变化涉及的边界。插件拟升0.1.33，承接G1代码与完整后端回归，完成新版Web验证后再打包；Desktop仍由用户安装。

分步：保存G1源码提交6d8f20e；核对/更新新版依赖并完成必要适配与定向检查；使用隔离Web工程验证真实交互；运行包、文档、进度与分步提交。验证结果后补，不用仅版本号变更代替运行验证。

## 实现与Web验收

插件0.1.33保留两个DSH工具版本，Cordis约束改为~4.0.4、Schemastery为~3.18.4，允许新宿主的4.0.5/3.18.5；ui-slots定向升级0.2.1-rc.2并使用真实SlotCore检查。新版会话/工厂插槽仍兼容，无需重写Agent框架或复制DSH界面。

实际修正三个相连问题：自定义嵌入View补上bindDraftPersistence/inputActions.persistDraft语义草稿绑定，旧版继续bindDraftMirror；空白会话也保留可伸展的View区域，把输入框置于底部，避免原生引用菜单被滚动区域裁切；旧文本引用恢复用显式Session作为Cordis事件分发主体，并将已有引用芯片的剪贴板坐标转换为编辑坐标，防止跨会话和多引用恢复错误。

独立DSH 0.2.1-rc.2 Web（127.0.0.1:18771），新profile与原测试GIS库副本：工作台/3个既有图层和历史任务正常加载；内嵌会话可用；键盘@与按钮菜单鼠标选择学校/遥感图层均成功；刷新后两个引用及前缀原样保留；9组件运行，停用主组件撤下工作台、8子组件等待依赖，重启后服务/工程/任务/引用恢复。Python GIS窗口读取包内3.14.8及八个库，使用学校图层执行报告，真实返回feature_count=2。

后端1453通过/18跳过，插件360通过并构建成功。Linux解压迁移包原生检查已通过：旧CCB JSON、Shapefile/TIFF、缓冲/统计/PNG及Python报告/矢量/栅格三类成果，停止重启保持。Windows本机完整包也已完成真实原生验证；其余平台原生CI均通过。未配置测试主模型API Key，不把本次界面/Host兼容测试算作真实LLM五类任务完成。没有修改用户Desktop配置、默认模型或原工程存储；独立测试profile为新建。

## 最终交付

实现ba74ff0已推送，[Project checks 39102747705](https://github.com/IMosanI/geospace-gis-agent/actions/runs/39102747705)8个作业全部成功：后端1468通过/3个真实GeoServer集成测试跳过，插件360通过、旧Web73通过及构建；Windows、Linux x64/ARM64、macOS Intel/Apple Silicon均完成原生运行包验证。Windows本机还在现有PostGIS环境变量下验证插件受管服务可运行全部六类验收任务并停止重启；合成数据生成单独清理子进程GIS环境变量，不修改系统设置。

补充Web：真实上传旧CCB JSON新建独立工程，两个缺源图层分别通过Shapefile ZIP和TIFF恢复；点半径7/点色、栅格第2波段/heat色带/0.65透明度均保留。G1工程兼容与Python核心由本批合并验证收尾，仍不代表冻结47项及真实主模型论文实验全部验收。

五个平台0.1.33包已复制到C:/path/to/geospace/releases，逐包校验SHA-256；所有包client.js与实际Web测试构建逐字节一致。Windows用户安装geospace-dsh-gis-0.1.33-win32-x64.tgz；完全退出DSH及托盘后，通过插件添加本地包，重新启动。当前用户Desktop 0.2.1-rc.2对应此包；本轮没有替用户安装。内置GIS为0.17.0，外接服务需同步更新，不能继续以旧服务替代本包接口。

机器记录：[g2-dsh-compat.json](../../evidence/g2-dsh-compat.json)。Web截图：[引用菜单与双引用草稿](../../assets/g2-dsh-references.png)、[Python窗口](../../assets/g2-python-web.png)。本轮只新建隔离测试profile，用户Desktop配置/默认模型未改。

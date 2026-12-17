# F2 插件内置GIS运行时

2026-10-17，插件0.1.30/GIS0.16.0。Windows x64完整包自带Python与GIS核心，由DSH主组件自动启动、等待就绪和停止。既有四层协议、35项逻辑工具、11项浏览器实现和8个子系统开关保持复用。

## 使用与数据保留

新安装未填写服务地址时使用内置模式，无需系统Python、pip或WSL，首次使用不在线安装依赖。已填写backendUrl的配置继续原外接服务；serviceMode=bundled可明确切换内置，external可明确使用外接。GEOSPACE_BACKEND_URL显式环境覆盖仍优先。

默认数据目录为Windows用户目录下.geospace/gis-data，可设置dataDirectory；工程、原始栅格和任务独立于插件安装路径，升级或禁用不删除。旧WSL工程先在原服务保存工程包，再切换内置并打开工程包，不自动移动数据库。不同管理profile使用独立数据目录，同一目录的第二个内置实例会被独占锁拒绝。

工作台“工程 → GIS服务检查”显示内置/外接模式、版本、临时回环端口、依赖、数据目录及日志。启动中自动等待，失败后可“重新连接”重试。关闭主组件或退出DSH通过stdin管道通知子进程优雅停止；宿主异常退出导致管道EOF也会停止。已有计算遵循原持久任务租约，恢复后继续检查资源版本；显式外接服务不由插件终止。

## 运行包与架构

包内为官方CPython 3.14.4嵌入发行版、47个固定wheel、后端代码、PROJ/GDAL数据、Matplotlib字体及合成演示数据。runtime/win32-x64.lock.json固定文件版本和SHA256；构建器验证摘要，解释器许可证及wheel元数据/许可证随包保留。用户端不运行pip。依据[官方嵌入发行说明](https://docs.python.org/3.14/using/windows.html#the-embeddable-package)，依赖作为应用组成部分交付。

管理器仅启动包内受控入口，监听127.0.0.1临时端口；核对服务实例UUID/PID和ready，限制启动等待。启动服务与GIS工作进程均显式使用UTF-8并隐藏Windows控制台。新增Host启动路由只用于已有认证工作台，不把任意命令或进程操作交给Agent。新启动失败不强行结束占用端口的外部服务。

QGIS、PostGIS、GeoServer的接入代码包含在插件中，但这些可选引擎/服务器仍独立安装或连接。GIS核心缓冲、栅格、制图等无需安装QGIS。当前交付Windows x64；Linux开发runtime显式标记development并禁止打入完整发布包，其他OS免环境包未声称完成。

## 验证证据

| 验证环境 | 实际结果 |
|---|---|
| Windows原生Node24＋包内CPython | 不使用系统Python；真实EPSG:3857中文Shapefile ZIP、双波段标定TIFF导入成功 |
| Windows原生后台工作进程 | 米制缓冲、波段统计、PNG专题制图均succeeded，QGIS状态optional_missing |
| Windows停止/恢复 | 服务重新启动后4个成果/输入图层ID保持；显式停止成功；合成演示资源接口可用 |
| 默认编码兼容 | 本机-X utf8=0复现GBK读取中文清单失败，修正UTF-8服务/工作进程及显式资源解码后，强制非UTF8环境验证成功 |
| 隔离DSH Web | 使用现有Linux虚拟环境的开发wrapper，真实上传GeoJSON、新建工程、GIS服务100米缓冲成功 |
| Web原生组件生命周期 | 关闭主组件后55543端口停止监听、侧栏工作台撤销、子组件等待依赖；重新开启产生新PID和56729端口，工程/两个图层/任务记录保持 |
| 原工程保留 | 只读核对原c1存储14个工程ID与F1一致，没有自动迁移或覆盖 |

352项插件检查/构建、15项本机服务和身份检查通过；后台新增真实子进程用例验证stdin EOF、目录独占、任务完成与恢复。Windows CI新增独立构建与原生执行作业。[最终CI](https://github.com/IMosanI/geospace-gis-agent/actions/runs/38988964352)四作业全部success：1440后端含真实PostGIS、352插件、73旧Web及构建，3项真实GeoServer用例因未配置服务跳过。独立Windows作业从固定依赖重新构建，内置解释器启动约3268ms，缓冲/波段统计/PNG制图均succeeded，停止和重启保留通过。

实际机器证据见[evidence/f2-bundled-runtime.json](../../evidence/f2-bundled-runtime.json)。Web截图明确为Linux开发环境，Windows结论来自原生运行包和独立Windows CI，不将两者混同为Desktop最终安装验收。

![Web内置服务管理验证](../../assets/f2-managed-service.png)

## 分步提交与交付

方案47e7a6e、内置运行时90fa581、Windows UTF-8与演示资源修复c3c3bbe、诊断版本测试b624dda已推送。最终文档和实际截图独立提交。完整包：C:/path/to/geospace/releases/geospace-dsh-gis-0.1.30.tgz，181892300字节（约182MB），解压文件合计约536MiB；9376个成员与当前构建逐字节一致，包含Windows运行时和演示数据，不含Linux开发wrapper及Python缓存。SHA256：90817db7a6b5f3ca9e5e0bb902630437a58762cbb31177d321b0b6a01ae3bcbe。

仅隔离测试配置变更：.state/dsh-web-b1/profiles/web/package.json第5行将测试依赖指向f2-linux-plugin；b1-overlay.yml第3行将backendUrl替换为独立dataDirectory。上述文件及原生开关profile补丁已先备份为*.f2-before-20261017；所有组件最终开启。用户Desktop配置、默认模型及凭据未改，Desktop更新由用户自行安装。

F2交付不代表整个研究完成。用户Desktop安装与旧工程迁移验收、Linux/macOS原生运行包、旧CCB工程兼容与Python需求、默认主模型五类任务/Jev消融及跨端实证继续排期，手机实机后置。

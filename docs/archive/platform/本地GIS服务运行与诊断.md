# 本地 GIS 服务运行与诊断

适用于GIS服务0.17.0＋DSH插件0.1.33。Windows x64、Linux x64/ARM64、macOS Intel/Apple Silicon完整包均包含CPython、固定GIS依赖和后端代码，由插件管理生命周期。下面WSL章节保留给已有开发部署和旧工程导出，不是完整包的必需安装步骤。

## 当前开发机：Desktop 已切换插件内置服务（2026-10-20）

本机DSH Desktop已安装0.1.33，但旧配置仍有backendUrl=http://127.0.0.1:18768。auto模式按约定继续使用此地址；原WSL服务未运行，因此重新打开宿主仍显示未连接。完整包安装成功不代表既有外接配置已迁移。

本次先备份Desktop配置，将原SQLite以在线备份接口复制到C:/path/to/geospace/gis-data，并复制校验托管栅格与上传目录；14个工程ID一致，数据库完整性及文件摘要检查通过，原目录保留。然后在主组件配置新增serviceMode=bundled和dataDirectory=C:/path/to/geospace/gis-data。既有backendUrl保留，但bundled模式忽略它；Agent的workspaceRoot保持原值。配置备份和私有迁移记录保存在用户.dsh目录，不进仓库。

DSH已自动重载并从插件内启动Windows Python，实际GIS版本0.17.0、ready=true、工程列表14项。Desktop实操观察到右上角“GIS 服务在线”，原工程的3个图层与栅格地图正常显示。本机现在无需运行下面历史WSL启动入口，也无需重装插件或再重启DSH。

内置服务由宿主分配回环端口，重启后可能改变；不要把本次临时端口固化到backendUrl。需要查看当前模式、地址和数据目录时，使用“工程 → GIS服务检查”。同类旧外接部署切换前，应先备份并迁移完整工程数据；本次人工迁移不是插件自动迁移功能。详见[阶段G3记录](../milestones/阶段G3-Desktop内置服务切换.md)。

## 选择宿主平台并自动运行

通过DSH插件页安装geospace-dsh-gis-0.1.33-平台.tgz，完全退出宿主（包括托盘）后重开。平台取win32-x64、linux-x64、linux-arm64、darwin-x64或darwin-arm64。Web按DSH服务器的平台选择，浏览器所在手机/电脑不需要安装运行包。Linux要求glibc 2.28+，不支持Alpine/musl；macOS要求15+，Intel/Apple Silicon分别安装原生架构包。错平台由安装元数据与运行清单检查拒绝，旧系统会显示原因。

新配置自动启动内置核心；已有backendUrl继续原服务。切换时，在主组件配置把serviceMode设为bundled；GEOSPACE_BACKEND_URL显式环境覆盖仍优先，若设置了该变量需按实际用途调整。工作台会等待启动完成，状态显示“插件内置 · 自动管理”，不需要手工启动Python或WSL。用户端不运行pip或在线安装GIS依赖。

默认数据目录为DSH宿主用户主目录下.geospace/gis-data，dataDirectory可指定该宿主上的另一可写目录。Windows填写Windows路径，Linux/macOS填写POSIX路径。运行日志在该目录.service/bundled.log，工作台“工程 → GIS服务检查”可查看实际地址、模式、目录和依赖。不要把插件安装目录作为数据目录。同一目录不允许两个内置实例同时打开；不同profile分别选目录。

已有WSL工程：先连接原服务，逐工程保存工程包；切换内置服务后打开工程包。原数据库和资源不会自动搬迁或删除，也不会通过修改源CRS来冒充恢复。关闭主组件或退出宿主会停止内置进程并保留工程；重新开启恢复同一目录。意外退出后，持久任务按原租约恢复。点击“重新连接”可重试启动失败，日志保留具体原因。

QGIS、PostGIS和GeoServer为可选独立引擎/服务；浏览器和内置GIS分析不要求安装QGIS。四个POSIX目标均已从tgz解压后在原生CI完成导入、缓冲/统计/制图和重启保持，Linux自包含包另完成DSH Web交互。macOS的Desktop交互及系统签名提示仍待用户实机验收，不通过自动关闭系统保护来跳过。详见[阶段F2](../milestones/阶段F2-插件内置GIS运行时.md)与[跨平台验收](../milestones/阶段F3-跨平台GIS运行包.md)。

## 原开发机外接模式（历史部署）

以下为切换内置服务前的外接部署记录。当时恢复 http://127.0.0.1:18768，保留原来的14个工程及资源目录。更新后，在“工程 → GIS 服务检查”查看实际加载的插件/服务版本、地址、环境与错误。新版插件需要完全退出DSH，包括托盘，再打开。

旧薄插件包依赖独立Python服务；0.1.30起完整运行包已包含Python/GIS核心，由宿主管理独立进程。外接模式仍需单独维护服务版本，若配置地址与实际监听端口不同，应在DSH插件配置中核对backendUrl或GEOSPACE_BACKEND_URL。地址仅允许本机回环HTTP；当前版本不是远端多用户部署。

## Windows Desktop 双击启动（历史外接模式）

双击 `C:\path\to\geospace\启动GIS服务.cmd`，等待数秒，在工作台点“重新连接”，无需重装插件或重新启动DSH。该文件对应仓库的 `scripts/start_desktop_gis.cmd`，显式调用Ubuntu里的 `scripts/gis_service_wsl.sh`，沿用18768端口、原来的 `.state/c1-api-evidence` 工程目录及本机QGIS路径。

WSL被关闭或Windows重启后，原Linux服务会退出；仅重启DSH、点击“重新连接”都不会启动Python服务。后台Linux进程也不能保证WSL一直运行。新入口先使用原控制器检查并启动服务，再让WSL客户端等待该服务进程退出，避免启动命令结束后失去WSL运行会话。已有同目录服务时复用同一PID，不覆盖工程；原来的status/stop命令继续可用，停止服务后等待程序自动退出。

本机已验证：Windows访问18768返回GIS0.10.0、ready=true，14工程保留；独立18771端口完成首次启动、重复启动复用PID、停止后两个等待程序均正常退出；控制器10项定向检查通过。没有修改Desktop配置、安装计划任务或注册开机自启。换电脑需按实际WSL发行版、源码目录、工程目录与QGIS位置调整启动文件。

## Linux/WSL 启动

在源码目录执行：

```bash
cd /path/to/geospace
.venv/bin/python scripts/gis_service.py doctor --port 18768 --state-dir .state/c1-api-evidence
.venv/bin/python scripts/gis_service.py start --port 18768 --state-dir .state/c1-api-evidence --qgis-executable /mnt/c/path/to/QGIS/bin/qgis_process-qgis.bat
.venv/bin/python scripts/gis_service.py status --port 18768
```

state-dir明确选择已有工程目录，不删除/重建数据库。另一台电脑首次部署可用新的 .state/gis-service 目录；不要把临时验收目录当用户工程目录。QGIS路径是当前开发机的显式配置，其他环境请填写自己的qgis_process或交给PATH；内置工具不要求QGIS。

新环境先创建Python虚拟环境并安装backend/requirements.txt，然后doctor/start。doctor只检查依赖安装元信息，实际启动与诊断确认可运行性；未声称传递依赖/PROJ网格/字体全部锁定。进一步平台环境冻结仍在后续计划中。

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python scripts/gis_service.py doctor
.venv/bin/python scripts/gis_service.py start
```

排查启动日志时可用serve前台运行，便于查看退出原因。start在POSIX后台创建独立会话，Windows分支使用隐藏进程；本轮实际验证的是Linux/WSL，原生Windows/macOS尚未实机验收。主机重启、WSL关闭会停止Linux服务，目前没有安装自启动任务或更改系统服务。从Windows启动WSL服务优先使用上面的双击入口，或在保持打开的终端中使用serve；不要把单次start当作开机自启动保证。

## 停止与恢复

```bash
.venv/bin/python scripts/gis_service.py stop --port 18768 --state-dir .state/c1-api-evidence
.venv/bin/python scripts/gis_service.py start --port 18768 --state-dir .state/c1-api-evidence --qgis-executable /mnt/c/path/to/QGIS/bin/qgis_process-qgis.bat
```

stop核对启动记录、服务实例UUID和PID，只给匹配的实例发送停止信号；记录失效/端口被其他进程使用时明确拒绝，不根据旧PID强杀。记录位于所选目录的 .service/runtime.json，日志为 .service/service.log。不会删除工程、栅格原文件或数据库；不为用户配置写密码。

同一实例重复start返回already_running。端口被其他应用占用时失败，不终止占用进程；选择其它端口后，DSH配置须指向相同端口。受管理start会读取工程入口初始化既有持久任务执行器，恢复行为仍遵守租约和资源版本检查。停止服务与取消具体分析任务不同；需要取消某任务请使用工作台任务按钮。

PostGIS密码只在服务内存中，重启后需要在工程数据库窗口重新连接；既有已导入空间快照仍保存。完整备份应包含SQLite和托管栅格/产物，而不是只复制数据库文件。

## 诊断如何理解

- 服务未监听/连接失败：先检查启动进程、地址和端口；不会一直保持“等待”。
- 检查超时：Host检查约5秒，客户端约8秒；工程/目录初次读取最多15秒。诊断失败可重试，不改变GIS参数。
- 旧服务缺诊断接口：核对地址并更新Python服务；不能只更新客户端。
- 协议/能力不兼容：同时更新Host/Client插件和服务；初次连接不加载工程与工具目录，并给出原因。
- QGIS未配置：内置分析仍可用；找到程序也不证明所有算法都已验证。
- DSH登录失效/插件接口未加载：重新登录，或完全退出后重开。诊断不读取模型密钥、不调用Jev/主模型或外部数据库。

服务依然是本机个人模式：外部浏览器/手机方案需认证HTTPS Host及资源/用户边界，不能直接将当前API改绑0.0.0.0暴露公网。


2026-10-15 B2.1：原18768已升级GIS0.11.0，14工程ID保留；工程包需插件0.1.24与project_packages能力。仍可使用双击启动入口，不需要改DSH默认模型或密钥。新功能与边界见阶段B2-工程图层快照包。


## 0.1.34：本机 QGIS 路径

内置 GIS 核心不包含完整 QGIS。需要 QGIS 算法时，在主组件配置中设置 qgisExecutable 为宿主的 qgis_process 或官方启动脚本绝对路径。例如本机 Windows 为 C:/path/to/QGIS/bin/qgis_process-qgis.bat；Linux 为其实际 qgis_process 路径。配置传入内置服务；外接服务仍由其管理员设置 GEOSPACE_QGIS_EXECUTABLE。WSL 访问 Windows 安装时使用 /mnt/c/path/to/QGIS/bin/qgis_process-qgis.bat。

工具目录加载成功不等于全部算法输入输出均已支持；以具体算法的执行参数说明为准。路径变更后重新加载插件，使内置服务使用新配置。本批未更改用户 Desktop 配置。

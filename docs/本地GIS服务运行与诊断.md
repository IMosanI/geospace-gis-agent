# 本地 GIS 服务运行与诊断

适用于GIS服务0.5.0＋DSH插件0.1.17。源码与虚拟环境位于WSL的 /home/mosan/geospace；E:/geospace是文档与发布包镜像。推荐Python 3.12（CI），本机Python 3.14也已通过回归。Node构建继续沿用现有锁文件和DSH 0.2.0-rc.2公开SDK。

## 当前本机使用

本轮已恢复 http://127.0.0.1:18768，保留原来的14个工程及资源目录。更新后，在“工程 → GIS 服务检查”查看实际加载的插件/服务版本、地址、环境与错误。新版插件需要完全退出DSH，包括托盘，再打开。

GIS服务与DSH插件是两个进程/交付物：只安装tgz不会安装Python/QGIS。当前宿主地址仍使用原配置，不修改默认模型、密钥或DSH配置；若显示8768而实际服务为18768，应在DSH既有插件配置中核对backendUrl，或用GEOSPACE_BACKEND_URL显式覆盖该宿主进程。地址仅允许本机回环HTTP；当前版本不是远端多用户部署。

## Linux/WSL 启动

在源码目录执行：

```bash
cd /home/mosan/geospace
.venv/bin/python scripts/gis_service.py doctor --port 18768 --state-dir .state/c1-api-evidence
.venv/bin/python scripts/gis_service.py start --port 18768 --state-dir .state/c1-api-evidence --qgis-executable /mnt/e/QGIS/bin/qgis_process-qgis.bat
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

排查启动日志时可用serve前台运行，便于查看退出原因。start在POSIX后台创建独立会话，Windows分支使用隐藏进程；本轮实际验证的是Linux/WSL，原生Windows/macOS尚未实机验收。主机重启、WSL关闭会停止Linux服务，目前没有安装自启动任务或更改系统服务。若WSL环境会随终端退出结束，使用serve保持前台运行；不要把start当作开机自启动保证。

## 停止与恢复

```bash
.venv/bin/python scripts/gis_service.py stop --port 18768 --state-dir .state/c1-api-evidence
.venv/bin/python scripts/gis_service.py start --port 18768 --state-dir .state/c1-api-evidence --qgis-executable /mnt/e/QGIS/bin/qgis_process-qgis.bat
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

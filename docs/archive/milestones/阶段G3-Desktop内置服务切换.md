# G3 实际 Desktop 内置服务切换

2026-10-20：修复用户安装DSH插件0.1.33后“打开还是没有连接到服务”。本次操作针对用户实际Windows Desktop；沿用已安装运行包，不发布新版本。

## 原因与修复

Desktop保留backendUrl=http://127.0.0.1:18768，serviceMode缺省为auto，按配置继续连接旧WSL服务。原服务停止，而完整运行包不会自动覆盖既有外接地址。这是配置切换未完成，不能用先前隔离Web/原生包测试代替实际Desktop部署验收。

先备份用户Desktop的cordis.patch.yml，再将原WSL工程库以SQLite backup复制到C:/path/to/geospace/gis-data，复制rasters和uploads并逐文件核对SHA-256。迁移前没有待执行/运行中的任务；复制后数据库integrity_check=ok，14个工程ID一致，1个托管TIFF摘要一致。原数据库和源文件保留；旧日志与测试证明文件无需迁入新运行目录。

配置在第1516行新增serviceMode: bundled，第1517行新增dataDirectory: C:/path/to/geospace/gis-data。旧backendUrl及Agent workspaceRoot保留，前者在bundled模式不参与选址。完整配置备份位于C:/Users/<user>/.dsh/backup-geospace-bundled-20261020-223528/cordis.patch.yml，私有迁移记录同目录保存；不提交用户配置或工程数据。

DSH自动重载配置，启动插件dist/runtime/win32-x64内的Python，GIS进程父进程为当前DSH Host，状态目录为上述E盘路径。没有终止宿主、改变默认模型或使用新安装包。内置进程与宿主生命周期关联，不依赖旧WSL服务运行；保留的workspaceRoot是助手工作区配置，与GIS服务运行位置分别管理。

## 验证

- 实际Windows服务/v1/system/status返回GIS0.17.0、ready=true、Python3.14.4，存储和包内GIS依赖正常。
- 实际/v1/projects返回14个工程；迁移时全部ID与原库一致。
- computer-use选择唯一DeepSeek Harness窗口，实际界面显示“GIS 服务在线”；既有工程3图层加载，地图上栅格内容可见，助手原对话仍在。
- 无业务代码更改；使用上述配置、迁移和真实Desktop观察验证，不重复与本次配置无关的全量测试。

本次端口为宿主动态分配的回环端口，不应复制为后续固定backendUrl。用户不需再重装或重启；以后在“工程 → GIS服务检查”查看实际模式和路径。该批仅解决部署连接与旧数据切换；QGIS等可选外部引擎的原生配置和完整论文实验仍按原计划验收。

机器摘要：[g3-desktop-bundled.json](../../evidence/g3-desktop-bundled.json)。当前用法：[本地GIS服务运行与诊断](../platform/本地GIS服务运行与诊断.md)。

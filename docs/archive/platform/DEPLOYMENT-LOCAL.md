# 当前环境部署

部署日期：2026-11-07（Asia/Shanghai）。

- 应用：GeoSpace Web 0.3.1；GIS 服务 0.20.0。
- 环境：Ubuntu 26.04 ARM64，Node.js 24.21.0，独立 Python 3.14.8。
- 地址：http://127.0.0.1:18780/
- 数据：`/home/user/.geospace/standalone/`，与源码和运行包分开保存。
- 当前后台日志：`.state/geospace-web.log`；进程记录：`.state/geospace-web.pid`。
- GIS 日志：`/home/user/.geospace/standalone/gis-data/.service/bundled.log`。

通过已连接的 GitHub 获取私有仓库 `IMosanI/geospace-gis-agent` 的部署所需源码，固定提交 `aa8e20e8b79d7b74e3eaec5f29c3f964be3a54f2`。当前部署目录最初以源码快照获取，不含 `.git` 历史。初次获取的 275 个部署文件均校验了 GitHub blob SHA，后续本地修改见 UI-CHANGES.md，另附仓库原有的两份运行时验证脚本。运行时使用原仓库 Linux ARM64 锁文件构建，Python 发行包及 47 个 wheel 均经过锁定 SHA-256 校验。

## 启动和停止

当前已在后台运行。在浏览器打开上面的本机地址即可。

停止本次后台服务：

```bash
/home/user/Desktop/geospace/stop-geospace.sh
```

再次启动（前台运行，按 Ctrl+C 停止）：

```bash
/home/user/Desktop/geospace/start-geospace.sh
```

## AI 模型和可选服务

当前未配置 AI 主模型，地图、数据导入和内置手动分析可以使用。模型配置示例在 `apps/geospace-web/model.example.json`，按项目说明复制并填写到 `/home/user/.geospace/standalone/model.json`，密钥通过启动进程的 `GEOSPACE_MODEL_API_KEY` 环境变量提供，然后重启。请勿将真实密钥提交到仓库。

QGIS、PostGIS、GeoServer、Earth Engine 和 ArcPy 未在本次部署中配置。ArcGIS Pro/ArcPy 不适用于当前 Linux 环境；QGIS、数据库、地图服务和 GEE 需单独安装、连接或授权。

## 已完成验证

- 共享插件与独立 Web 生产构建成功；应用原有 6 项测试通过。
- Web 主页、JS/CSS 和宿主代理接口正常，GIS 状态为 ready；初次部署包含 38 个工具，本次扩展后为 68 个接口、72 个分类入口。
- 独立运行时真实导入合成 Shapefile 与双波段 GeoTIFF。
- 100 米缓冲、栅格统计、PNG 专题制图，以及 Python 报告/矢量/栅格三类任务全部成功。
- 运行时停止、重启后，验证工程图层保持。
- 验证数据独立保存在 `.state/local-deploy-verification-data`，未写入日常工程目录。
- 验证记录：`.state/local-deploy-evidence/native-runtime.json` 和 `web-http.json`。

后续已通过 ADB 5555 端口连接 Android，并在宿主机 Edge 中完成界面与交互验证。二维回正、浮窗和工具箱分类的本地更新见 [界面变更说明](../workbench/UI-CHANGES.md)。

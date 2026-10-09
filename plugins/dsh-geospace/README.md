# GeoSpace GIS for DeepSeek Harness

一个可安装的组合插件：GIS地图工作台、工程上下文、主Agent工具和受控服务代理。GIS计算、工程与持久任务位于独立FastAPI服务，插件不实现另一套Agent循环。

## 固定验证版本

- DSH：@deepseek-ai/dsh 0.2.0-rc.2（已实际安装和启动）
- Cordis 4.0.4、Schemastery 3.18.4、dsh-tools 0.2.0-rc.2
- Node.js 24；共享宿主React，MapLibre GL 6.11.2内置私有worker
- GIS服务：Python 3.12及仓库backend/requirements-dev.txt

## 构建和本地安装

在插件目录执行npm ci、npm test、npm run build、npm pack。然后通过DSH公开CLI安装生成的tar包：

    DSH_HOME=/path/to/isolated-dsh-home dsh plugin --profile web add /path/to/geospace-dsh-gis-0.1.9.tgz

插件配置模板默认连接http://127.0.0.1:8768；按DSH配置机制修改backendUrl。C1仅接受本机HTTP origin，不接受凭据、任意服务URL或路径。当前GIS服务仅供本机使用，远程部署需在后续接入适配层加入身份与资源权限，不能直接向公网暴露该端口。

在仓库根目录启动独立服务：

    GEOSPACE_STATE_DIR=/path/to/gis-state PYTHONPATH=backend .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8768

DSH Web启动后点击“GIS工作台”，新建工程、导入矢量或栅格文件，打开分析工具，提交任务。完成的空间成果成为图层；关闭工具窗或停止观察不会取消任务。点击“GIS助手”提交至宿主原生会话。主模型在DSH中独立配置；Jev不参与必需主流程。不要把密钥写入本插件、前端或Git。

## 当前接口

主Agent注册gis_projects、gis_context、gis_tools、gis_qgis_tools、gis_run、gis_task、gis_import_geojson、gis_result。工具目录和参数取自GIS服务；gis_run提交持久Task并短时观察，长任务用gis_task继续查看。自然语言内容与工程元数据分别提交；上下文绑定实际Agent实例，不把全工程数据混入提示。

客户端通过DSH认证后的精确路由/api/geospace/request访问允许的GIS操作，不占用宿主通用RPC拦截器。浏览器预览、矢量属性、结果导出与地图状态使用共同Project/Layer/Resource/Task协议。

## 验证状态与限制

已验证插件实际装载、公开defineTool编译、匿名请求401/认证请求200、路径限制及metadata上下文，真实GIS缓冲区由独立任务服务完成。自动测试与打包通过。

应用内浏览器目前阻止本地测试地址，因此GIS工作台视觉和交互验收尚未完成。主模型真实自然语言执行、插件禁用/重装生命周期、桌面及手机实机也未计作通过。工具参数面板正在补全，当前尚未迁移全部CCB GIS功能；QGIS目录和米制缓冲双实现已接入；其余算法、完整制图、数据库等继续逐项接入。

Cartography: map.thematic / map.raster expose classified vector and calibrated raster layouts, four formats, offline Natural Earth context and project-owned overlays. Map previews and downloads stay behind the authenticated gateway. CJK labels require an installed font; no system fonts are redistributed.

QGIS Processing: installed native algorithm help supplies controlled parameter windows. qgis.run binds current project vector/raster resources and returns typed spatial results; scripts/expressions/database/file parameters are not implicitly enabled. Catalog counts remain metadata counts.

When a local port is occupied, launch the dedicated GIS service on a free loopback port and set GEOSPACE_BACKEND_URL for the DSH process. This explicit environment override passes the same loopback-origin validation; it does not grant remote proxy access.

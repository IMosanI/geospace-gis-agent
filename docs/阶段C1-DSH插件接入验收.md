# C1增量：DSH GIS组合插件接入

2026-10-08。C1仍进行中，本记录不把接口可用当作完整界面或自然语言验收。

## 交付

新增plugins/dsh-geospace组合包。Host负责七项主Agent GIS工具、会话工程metadata上下文及受控代理；Client通过DSH公开main/sidebar slot注册GIS主工作台，包含图层、地图、工具浮窗、样式、属性、任务和导出。计算与持久状态继续由独立GIS服务拥有。

固定宿主@deepseek-ai/dsh 0.2.0-rc.2、Cordis 4.0.4、Schemastery 3.18.4；客户端使用宿主共享React，不创建第二个React root。MapLibre与私有Blob worker打包到插件。

GIS工具目录/精确参数来自服务，不依赖Jev；主模型调用使用原生Session Controller。自然语言用户消息保持原文，工程metadata单独绑定实际Agent对象。上下文只含资源描述、字段、波段与地图状态，不把矢量features或栅格pixels传入模型。切换工程时丢弃旧加载与视图保存，慢加载采用single-flight，避免poll饥饿。

## 已验证

- 隔离目录安装并启动真实DSH发布包，成功装载GIS Host插件。
- 精确/api/geospace/request路由：匿名401；正常登录测试宿主后health 200、工程和metadata context 200；未公开/v1/runs操作400。
- 使用已发布defineTool编译七个工具，参数和输出契约通过。
- 服务35项工程/任务测试通过，含矢量和两波段栅格metadata、失效资源404/409；先前真实HTTP1km学校缓冲证据保留。
- 插件8项自动检查和build通过：代理限制、真实tool编译、会话复用/删除后新建、失败echo回收、取消。
- 新增CI插件job，npm ci/test/build。配置编辑前备份.state/config-backups/checks-before-dsh-20261008.yml；.github/workflows/checks.yml新增第43—57行，既有job不变。
- 基础提交938150a远端检查[37650371759](https://github.com/IMosanI/geospace-gis-agent/actions/runs/37650371759) backend/frontend成功。

原始接口证据保存在Git忽略的.state/c1-api-evidence；不提交DSH认证token、运行数据库、依赖或包产物。

## 待验收

应用内浏览器拒绝本地测试地址（ERR_BLOCKED_BY_CLIENT），工作台没有视觉/交互验收，不据此提前标记成功。用户主模型尚未在隔离宿主配置，真实自然语言任务没有计作完成。禁用/卸载/重装的完整生命周期、桌面与手机实机仍待完成。

当前图层导入仅WGS84 GeoJSON；15项已有GIS工具可由服务发现，但复杂参数表单尚未全部完善。CCB的QGIS完整目录、其他文件格式、绘制、完整专题制图、PostGIS/GeoServer等继续按47项基线扩展。

## 下一步

先接入QGIS真实目录、算法描述和第二缓冲执行实现，保留明确CRS/米制距离、资源版本、统一Task/Artifact协议；再逐项补数据格式、遥感/DEM、制图与连接器。主模型、跨端和正式实验按门禁补验证，Jev保持辅助。

# ArcGIS Pro：0.2.0 开发预览验收

**可先试用的是 Python 工具箱；本轮 .NET 侧栏是源码预览。** 文件夹中应同时保留 `GeoSpace.pyt` 与 `geospace_desktop/`。这一版未在持许可的 Windows ArcGIS Pro 中编译或运行，没有可据以验收的新版侧栏二进制。不要用旧版 DLL 配新版清单。服务启动、打包与安装参见[桌面适配器说明](../desktop/README.md)。

## 用 ModelBuilder 接成果

1. 用工具 5 在 Web 中打开同一工程，审查已保存模型的算法、参数、单位、输入和输出。若要用本机编辑后的数据，先明确保存编辑并用工具 2 把当前图层或选择集作为快照发送，再在 Web 中重新绑定。
2. 工具 6 留空模型 ID，仅列出模型 ID、当前版本和输出节点 ID；再指定模型 ID、确切版本、已存在的目录，生成新的核对单 JSON。检查该文件中的输入资源 ID 与版本。生成核对单不会提交作业。
3. 在地理处理或 ModelBuilder 中，按最终节点类型使用工具 7（矢量）或 8（栅格）。提供同一工程 ID、核对单、输出节点 ID，手动勾选确认。矢量目标是已经存在的 FileGDB，栅格目标是普通文件夹。结果为新建、不覆盖的要素类或 GeoTIFF。可把该派生输出接到原生的计数或栅格属性工具。
4. 输入已重绑、版本已改变、节点类型错误或作业失败时，不产生成功输出。超时、网络中断或取消不等于后端已经停止，请按工具消息中的运行 ID 在任务列表核实。再次执行会启动新作业；不要盲目重试。

工具只运行由明确输入节点绑定、在白名单内的本地内置算法；不把 .aprx 或任意原生模型转译为 GeoSpace 模型，不执行模型生成的 ArcPy。空、跨几何族、混合 Point/MultiPoint 要素或会丢失后续字段的 GeoJSON 不直接转成 FileGDB。原源数据保留在 GeoSpace；Pro 仍可能规范字段名或推断字段类型。[Esri 说明](https://pro.arcgis.com/en/pro-app/3.5/tool-reference/conversion/json-to-features.htm)

## Windows 原生验收清单（待执行，不是已通过）

- 使用与 `net6.0-windows` / Pro 3.0 匹配的 SDK、Visual Studio 与 Pro 安装路径编译本目录下的 add-in，再用相同提交的 Python 工具箱及共享客户端打包；确认侧栏能加载。
- 在全新 .aprx 打开两张地图，并创建两个 GeoSpace 工程。两项联动默认关闭。只勾上下文时，应看到当前单选内容图层的名称、类型、CRS、选择数和允许的字段，以及地图范围。多选或空选时无活动图层。Pro 不报告全层要素数，不推测快照绑定，也不读取属性值或选中 OID 列表。
- 只启用新成果回载时，旧结果不应进入地图。执行新的空间分析，正常只出现一个下载副本；再次轮询不得复制或移动视图。切换工程/地图、隐藏面板、断开或在下载中切换地图，不得把旧请求的结果加入别处。旧预览使用不同缓存命名，不自动迁移；历史图层可由用户手动判断、移除。
- 在实际 ModelBuilder 中依次测试工具 7 → Get Count、工具 8 → Get Raster Properties；比较要素数、CRS、栅格尺寸、NoData 等。核对 FileGDB 字段名/类型、取消、输入改版及重绑拒绝，以及 `.aprx` 未被自动保存。若 Pro SDK 与 ArcPy 返回的地图指纹不一致，应拒绝自动回载，改用手动回载。

SDK 源码对照（Pro 3.0）：[工程 URI](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9223.html)、[地图范围](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic12033.html)、[选中图层](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11957.html)、[图层 CRS](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11767.html)、[选择集](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11389.html)、[GP 执行重载](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9383.html)、[取消状态](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9368.html)。文档签名检查不能代替在目标 Windows 版本的实际编译、加载和运行。

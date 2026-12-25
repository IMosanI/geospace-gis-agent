# ArcGIS Pro：0.2.1 开发预览验收

**可先试用的是 Python 工具箱；本轮 .NET 侧栏是源码预览。** 文件夹中应同时保留 `GeoSpace.pyt` 与 `geospace_desktop/`。这一版未在持许可的 Windows ArcGIS Pro 中编译或运行，没有可据以验收的新版侧栏二进制。不要用旧版 DLL 配新版清单。服务启动、打包与安装参见[桌面适配器说明](../desktop/README.md)。

## 地图范围联动：先在一端发布，再在另一端选择

打开同一个 **GeoSpace 工程**。联动不等于发送图层或同步要素：另一端只定位到外接矩形；不会得到要素 ID、属性、几何、图层路径，也不会更改选择集、保存 .aprx 或覆盖任何数据。

| 可以做什么 | 入口 | 何时停止 |
| --- | --- | --- |
| 从 Pro 单次发出当前视图或选区 | **无须编译 DLL**：打开工具箱的 **9. 单次发布当前视图 / 选区范围**，选 `viewport` 或 `selection`，手动确认。选区模式填本地图内唯一的图层长名称（含分组），须已选中 1–4096 个要素。接收端查找工具消息中对应的发布端。 | 没有心跳、没有后台任务；单次范围最多可见 90 秒。 |
| 连续发布 Pro 的视图或发一次选区 | **.NET 侧栏源码**：打开普通二维地图，连接工程，展开“地图范围联动”→“发布当前视图”。如需定位选区，在内容窗格单选有选区的要素图层，再点“发送所选图层的选区范围”。 | 移动本地视图后恢复发布视图；不移动时心跳保留刚发出的选区范围。点“关闭”停止。 |
| 跟随 Web、QGIS 或另一 Pro 窗口的发布端 | **.NET 侧栏源码**：先关闭发布，点“查找发布端”，按宿主名称和会话短号选定一个，再点“跟随选定发布端”。列表不自动选首项。后台只读取这一工程内选中会话的新范围；接收心跳不会重复缩放。 | 切换工程或活动地图窗口（包括同地图的不同视图）、切 3D、隐藏侧栏、服务失败或发布端消失都会停止。不改跟其他来源、不自动重连。 |

**坐标和范围。** 仅接普通二维地图，不接场景或布局。预览支持 WGS84 经纬度（4326）、Web Mercator（3857）、CGCS2000 经纬度（4490）、WGS84 UTM 南/北分区。工具 9 把明确识别的原生 EPSG 坐标发给服务归一化；侧栏在 ArcGIS 地图线程对矩形四边采样后投影，以 `OGC:CRS84` 经、纬顺序发布。跟随时先将服务的 WGS84 框投影到捕获的活动视图，再移动相机。未知坐标系、反转范围、不可安全投影的范围，以及越出目标坐标系适用域的导航均不猜测。单点选区的**显示框**由服务扩至最小 0.0002°；不是测量精度。网络中断时已发布范围可能保留至最近一次心跳后 90 秒。发布与跟随互斥，绝不双向回发。

**选择集不是全层。** 点击时侧栏锁定图层和本次选区；排队期间图层或选择已变便停止，不会误发送下一份选区。侧栏仅通过 SDK 的选择集游标取几何字段、合并包络；不调用整层 `QueryExtent`。工具 9 对本机已选 OID 做分批精确查询，只在本机读取选区几何。不能使用“空选择时返回全层”的便利方法；空选、重复图层名、缺失要素、超出上限都不发送。以上两条路径传出的信息只有宿主、临时会话、序号、类型、范围和可选计数。

**现有证据。** Linux 上用模拟 ArcPy 调用真实工具 9、通过本机 Web 代理访问真实 GIS：单点 EPSG:32650 (500000, 3150000) 归一化为约 `[116.9999, 28.47650332, 117.0001, 28.47670332]`，选区计数为 1；另一工程看不到，关闭后不再列出。该测试并未运行持许可的 ArcGIS Pro，也不验证 WPF 界面或 .NET 构建。可在隔离的 Web/GIS 服务上设置 `GEOSPACE_PRO_TEST_DISPOSABLE_URL`，执行 `python -m unittest discover -s integrations/desktop/tests -p 'test_pro*.py'` 复查。

原生实现依据 Esri 的 [MapView.Extent](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic12033.html)、[二维与场景模式](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic192.html)、[活动视图变化事件](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic12616.html)、[选择集和计数](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic7637.html)、[选择集 Search（标明适用于 3.0+）](https://pro.arcgis.com/en/pro-app/3.1/sdk/api-reference/topic7640.html)、[投影](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic15580.html)、[MCT 上的 ZoomTo](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic12011.html)；ArcPy 的 [MapView](https://pro.arcgis.com/en/pro-app/3.0/arcpy/mapping/mapview-class.htm) 文档说明空选择时取整层的边界情况。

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
- 地图联动需额外实测：两张窗口使用同一地图，先 Pro 发布、另一端显示，再关闭，反向选中特定来源跟随。主动发送单点/线/面选区，收到范围但不改变对端选择集；断开、隐藏面板、选错源、源过期、网络延迟时换图/换工程应立即停止，不应跳至其他来源。再测 UTM 与 Web Mercator 互投、越界拒绝、无有效选择时不发布整层；检查 .aprx 不被自动保存。
- 在实际 ModelBuilder 中依次测试工具 7 → Get Count、工具 8 → Get Raster Properties；比较要素数、CRS、栅格尺寸、NoData 等。核对 FileGDB 字段名/类型、取消、输入改版及重绑拒绝，以及 `.aprx` 未被自动保存。若 Pro SDK 与 ArcPy 返回的地图指纹不一致，应拒绝自动回载，改用手动回载。

SDK 源码对照（Pro 3.0）：[工程 URI](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9223.html)、[地图范围](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic12033.html)、[选中图层](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11957.html)、[图层 CRS](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11767.html)、[选择集](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11389.html)、[GP 执行重载](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9383.html)、[取消状态](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9368.html)。文档签名检查不能代替在目标 Windows 版本的实际编译、加载和运行。

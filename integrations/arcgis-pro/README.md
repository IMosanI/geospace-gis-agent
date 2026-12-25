# ArcGIS Pro：工程助手与成果工作台（开发预览）

**可先试用的是 Python 工具箱；本轮 .NET 侧栏是源码预览。** 文件夹中应同时保留 `GeoSpace.pyt` 与 `geospace_desktop/`。这一版未在持许可的 Windows ArcGIS Pro 中编译或运行，没有可据以验收的新版侧栏二进制。不要用旧版 DLL 配新版清单。服务启动、打包与安装参见[桌面适配器说明](../desktop/README.md)。

## 在 Pro 里怎么看成果？

**只有 Python 工具箱也能用。** 解压当前预览包，打开 `GeoSpace.pyt`；从工具 1 的消息中复制工程 ID。下面两项在工具箱的 **任务与成果** 分组，不需要 DLL，也不需要配置 AI 模型。

| 现在需要什么 | 入口与操作 | 实际得到什么 |
| --- | --- | --- |
| 知道分析是否结束、产出了什么 | **10. 查看工程任务与成果（只读）**：填本机服务与工程 ID，按“已有成果”“执行中”或“未成功”筛选。指定任务 ID 可单独查询历史记录。 | 消息窗口显示任务状态、输出类型、更新时间、任务/成果 ID、服务实际登记的指标与本工程任务详情链接。失败/取消/执行中不冒充成果；不运行分析、不读取要素属性。 |
| 看版式或留存答辩原图 | **11. 保存所选专题图**：从工具 10 复制同一次运行的**任务 ID 和成果 ID**，指定已有文件夹，选 PNG 预览或版式原件。 | 返回新建文件的派生输出；预览只保存真实 PNG，原件保持服务生成的 PNG/JPG/PDF/SVG。文件名唯一，不覆盖旧文件、不自动打开、不加到地图。 |
| 把已有空间成果接回原生地图 | 工具 10 若明确给出图层 ID 和版本，可将其填入**工具 4**回载真实矢量或栅格；ModelBuilder 使用工具 6–8。 | 下载副本，不写原数据；报告、版式的 PNG 预览不是空间图层。 |

**可选 .NET 侧栏提供相同成果的图形化入口，当前交付的是源码。** 启动本机 Web 服务，打开 Pro 外接程序中的“GIS 助手”：
1. **联动** → 连接本机服务，**主动选工程**；列出工程不等于授权发送桌面数据。
2. **助手** → 进入该工程的真实对话。可“发送选区”、确认后发送“整层快照”，或去 Web 审查模型。对话与成果目录分开；目录使用现有工程记录，不再调用模型。
3. **成果** → 刷新最近 40 条**独立分析任务**，选择卡片查看状态、工具、时间和指标。空间成果仅在原发布图层仍匹配成果版本时显示“加入 Pro 地图”，加入副本但不缩放。专题图可原位查看 PNG 或“另存”原件；报告打开准确的 Web 任务详情。没有登记的数据不补造。
4. 需要**模型最终输出或既有输入快照**，展开“其他工程图层与模型输出”，手动读取、选择和定位，不把输入当分析成果。新成果的自动回载仍为独立开关，只跟随建立基线后的成功空间输出。
5. **联动**集中管理元数据、自动回载和地图范围三个独立选项；默认全关。切换工程、断开、隐藏侧栏会取消相关请求、清空卡片和预览并关闭持续联动。目录读错、工程不符时不显示旧结果；旧服务须升级，不会偷偷改取全库数据。

### 此轮可以复查的证据

- 在 Linux 的独立 Web/GIS 工程上，以真实 `.pyt` 入口读取了缓冲矢量、统计报告、栅格、版式任务。工具 11 另存的真实 PNG **960×720，30,251 字节**，读取得到的版式 PDF **21,385 字节**。另一工程看不到原任务、不能下载原件。这里模拟了 ArcPy 参数和地图对象，未模拟 GIS 计算或网络响应；字节数属于此测试样本。另从真实打包的 ZIP 解压并在隔离 Python 中使用随包客户端，得到同样大小的可读 PNG。按任务固定版本回载的样本为 EPSG:32650、32×32 的真实 GeoTIFF。
- 纯 .NET 6 展示模型可跨平台运行：`dotnet run --project integrations/arcgis-pro/tests/catalog-contract/CatalogContract.csproj`。36 个纯逻辑断言覆盖状态、指标（含数值零）、空间图层回载条件、错工程、错版本、图片尺寸与固定文件路径；同一生产代码另读入了实际服务的上述四类成果。XAML 结构及按钮处理函数另有源码检查。**这不证明新版 WPF 面板已经在 Windows Pro 编译、加载或显示。**
- 本轮 34 项 Pro 专项用例在独立服务上全部通过（含包入口与现有模型/地图联动回归）；不是 34 项原生 GUI 测试。回归命令：`python -m unittest discover -s integrations/desktop/tests -p 'test_pro*.py'`。运行集成用例需设置隔离服务 `GEOSPACE_PRO_TEST_DISPOSABLE_URL` 与合成测试工程清单 `GEOSPACE_PRO_UI_FIXTURE`（`project_id`、`foreign_project_id`，以及 `tasks`、`resources` 中的 vector/report/raster/map ID）；**不要指向工作工程**。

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

- 以窄侧栏/浮动宽窗、100%/150% 缩放、Pro 浅色/深色主题和键盘分别操作“助手 / 成果 / 联动”。核对按钮未被挤出、长卡片可换行、选中项可见；离线、0 条记录、空筛选、失败、加载中应有清楚提示。界面使用 [Esri 原生动态按钮样式](https://github.com/Esri/arcgis-pro-sdk-community-samples/tree/master/MVVM-XAML/DockpaneWithProButtons)，不复制网页皮肤。
- 在同一实际工程生成地图版式和空间成果，分别预览 PNG、另存 PDF、加入地图。预览不是图层；卡片回载不移动地图。缓慢下载时换工程或关闭侧栏，应不展示/写出旧文件；成果图层重绑或编辑后拒绝加入。切换工程会清空旧对话视图，[WebView2 的 Source 不能在初始化后置回 null](https://learn.microsoft.com/en-us/dotnet/api/microsoft.web.webview2.wpf.webview2.source)，这里改用内置空白页。

- 使用与 `net6.0-windows` / Pro 3.0 匹配的 SDK、Visual Studio 与 Pro 安装路径编译本目录下的 add-in，再用相同提交的 Python 工具箱及共享客户端打包；确认侧栏能加载。
- 在全新 .aprx 打开两张地图，并创建两个 GeoSpace 工程。两项联动默认关闭。只勾上下文时，应看到当前单选内容图层的名称、类型、CRS、选择数和允许的字段，以及地图范围。多选或空选时无活动图层。Pro 不报告全层要素数，不推测快照绑定，也不读取属性值或选中 OID 列表。
- 只启用新成果回载时，旧结果不应进入地图。执行新的空间分析，正常只出现一个下载副本；再次轮询不得复制或移动视图。切换工程/地图、隐藏面板、断开或在下载中切换地图，不得把旧请求的结果加入别处。旧预览使用不同缓存命名，不自动迁移；历史图层可由用户手动判断、移除。
- 地图联动需额外实测：两张窗口使用同一地图，先 Pro 发布、另一端显示，再关闭，反向选中特定来源跟随。主动发送单点/线/面选区，收到范围但不改变对端选择集；断开、隐藏面板、选错源、源过期、网络延迟时换图/换工程应立即停止，不应跳至其他来源。再测 UTM 与 Web Mercator 互投、越界拒绝、无有效选择时不发布整层；检查 .aprx 不被自动保存。
- 在实际 ModelBuilder 中依次测试工具 7 → Get Count、工具 8 → Get Raster Properties；比较要素数、CRS、栅格尺寸、NoData 等。核对 FileGDB 字段名/类型、取消、输入改版及重绑拒绝，以及 `.aprx` 未被自动保存。若 Pro SDK 与 ArcPy 返回的地图指纹不一致，应拒绝自动回载，改用手动回载。

SDK 源码对照（Pro 3.0）：[工程 URI](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9223.html)、[地图范围](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic12033.html)、[选中图层](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11957.html)、[图层 CRS](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11767.html)、[选择集](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic11389.html)、[GP 执行重载](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9383.html)、[取消状态](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9368.html)。文档签名检查不能代替在目标 Windows 版本的实际编译、加载和运行。

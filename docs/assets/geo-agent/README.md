# GeoSpace Agent 实机演示

以下截图取自本机独立 Web 构建，在 Edge 和隔离测试工程中采集。地形示例使用模拟山地 DEM，模型名 echo 指本地测试适配器。使用 echo 的工具请求由测试适配器发出，数据计算由真实 GIS 服务执行。可用于说明软件交互和分析流程，不能据此评价语言模型能力或实际洪水风险。

| 图 | 中文图注 | English caption |
| --- | --- | --- |
| [01](start.png) | 对话工作区与工程导航 | Project navigation in the conversational workspace. |
| [02](split.png) | 三维地形与工程对话并排展示 | A 3D terrain view alongside the project conversation. |
| [03](response.png) | 对话中的淹没差异图与工具回执 | Inundation differences and verified tool output in the conversation. |
| [04](water.png) | 两种水位条件下的静态淹没面积比较 | Static inundation areas for two water levels. |
| [05](dark.png) | 深色外观 | Dark appearance. |
| [06](small.png) | 窄屏下的折叠导航 | Collapsed navigation in a compact window. |

![三维地形与工程对话](split.png)

![空间分析回执](response.png)

## Magpie V4.1 与 QGIS 桌面实测

07–10 使用合成的两期土地覆盖影像。对话使用 Magpie 网关的 DeepSeek V4.1 Flash。11 使用独立 QGIS 测试工程。所有示例仅供软件演示。

| 图 | 中文图注 | English caption |
| --- | --- | --- |
| [07](swipe.png) | 影像卷帘与手绘研究区 | Swipe comparison and polygon selection. |
| [08](study.png) | 选区重算后的类别变化 | Class changes within the selected polygon. |
| [09](canvas.png) | 工具回执与对话内差异图 | Verified tool results and inline change map. |
| [10](chat.png) | Magpie 解读分类转移 | Magpie interpretation of the transition matrix. |
| [11](desktop.png) | QGIS 原生版式预览 | Preview of a native QGIS layout. |

## 公开矢量数据

在对话框输入 `/vector` 打开获取面板。下图使用 WGS84 范围 114.92°E 至 114.95°E、25.818°N 至 25.84°N，实测导入 907 条道路分段。缩略图已抽样，实际图层保留全部通过校验的分段。数据来自 [© OpenStreetMap contributors · ODbL](https://www.openstreetmap.org/copyright)。数据随社区维护动态变化。

![获取赣州城区道路数据](vector-roads.png)

## 选区复算

[示例科研成果包](study.zip) 包含合成工程和选区复算参数。导入工程后加载 study.json，可验证 92,860 个有效网格中有 19,158 个发生变化。

![对话内空间画布](canvas.png)

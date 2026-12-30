# 可复现论文专题图（Publication Cartography）

## 学术制图工作室

新建专题图默认使用双栏 180 × 130 mm 论文版式、300 DPI 与 PDF。论文模式把比例尺和局部真北指针放在图框上方，将图例排在图外。普通模式仍可选图内装饰。

制作六幅对照图时，先用「组合子图」预设生成 85 × 80 mm 的地图。此预设清空标题、副标题与来源，请在子图标题和论文图注中补充说明。旧图的装饰已嵌入图片，需复制历史参数、应用新预设并重新生成。

进入「统计图与组合排版」，将第一幅的图形类型改为「工程成图」，再用「＋ 地图」添加各图，逐一选择成果。两列三行可用 180 × 235 mm。分类图的图例标题、条目和颜色一致时，可勾选「相同分类地图共用页底图例」。该功能需要新版论文布局生成的图外下方分类图例。跨期比较仍需人工确认指标、单位、投影、范围和分级一致。

统计图支持读取报告或粘贴数值表。检查模拟数据标记、缺失值和单位，再导出 PDF、SVG、PNG 或 TIFF。组合图经 `POST /v1/figures` 临时生成，可另存参数和数据。地图使用原成图的 PNG，放大或提高整页 DPI 不能恢复原图细节。单张矢量专题图请直接下载原始 PDF 或 SVG。

## 使用方法

工作台 → **专题图制作** → 矢量专题图 / 栅格专题图，先选择工程内的版本化图层。点击「应用论文制图预设」，获得 A4 横向、300 DPI、白底黑框的配置；可改成 A4 纵向或自定义图幅，也可改投影与输出格式。投影应按研究区和地图用途选择，不要为了显示方便把所有论文图都改成 Web Mercator。

1. 输入有意义的图名、副标题、数据出处和日期，选择合适图例标题、范围和投影。
2. 连续色标的跨期比较应固定 `vmin/vmax`、色带和 gamma；分类栅格固定类别编码与颜色；分级设色矢量图固定手动分级上下界与色带。
3. 生成后查看 PNG 预览和「制图预检」。修改时选择历史成图，再点「复制历史参数并修订」，产生新任务、新产物，不覆盖原图。失效图层必须显式重新选择；不会静默替换。
4. 下载 PNG、SVG、PDF、TIFF 或 JPG 中实际生成的格式，并下载制图记录 `recipe.json`。记录包括实际参数、输入资源 ID/版本、目标投影 WKT、渲染器版本和版面检查信息。JSON 是记录而非任意脚本，不会自动执行；其他工程需要重新绑定数据。

## 跨期地图的一致表现

矢量固定分级（同一指标、同单位与归一化口径）：

```json
{"tool_id":"map.thematic","input":{"source":{"kind":"dataset","id":"<dataset-id>"},"field":"density","scheme":"manual","class_min":0,"breaks":[10,30,50,100],"cmap":"Blues","layout_style":"publication","preset":"print","fmt":"pdf"}}
```

下界只在第一类闭合，其他类左开右闭；范围不覆盖实际数据时拒绝渲染。显式 `class_min` 后空类别保留，不会因为不同年份缺少低值类别而改色。数值分级仍基于输入资源（不是视窗内的临时子集）。

栅格固定配色：

```json
{"tool_id":"map.raster","input":{"source":{"kind":"raster","id":"<raster-id>"},"categorical":true,"category_labels":{"0":"非候选水体","1":"候选水体"},"category_colors":{"0":"#dce5dc","1":"#226d9b"},"layout_style":"publication","preset":"a4_portrait","projection":"epsg:32650","fmt":"pdf"}}
```

类别域来自颜色字典，未出现的类别仍具有固定颜色和图例。任何实际渲染到的未声明类别导致明确的 422。分类渲染保持最近邻，数值不被插值为新类别。图件中的有效像元计数是**重投影后用于显示的像元数**，不等于原始栅格统计或面积。PDF/SVG 中的栅格内容仍是嵌入的位图，不是矢量化水体。

## 制图预检的边界

- 白底黑框；区域投影在图框真实经纬线交点标注经纬度。如果区域或投影不适用则保留投影坐标刻度，记录降级。
- 比例尺通过逆投影计算水平线段端点间的 WGS84 椭球距离，指北针取局部真北。普通模式的自动位置评分考虑矢量、遮罩、稀少栅格类别、现有图例和标注。图层充满画框时仍可能覆盖少量信息，应人工检查，可选位置或关闭装饰。
- 论文模式下，标注重叠/越界就省略并记录数量；标题、题注、页脚与图框、图例及装饰发生严重越界/重叠则拒绝输出。普通模式保留既有兼容性但报告风险。缺少人可读来源、印刷分辨率不足、类别图例隐藏、未归一化矢量分级设色等为提示，不代表结论错误。
- 预检是几何、排版、数据语义的**有限程序校验**，不等于完整视觉审查、期刊格式认可、数据/分类精度证明、地图审核批准或中国标准地图使用证明。
- QGIS Print Layout / ArcGIS Pro Layout 的编辑对象互转、复杂区位插图、可拖拽编辑器和颜色视觉模拟属于下一阶段，并未在本次实现。当前 PDF/SVG/PNG/JPG/TIFF 与 JSON 可在桌面软件继续使用，但不是 .qgz/.pagx 原生布局。

## 参考项目（阅读，不安装或复制代码）

| 项目 | 阅读版本 | 本次吸收或后续方向 |
|---|---|---|
| [gis-cartography](https://github.com/fyichen2023/gis-cartography/tree/fc26a40c47c71f912af8fbb4b62ec405634c7459) | MIT | 输入检查→预览→检查→出口；实际图框文字碰撞与来源说明 |
| [gis-figure-craft](https://github.com/Bo55LIKE69/gis-figure-craft/tree/7d6a9e5f2a56d47d1ad7fcf52ace37e35adb3b95) | MIT | 白底黑框、比例尺向内延伸、有效区域评分和经纬网 |
| [qgis-cartography-skill](https://github.com/bincarto/qgis-cartography-skill/tree/0c7707bb299e95fe8d5edcc34a9f1e06b59d9422) | MIT | 原生 Print Layout、PDF/PNG/QGZ 与视觉复核；原生布局列为后续 |
| [arcgispro-zhitu](https://github.com/chenyyyy005/arcgispro-zhitu/tree/80cac758257e832cd4a829fa9465d70d23454cf0) | GPL-3.0 | 借鉴先草图再终稿的独立检查思想，不复制 GPL 实现 |
| [gis-plot-editor](https://github.com/liujiayuGIS/gis-plot-editor/tree/8637c3de132e33e92a36acb58650a9f173565b05) | MIT | 结果与表现分离、历史参数复制和可审计导出；自由拖拽后续 |
| [pygmt-plotting-skill](https://github.com/rookieplayerjr/pygmt-plotting-skill/tree/12b19f934f78f92c976f44fc1fc94ed402e9599c) | MIT（部分材料另有来源许可） | 统一样式与真实图像复核；没有引入 PyGMT 或第三方示例 |
| [GeoCode-Release](https://github.com/zzhonglei/GeoCode-Release/tree/6ba07fb5c13dafe815496e38c27b797baf486543/contributions/thematic-map/skill) | 仓库 MIT | 主题层、背景、经纬网、图例与装饰角色；不引入外部底图或安装脚本 |
| [openmapstack-skills](https://github.com/jaakla/openmapstack-skills/tree/c76708d0b829207f0123de1db0b9d8a5af098b70) | MIT | 固定分级、来源固定、方法可复现 |
| [geoai-skills](https://github.com/TerraLabAI/geoai-skills/tree/fa3d4f7a7dfd02f7b0324ddd6098811ccafff408/skills/cartography) | MIT | 严格区分统计与呈现、归一化提示、出版图例与来源 |

以上为参考设计思路，GeoSpace 继续使用已有共享 Python GIS、Matplotlib、pyproj、Rasterio 与 Web/CLI/MCP 工具契约。未运行第三方代码或导入第三方 Skill。

## 多期连续色带与增减比较

栅格专题图提供 RSEI 多期和零中心差值预设。默认分别为 0–1 和 ±1。请按数据检查色限。组合排版可以共用连续色带，需重新生成论文模式、图外下方、不透明且无晕渲的地图。标题、单位、色域、色带、伽马、投影或地理范围不一致时拒绝共用。统计图中选择条形图可启用全页正负分色及行政区增减排序，应用预设后检查显示数量和版面。

[论文图件分类及赣州实测](evidence/ganzhou-rsei/README.md)

## 论文图版

[赣州 RSEI 图版、核验与复现说明](evidence/ganzhou-rsei/plates/README.md) 提供新版共享色标、多时相矩阵、定位图、转移图、混排及可编辑工程参数的用法。

# GeoSpace 三维场景与地形分析截图

本组图像取自 GeoSpace 0.4.0 的 Edge 浏览器实测，使用模拟街区、合成高程数据和本地示例模型。截图展示软件功能，图中的面积、体积和阴影不能作为真实研究区的实测结果。图号仅用于本图集。

## 选图建议

- 论文可将 01 与 02 并排，比较年积日第 90 天两个太阳时的建筑投影。03–06 可组成地形分析流程的四幅子图。排版时建议将图注放在图外。
- GitHub 首页可优先选 01、03、07，分别展示街区、地形分析和点云。下方提供仓库根目录 README 可用的相对路径。
- 原图均为 1440 × 900 像素 RGB PNG，未裁剪、重采样或添加水印。以 300 ppi 排版时，最大宽度约 122 mm。若需 180 mm 通栏且要求 300 ppi，建议重新截取至少 2126 像素宽的画面。投稿前请检查印刷尺寸下的文字可读性及底图署名要求。

## 图集与中英文图注

| 原图预览 | 可选图注 |
| --- | --- |
| [<img src="lab.png" width="360" alt="模拟街区中 99 栋建筑的上午投影（太阳时 09:00）">](lab.png) | **01**　模拟街区中 99 栋建筑的上午投影（太阳时 09:00）。<br>Morning shadows in a synthetic district of 99 buildings at 09:00 solar time.<br>[`lab.png`](lab.png) |
| [<img src="afternoon.png" width="360" alt="同一街区的下午投影（太阳时 16:00）">](afternoon.png) | **02**　同一街区的下午投影（太阳时 16:00）。<br>Afternoon shadows in the same district at 16:00 solar time.<br>[`afternoon.png`](afternoon.png) |
| [<img src="viewshed.png" width="360" alt="模拟山地的可视域与地形遮挡分布">](viewshed.png) | **03**　模拟山地的可视域与地形遮挡分布。<br>Visible and terrain-obstructed areas on a synthetic elevation model.<br>[`viewshed.png`](viewshed.png) |
| [<img src="sight.png" width="360" alt="沿两点间地形剖面的通视判定">](sight.png) | **04**　沿两点间地形剖面的通视判定。<br>Line-of-sight assessment along a terrain profile between two points.<br>[`sight.png`](sight.png) |
| [<img src="flood.png" width="360" alt="水位为 1300 m 时与种子点连通的静态淹没范围">](flood.png) | **05**　水位为 1300 m 时与种子点连通的静态淹没范围。<br>Static inundation connected to a seed point at a water level of 1,300 m.<br>[`flood.png`](flood.png) |
| [<img src="cut_fill.png" width="360" alt="以 800 m 为设计高程的挖填方分布">](cut_fill.png) | **06**　以 800 m 为设计高程的挖填方分布。<br>Cut and fill relative to a horizontal design elevation of 800 m.<br>[`cut_fill.png`](cut_fill.png) |
| [<img src="cloud.png" width="360" alt="包含 25,921 个点的 XYZ 点云预览">](cloud.png) | **07**　包含 25,921 个点的 XYZ 点云预览。<br>Preview of an XYZ point cloud containing 25,921 points.<br>[`cloud.png`](cloud.png) |
| [<img src="sample.png" width="360" alt="本地 GLB 模型的三维预览">](sample.png) | **08**　本地 GLB 模型的三维预览。<br>Three-dimensional preview of a local GLB model.<br>[`sample.png`](sample.png) |
| [<img src="tiles.png" width="360" alt="本地 3D Tiles 数据集的三个瓦片">](tiles.png) | **09**　本地 3D Tiles 数据集的三个瓦片。<br>Three tiles rendered from a local 3D Tiles dataset.<br>[`tiles.png`](tiles.png) |
| [<img src="texture.png" width="360" alt="在瓦片模型上应用自定义测试纹理">](texture.png) | **10**　在瓦片模型上应用自定义测试纹理。<br>Custom test texture applied to the tiled model.<br>[`texture.png`](texture.png) |

## GitHub 首页示例

```markdown
![GeoSpace 模拟街区建筑投影](docs/assets/scene-3d/lab.png)
![GeoSpace 山地可视域与遮挡](docs/assets/scene-3d/viewshed.png)
![GeoSpace XYZ 点云预览](docs/assets/scene-3d/cloud.png)
```

## 文件校验

在本目录运行 `shasum -a 256 -c SHA256SUMS` 可核对 10 张 PNG 是否与归档时一致。

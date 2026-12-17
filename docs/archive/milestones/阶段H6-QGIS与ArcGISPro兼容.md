# H6 QGIS与ArcGIS Pro兼容

2026-11-01—02，首批数据/Agent/模型兼容实现已验证，Pro侧栏GUI继续待安装验收。目标：独立GeoSpace作为统一Agent/GIS核心，QGIS与ArcGIS Pro作为薄客户端和可选引擎，完成活动图层/选择集快照、对话分析、模型入口与成果回载。分步验证、文档和提交。

本机实测：QGIS4.0.3，Qt6.11，未提供QtWebEngine；ArcGIS Pro3.0.1 Advanced，ArcPy及Spatial/3D许可检查可用。不能用最新SDK文档直接冒称当前宿主版本兼容。

## 实施边界与验收

1. ArcPy作为可选实现接入统一任务与成果协议，先做缓冲、裁剪、栅格统计/重投影，明确CRS、米制、采样与NoData；不分发ArcPy，不绕过许可。
2. 公共桌面客户端通过本机Web网关传真实GeoPackage/GeoTIFF快照、选择集及视图AOI，不将桌面路径直接交给远程服务。只读取用户数据，成果下载到独立目录。
3. QGIS原生Qt侧栏使用现有工程、Agent对话/停止、模型生成与Web模型审查入口；编辑中的矢量按当前快照导出，不替用户保存或丢弃编辑。
4. Pro先提供Python工具箱，再实现与本机3.0宿主匹配的.NET侧栏。Pro未保存编辑要求明确保存后再传，不默默发送旧版本。
5. 真实主模型、两宿主数据往返与算法参考对照；工程交换先保证标准空间数据和基础视图，不承诺qgz/aprx或原生模型无损互转。按实际版本记录验证矩阵。

证据见 evidence/h6-desktop-acceptance.json 与 h6-release.json；安装步骤见 ../integrations/desktop/README.md。

## 2026-11-02 第一阶段实测

本机许可ArcPy四项固定操作已通过：100m区域UTM缓冲保留2要素身份，独立Shapely边界Hausdorff最大差0.00010473m；Clip返回1要素。栅格统计8有效/1 NoData、均值5.5；最近邻重投影3×3明确网格与Rasterio逐像元及掩膜对照一致。Pro3.0的ProjectRaster会增加1像元外框，现检查原点对齐后按目标格网裁去，不二次重采样；不对齐则拒绝。

71项后端定向检查通过。QGIS4.0.3与Pro3.0.1原生Python已分别将真实states.shp（51要素、EPSG4269）中1个选中要素快照发送到同一隔离Web工程；空选择集拒绝。Pro工具箱参数和GeoPackage读写通过，.NET6/Pro3.0侧栏0警告编译通过；此处不等于侧栏已在Pro界面载入。对话、模型、成果回载与发行仍在继续验收。

## 第二阶段：薄客户端与真实Agent闭环

已实现QGIS原生Qt侧栏、Pro Python工具箱、Pro3.0/.NET6侧栏源码与编译包。公共标准库客户端负责真实快照、TIFF分片传输、工程/对话/停止、按资源版本隔离的成果下载；客户端不复制Agent循环。独立Web增加指定工程/模型画板深链接和适合桌面侧栏宽度的紧凑助手。

真实默认主模型已在同一工程中查询QGIS传入的Washington选择集，任务7f952d87-3197-4ebe-933b-dec4043c59bd成功，返回1要素并登记图层；后生成3节点ArcPy100米缓冲模型78a3d532-29ea-4271-95ab-873def23696c，校验保存，未自动运行。人工在Web画板审查引擎、100m和米制选项后运行，3节点完成、只发布1最终图层。QGIS4.0.3实际界面已回载并显示查询成果，又从原生侧栏发送请求并收到同会话答复。

Pro3.0.1原生arcpy.ImportToolbox和工具执行通过；查询/缓冲成果分别1要素、EPSG4326，下载RGB原图SHA等同、3波段EPSG32618。Pro本机提示安装中的936码页表缺失；本次原生GP读写成功，但仍需用户安装环境补齐后再验中文字段/文本往返，不把ASCII字段测试当完整中文兼容。

Pro.NET侧栏已对安装的3.0程序集编译（0警告0错误），尚未在Pro GUI中载入；交付为预览包，不能把工具箱与ArcPy实测外推为侧栏GUI已验收。QGIS3.x、Pro3.3+需对应宿主回归/重新编译，不承诺跨大版本二进制兼容。

回载定位补充：QGIS侧栏将成果范围从成果CRS转换到地图显示CRS后再定位，避免UTM影像直接以米坐标定位地理坐标地图。Pro侧栏DAML另通过本机3.0 XSD校验，补齐必填键盘导航属性；仍保留GUI未验收边界。

## 最终验证与交付

本机完整后端1484通过/18跳过；随后新增空掩膜回归，ArcPy7项定向全通过。共享插件385、独立宿主6、公共客户端4检查与Web构建通过。c202385的项目检查10作业及独立Web1作业全部成功；之后bca17f0仅修复QGIS回载定位、DAML键盘导航属性与生成文件清理，不改变已验证后端。最新CI结果在交付证据中注明确切提交。

实际QGIS原生回调验证RGB EPSG32618入EPSG4269地图，下载文件有效且显示范围转成经纬度；此前仅使用源范围的定位错误已修复。隔离WSL实例停止后重启，6图层、已完成任务/模型及对话恢复；未确定实例停止原因，不归因于GIS算法。用户原Desktop配置、GIS数据与宿主默认配置未改；GUI测试使用独立QGIS profile。

发行到C:/path/to/geospace/releases：

- geospace-web-0.3.0.zip + geospace-gis-0.20.0-win32-x64.zip（应用与运行包合并解压；Linux x64另包）。
- geospace-qgis-0.1.0.zip：QGIS插件ZIP。
- geospace-arcgis-pro-0.1.0.zip：Pro Python工具箱及公共客户端。
- geospace-pro-3.0-0.1.0.esriAddinX：仅Pro3.0/.NET6编译预览，GUI尚未验证。

六包CRC、源成员逐字节和镜像SHA256核对通过，摘要见evidence/h6-release.json。各适配器为薄客户端（约9KB/8KB/19KB），仍依赖独立应用与GIS服务；ArcPy与QGIS运行环境不包含在适配器包中。上述KB不是完整安装体积。用户自行安装，不自动修改现有DSH/Pro/QGIS配置。

后续：Pro侧栏GUI安装验收与对应新宿主重编译、QGIS3.x实机、中文/复杂字段与编辑场景、当前视图AOI及样式同步、qgis.run动态模型端口另行推进。当前原生模型入口使用GeoSpace模型，不能表述为QGIS/Pro原生ModelBuilder无损兼容。

安装门禁复核：本机QGIS4安装器会把缺省最高版本推导为最低版本的同一主版本末尾，已显式声明3.34–4.99范围；本机安装器isCompatible真实判断通过。范围声明不替代QGIS3.x实机验收。Pro侧栏对重复图层名拒绝发送，避免GP按名称绑定歧义；最终重新编译0警告0错误。

QGIS传输临时GeoPackage采用拥有明确生命周期的临时目录，成功或失败后释放；原始TIFF始终只读，下载成果按资源版本隔离保留。适配器源码和包内公共客户端一致，最终安装包以h6-release.json摘要为准。

最终代码ab8ce01的最新11个自动检查全部成功：项目检查10项（后端、旧Web、三个DSH版本、五平台运行包）以及独立Web1项。运行记录为 https://github.com/IMosanI/geospace-gis-agent/actions/runs/41389430108 与 https://github.com/IMosanI/geospace-gis-agent/actions/runs/41389430002 。本次收尾仅补文档/证据，不再重复运行相同源码验证。

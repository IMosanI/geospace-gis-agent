# C3：DSH样式与工程数据修复（0.1.12）

日期：2026-10-09。用户反馈五项实际问题；本轮以这些问题为范围，不增加算法数量。用户选择自行安装更新包，新版Desktop视觉和交互保持待验收。

## 改动与原因

1. 新建工程：Electron不支持window.prompt，改成原生dialog内的React表单；名称修剪、错误留窗、重复提交和提交期间关闭门禁已验证。
2. 宿主样式：移除旧TUI配色、点阵背景和等宽品牌字形，使用DSH公开主题token、宿主字体、圆角和控件。深浅主题跟随宿主；新版实际视觉待用户验收。
3. 源坐标系与地图显示：源CRS缺失、文件声明错误、工程显示CRS分别处理。错误声明须显式纠正并保留原声明。地图改用OpenLayers/Proj4，读取本地EPSG定义，真实重投影矢量/栅格显示；工程保存display CRS，中心仍按WGS84交换。切换区域投影时校验当前中心在适用区，避免静默移动。栅格预览原为EPSG:3857，按该实际投影加载再重投影。
4. Shapefile：可同时选择同名SHP、SHX、DBF及已有PRJ/CPG等组件，后端通过受限ZIP安全通路解码；缺件有具体提示。ZIP继续兼容。无效几何须显式开启修复，记录修复数量和仅1e-8度内边界浮点残差的夹紧数量；真实越界、空或不支持的修复结果仍拒绝。
5. 面板：图层/助手栏可拖调宽度、关闭和恢复；属性表上缘可拖调高度。支持键盘方向键、Shift、Home/End、双击默认尺寸，保存布局偏好，窗口收缩时临时隐藏/压缩而不覆盖偏好。

另补连接失败状态及重新连接按钮。导入上传总量16MiB、请求24MiB、规范化矢量64MiB，可用GEOSPACE_MAX_DATASET_BYTES收紧；要素和解码守卫保持。超限须裁剪/分块，不宣称大文件工作器已交付。

## 验证

- 完整后端1053项通过（含真实PostGIS）；导入定向108项、投影/工程/导入组合157项通过。
- 插件90项通过，含5项React新建工程交互、6项布局边界、直接组件导入、投影往返和PNG取消/完成门禁；发布build/pack通过。
- 原Web73项及build通过。未以模拟Canvas编码测试代替真实地图PNG视觉/落盘。
- 用户目录只读样本：nybb（EPSG:2263）、states GeoJSON（EPSG:4269）和states直接Shapefile成功；world.geojson开启修复后177要素、修复1项；world.zip开启修复后3566要素、修复27项、夹紧4坐标，规范化约48.76MiB，12.15秒。用户样本未修改、未复制进Git。
- 独立复查指出CRS跨工程对话框、旧地图请求取消污染新工程和区域投影中心约束三项，均已修正。

## 交付与剩余

Windows安装包：C:/path/to/geospace/releases/geospace-dsh-gis-0.1.12.tgz。在DSH Desktop插件管理中安装；Desktop profile由应用维护。GIS服务继续127.0.0.1:18768，现有profile覆盖地址保留。更新前已备份profile到C:/Users/<user>/.dsh/profiles/desktop/backup-geospace-0.1.12；本轮未改变模型或连接配置。

用户自行安装后核对新建工程、主题、选文件、不同CRS定位、拖拽/显隐/恢复和PNG实际导出。主模型自然语言全链路与其他既定47项迁移门禁继续，不能认定C3整体完成。

实现依据：[OpenLayers投影注册示例](https://openlayers.org/en/latest/examples/reprojection-by-code.html)、[地图导出示例](https://openlayers.org/en/latest/examples/export-map.html)；DSH主题依据本机官方0.2.0-rc.2 primitives公开CSS。

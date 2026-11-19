"""Trusted bilingual presentation metadata; shared by tools, UI and retrieval."""
from dataclasses import replace
from ..schemas import ToolLocalization

# Input/output semantics stay in each provider; these are names and retrieval hints.
LOCALIZATIONS = {
    'vector.summarize_within': {'name':'面内汇总','description':'汇总每个面内的点数、线长或面积，并可按相交比例分摊数值字段，保留原区域属性。','aliases':['Summarize Within','面内点汇总','面内线汇总','面内统计','区域汇总']},
    'vector.simplify_degrees': {'name':'按度简化线要素','description':'按经纬度容差简化二维线，保留属性和标识。容差单位为度。','aliases':['简化','simplify','Douglas Peucker']},
    'vector.vertices': {'name':'提取线顶点','description':'将二维线的所有顶点转为点，保留属性和来源。','aliases':['顶点','vertices','提取节点']},
    'earthengine.ndvi': {'name':'GEE云端NDVI','description':'对工程所属Sentinel-2场景按质量掩膜和原10米网格计算NDVI并生成真实栅格。','aliases':['gee','earth engine','云端','遥感','哨兵','sentinel','ndvi','植被']},
    'vector.centroid': {'name': '要素质心', 'description': '逐要素计算二维平面质心，保留属性与标识。', 'aliases': ['质心', '中心点', 'centroid']},
    'vector.convex_hull': {'name': '全局凸包', 'description': '为整个集合生成凸包多边形，需要非共线坐标。', 'aliases': ['凸包', 'convex hull']},
    'vector.envelope': {'name': '全局外包矩形', 'description': '为整个集合生成沿坐标轴的外包矩形，需要正宽高。', 'aliases': ['外包矩形', '包络', '边界框', 'envelope', 'bbox']},
    'vector.explode': {'name': '多部件拆分', 'description': '拆分多部件要素，保留属性、标识与多边形孔洞。', 'aliases': ['拆分', '多部件', '单部件', 'explode']},
    'vector.dissolve': {'name': '多边形融合', 'description': '融合整个多边形集合，保留孔洞并清空属性。', 'aliases': ['融合', '合并', 'dissolve', 'union']},
    'vector.difference': {'name': '多边形差集', 'description': '逐要素扣除融合后的掩膜区域，保留属性与标识。', 'aliases': ['差集', '擦除', 'difference', 'erase']},
    'db.status': {'name': '数据库连接状态', 'description': '查看当前工程连接是否需要重新启用。', 'aliases': ['数据库', '连接状态', 'postgis', 'database status']},
    'db.tables': {'name': '浏览空间表', 'description': '查看 PostGIS 空间表及几何类型和坐标系。', 'aliases': ['数据库', '空间表', '表目录', 'postgis', 'tables']},
    'db.table_info': {'name': '空间表信息', 'description': '查看字段、主键、行数和空间范围。', 'aliases': ['数据库', '空间表信息', '表字段', 'srid', 'postgis', 'table metadata']},
    'db.query': {'name': '数据库只读查询', 'description': '使用 SQL 和 PostGIS 函数进行受限查询。', 'aliases': ['数据库', 'sql', '只读', '查询', '只读查询', '空间查询', 'postgis', 'select']},
    'db.export': {'name': '空间表导入地图', 'description': '筛选空间数据并作为新的地图图层加入工程。', 'aliases': ['数据库', '空间导入', '导入地图', '导出空间表', 'postgis', 'export']},
    'qgis.run': {'name': 'QGIS 通用算法', 'description': '从本机工具库选择算法，打开实际参数窗口并保存空间成果。', 'aliases': ['qgis', '处理算法', '通用算法', 'processing']},
    'raster.band_subset': {'name': '波段提取与重排', 'description': '按指定顺序提取同一影像的波段，保留各波段名称、单位和有效像元范围。', 'aliases': ['遥感','envi','band selection','spectral subset','波段组合']},
    'raster.pca': {'name': '主成分分析（PCA）', 'description': '按协方差分解多波段影像，输出按解释方差排序的主成分。仅使用各输入波段共同有效的像元。', 'aliases': ['遥感','envi','主成分变换','principal components','forward pc rotation']},
    'raster.kmeans': {'name': 'K-Means 非监督分类', 'description': '按所选波段的光谱距离聚类，生成从 1 开始编号的分类影像。类别的地物含义需结合样本判读。', 'aliases': ['遥感','envi','kmeans','聚类','unsupervised classification']},
    'raster.index': {'name': '归一化光谱指数', 'description': '选择NDVI、NDWI或NDBI，并明确正向和减去的谱段。', 'aliases': ['遥感', '光谱指数', '水体指数', '建筑指数', '植被指数', 'ndwi', 'ndbi', 'spectral index']},
    'terrain.describe': {'name': 'DEM高程概览', 'description': '核对高程单位、有效值与地面分辨率。', 'aliases': ['dem', '高程', '地形', '网格', '高程单位', 'elevation']},
    'terrain.slope': {'name': 'DEM坡度', 'description': '按真实地面距离计算角度或百分比坡度。', 'aliases': ['dem', '坡度', '地形', '倾斜角', 'slope', 'gradient']},
    'terrain.aspect': {'name': 'DEM坡向', 'description': '计算下坡方向：北0°、东90°，平地记为-1。', 'aliases': ['dem', '坡向', '地形', '下坡方向', 'aspect']},
    'terrain.hillshade': {'name': 'DEM山体阴影', 'description': '设置光照方位、仰角与垂直夸张，可使用多光源。', 'aliases': ['dem', '阴影', '晕渲', '山体阴影', '地形', 'hillshade', 'shaded relief']},
    'vector.buffer': {'name': '缓冲区', 'description': '按米或千米建立周边范围，可选择融合重叠区域。', 'aliases': ['缓冲', '缓冲区', '周边范围', '影响范围', '邻近范围', 'buffer', 'buffering', 'buffers']},
    'vector.query': {'name': '空间与属性查询', 'description': '按字段条件或地图范围筛选要素。', 'aliases': ['查询', '空间查询', '属性查询', '筛选', '过滤', 'filter', 'select', 'query']},
    'vector.intersection': {'name': '区域裁剪', 'description': '用多边形区域裁剪另一个矢量图层。', 'aliases': ['裁剪', '相交', '叠加', '交集', '掩膜', 'clip', 'intersection', 'intersect']},
    'data.describe': {'name': '矢量数据概览', 'description': '查看要素数量、字段、范围和来源。', 'aliases': ['数据概览', '矢量概览', '元数据', '字段', '要素数', 'describe', 'metadata']},
    'raster.describe': {'name': '栅格数据概览', 'description': '查看波段、像元大小、范围和坐标系。', 'aliases': ['遥感', '影像信息', '栅格信息', '波段信息', '元数据', 'raster metadata']},
    'raster.ndvi': {'name': 'NDVI植被指数', 'description': '选择红光和近红外波段计算植被指数。', 'aliases': ['遥感', '植被', '植被指数', '红光', '近红外', 'ndvi', 'vegetation']},
    'raster.threshold': {'name': '栅格阈值筛选', 'description': '输出0/1二值掩膜：区间内为1、区间外为0，保留源有效掩膜，不保留原NDVI值。', 'aliases': ['遥感', '阈值', '阈值筛选', '二值化', 'threshold', 'mask']},
    'raster.clip': {'name': '栅格区域裁剪', 'description': '按地理范围裁剪栅格。', 'aliases': ['遥感', '栅格裁剪', '影像裁剪', '裁剪', '研究区', 'raster clip', 'crop']},
    'raster.stats': {'name': '波段统计', 'description': '全分辨率统计；二值掩膜使用selected_count和area_m2报告选中像元及面积，均值不是源NDVI均值。', 'aliases': ['遥感', '栅格统计', '波段统计', '像元统计', '平均值', 'statistics', 'stats']},
    'raster.points': {'name': '栅格转点', 'description': '将有效像元转换为带数值的点要素。', 'aliases': ['遥感', '栅格转点', '像元中心', '像元点', 'raster to points', 'pixel centers']},
    'raster.reproject': {'name': '栅格重投影', 'description': '将栅格转换到指定坐标参考系。', 'aliases': ['遥感', '栅格重投影', '影像重投影', '重投影', '坐标转换', 'reproject', 'warp']},
    'insar.describe': {'name': 'InSAR成果概览', 'description': '核对形变单位、视线方向与参考基准。', 'aliases': ['insar', '形变', '雷达干涉', '形变成果', '视线向', 'los', 'deformation metadata']},
    'insar.normalize': {'name': 'InSAR单位规范化', 'description': '按明确的单位和方向约定规范形变成果。', 'aliases': ['insar', '形变', '单位转换', '符号规范化', '视线向', 'los', 'normalize']},
    'insar.anomaly': {'name': 'InSAR异常区域', 'description': '提取超过形变阈值的区域。', 'aliases': ['insar', '形变', '异常区', '形变异常', '阈值', 'los', 'deformation anomaly']},
    'map.compose': {'name': '专题地图', 'description': '生成包含标题、图例、比例尺和指北针的SVG地图。', 'aliases': ['制图', '专题地图', '地图导出', '地图布局', '图例', 'svg', 'cartography']},
    'map.thematic': {'name': '专题地图制图', 'description': '按数据字段分级设色或绘制比例符号，设置版式并导出 PNG、SVG、PDF 或 JPEG。', 'aliases': ['制图', '专题地图', '分级设色', '分位数', '比例符号', '地图导出', 'pdf', 'png', 'thematic', 'choropleth']},
    'map.raster': {'name': '栅格地图制图', 'description': '设置单波段或 RGB 显示、拉伸与阴影，生成可下载的地图。', 'aliases': ['制图', '栅格制图', '遥感制图', 'rgb', '地图导出', '色带', 'raster map']},
    'map.capabilities': {'name': '制图能力概览', 'description': '查看可用分级方法、投影、配色与离线背景资源。', 'aliases': ['制图能力', '制图支持', '地图格式', '投影支持', 'cartography capabilities']},
}


def localize_definition(definition):
    registrations = []
    for registration in definition.registrations:
        value = LOCALIZATIONS.get(registration.spec.id)
        if value is not None:
            locales = dict(registration.spec.localizations)
            locales.setdefault('zh-CN', ToolLocalization.model_validate(value))
            registration = replace(registration, spec=registration.spec.model_copy(update={'localizations': locales}))
        registrations.append(registration)
    return replace(definition, registrations=tuple(registrations))

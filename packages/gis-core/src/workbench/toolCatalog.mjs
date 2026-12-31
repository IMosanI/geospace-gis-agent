// ArcGIS-style functional organization; entries retain the registered GIS tool IDs.
export const toolboxes = [
  {id:'analysis', name:'分析工具', english:'Analysis'},
  {id:'spatial', name:'空间分析工具', english:'Spatial Analyst'},
  {id:'imagery', name:'遥感影像处理', english:'Remote Sensing'},
  {id:'management', name:'数据管理工具', english:'Data Management'},
  {id:'conversion', name:'转换工具', english:'Conversion'},
  {id:'cartography', name:'制图工具', english:'Cartography'},
  {id:'extensions', name:'扩展工具', english:'GeoSpace'},
];
const placement = {
  'network.route':['analysis','道路网络'],
  'statistics.spatial':['analysis','空间统计'],
  'terrain.hydrology':['spatial','水文分析'],
  'raster.interpolate':['spatial','插值与采样'],
  'raster.sample_points':['spatial','插值与采样'],
  'vector.buffer':['analysis','邻近分析'],
  'vector.query':['analysis','提取分析'],
  'vector.intersection':['analysis','提取分析'],
  'vector.difference':['analysis','叠加分析'],
  'vector.overlay_intersection':['analysis','叠加分析'],
  'vector.union':['analysis','叠加分析'],
  'vector.identity':['analysis','叠加分析'],
  'vector.symmetric_difference':['analysis','叠加分析'],
  'vector.spatial_join':['analysis','叠加分析'],
  'vector.select_location':['analysis','提取分析'],
  'vector.near':['analysis','邻近分析'],
  'vector.generate_near_table':['analysis','邻近分析'],
  'vector.polygon_neighbors':['analysis','邻近分析'],
  'vector.tabulate_intersection':['analysis','统计分析'],
  'vector.count_overlaps':['analysis','叠加分析'],
  'vector.update':['analysis','叠加分析'],
  'vector.multiple_ring_buffer':['analysis','邻近分析'],
  'vector.summary':['analysis','统计分析'],
  'vector.frequency':['analysis','统计分析'],
  'vector.summarize_within':['analysis','统计分析'],
  'vector.summarize_nearby':['analysis','统计分析'],
  'vector.attribute_join':['management','连接和关联'],
  'vector.merge':['management','常规'],
  'vector.simplify_degrees':['management','概化'],
  'vector.vertices':['management','要素'],
  'vector.simplify':['management','概化'],
  'vector.smooth':['management','概化'],
  'vector.dissolve_field':['management','概化'],
  'vector.extract_vertices':['management','要素'],
  'vector.points_along':['management','采样'],
  'vector.create_grid':['management','采样'],
  'vector.voronoi':['analysis','邻近分析'],
  'vector.delaunay':['management','三角剖分'],
  'vector.boundary':['management','要素'],
  'vector.representative_point':['management','要素'],
  'vector.centroid':['management','要素'],
  'vector.convex_hull':['management','要素 / 边界几何'],
  'vector.envelope':['management','要素 / 边界几何'],
  'vector.explode':['management','要素'],
  'vector.dissolve':['management','概化'],
  'data.describe':['management','要素 / 数据属性'],
  'raster.describe':['management','栅格 / 栅格属性'],
  'raster.stats':['management','栅格 / 栅格属性'],
  'raster.resample':['management','栅格 / 栅格处理'],
  'raster.align':['management','栅格 / 栅格处理'],
  'raster.normalize':['spatial','地图代数'],
  'raster.weighted_mean':['spatial','地图代数'],
  'raster.calculator':['spatial','地图代数'],
  'raster.reclassify':['spatial','重分类'],
  'raster.jenks':['spatial','重分类'],
  'raster.otsu':['imagery','影像分类'],
  'raster.change_matrix':['imagery','变化检测'],
  'raster.kernel_density':['spatial','密度分析'],
  'raster.road_cost':['spatial','距离分析'],
  'raster.cost_distance':['spatial','距离分析'],
  'raster.governance_grid':['spatial','分区分析'],
  'raster.focal':['spatial','邻域分析'],
  'raster.clip_mask':['spatial','提取分析'],
  'raster.zonal':['spatial','分区分析'],
  'raster.polygonize':['conversion','由栅格转出'],
  'vector.rasterize':['conversion','转为栅格'],
  'raster.reproject':['management','投影和变换 / 栅格'],
  'raster.clip':['spatial','提取分析'],
  'raster.threshold':['spatial','提取分析'],
  'raster.band_subset':['imagery','波段处理'],
  'raster.pca':['imagery','影像变换'],
  'raster.kmeans':['imagery','影像分类'],
  'raster.percent_stretch':['imagery','影像增强'],
  'raster.histogram_equalization':['imagery','影像增强'],
  'raster.class_majority':['imagery','分类后处理'],
  'raster.ndvi':['imagery','光谱指数'],
  'raster.index':['imagery','光谱指数'],
  'terrain.describe':['spatial','表面分析'],
  'terrain.slope':['spatial','表面分析'],
  'terrain.aspect':['spatial','表面分析'],
  'terrain.hillshade':['spatial','表面分析'],
  'raster.points':['conversion','由栅格转出'],
  'db.status':['management','工作空间 / 数据库'],
  'db.tables':['management','工作空间 / 数据库'],
  'db.table_info':['management','工作空间 / 数据库'],
  'db.query':['management','表 / 数据库查询'],
  'db.export':['management','图层和表视图'],
  'map.compose':['cartography','地图输出'],
  'map.thematic':['cartography','地图输出'],
  'map.raster':['cartography','地图输出'],
  'map.capabilities':['cartography','制图设置'],
  'earthengine.ndvi':['extensions','Earth Engine / 云端遥感'],
  'earthengine.s2_composite':['extensions','Earth Engine / 云端遥感'],
  'insar.describe':['extensions','InSAR / 成果检查'],
  'insar.normalize':['extensions','InSAR / 单位与方向'],
  'insar.anomaly':['extensions','InSAR / 异常提取'],
  'python.env':['extensions','Python GIS'],
  'python.run':['extensions','Python GIS'],
  'qgis.run':['extensions','QGIS 工具库'],
};
const variants = {
  'vector.query':[
    {suffix:'attributes',name:'按属性筛选',description:'按字段、比较方式和数值筛选要素，保存满足条件的要素与属性。',aliases:['Select','属性选择','SQL','attribute'],hiddenFields:['bbox'],requiredFields:['field']},
    {suffix:'extent',name:'按范围筛选',description:'按 WGS84 西、南、东、北范围提取相交要素，保留完整几何。',aliases:['空间查询','范围选择','extent','bbox'],hiddenFields:['field','operator','value'],requiredFields:['bbox']},
  ],
  'raster.index':[
    {suffix:'ndvi',name:'NDVI 植被指数',description:'计算 (近红外 − 红光) / (近红外 + 红光)，提取植被光谱信息。',aliases:['植被','vegetation'],defaults:{index:'NDVI'},hiddenFields:['index']},
    {suffix:'ndwi',name:'NDWI 水体指数',description:'计算 (绿光 − 近红外) / (绿光 + 近红外)，增强地表水体信息。',aliases:['水体','water'],defaults:{index:'NDWI'},hiddenFields:['index']},
    {suffix:'mndwi',name:'MNDWI 改进水体指数',description:'计算 (绿光 − 短波红外1) / (绿光 + 短波红外1)，有效抑制建筑与泥沙背景噪声。',aliases:['水体','改进水体','mndwi','water'],defaults:{index:'MNDWI'},hiddenFields:['index']},
    {suffix:'ndbi',name:'NDBI 建筑指数',description:'计算 (短波红外 − 近红外) / (短波红外 + 近红外)，增强建成区信息。',aliases:['建筑','建成区','built-up'],defaults:{index:'NDBI'},hiddenFields:['index']},
  ],
  'terrain.hillshade':[
    {suffix:'standard',name:'山体阴影',description:'按光照方位角和高度角生成单方向地形阴影。',aliases:['hillshade','晕渲'],defaults:{multidirectional:false},hiddenFields:['multidirectional']},
    {suffix:'multidirectional',name:'多方向山体阴影',description:'组合多个方向的光照，增强不同朝向的地形细节。',aliases:['multidirectional','多向晕渲'],defaults:{multidirectional:true},hiddenFields:['multidirectional','azimuth']},
  ],
};
const normalize = value => String(value || '').normalize('NFKC').toLowerCase();
export const catalogKey = tool => tool.catalog?.key || tool.id;
export const resolveCatalogTool = (entries,key,tools=[]) => entries.find(tool=>catalogKey(tool)===key)||tools.find(tool=>tool.id===key);
export function createToolCatalog(tools,{splitQueries=true}={}) {
  return tools.flatMap(tool => {
    const [boxId,set] = placement[tool.id] || (tool.input_schema?.['x-geospace-panel']==='raster'
      ? ['imagery','影像分割'] : ['extensions','其他工具']);
    const box = toolboxes.find(value => value.id === boxId);
    const localized = tool.localizations?.['zh-CN'];
    const choices=tool.id==='vector.query'&&!splitQueries?[{}]:variants[tool.id]||[{}];
    return choices.map(variant => ({...tool,catalog:{
      ...variant,key:tool.id+(variant.suffix?'::'+variant.suffix:''),boxId,set,
      name:variant.name || (tool.id==='raster.ndvi'?'NDVI（质量掩膜）':localized?.name || tool.name),
      description:variant.description || localized?.description || tool.description,
      path:[box.name,...set.split(' / ')],boxEnglish:box.english,
    }}));
  });
}
export function groupToolCatalog(entries) {
  return toolboxes.map(box => {
    const items=entries.filter(tool=>tool.catalog.boxId===box.id),sets=new Map();
    for(const tool of items){const key=tool.catalog.set;if(!sets.has(key))sets.set(key,[]);sets.get(key).push(tool);}
    return {...box,count:items.length,sets:[...sets].map(([name,tools])=>({name,key:box.id+'/'+name,tools}))};
  }).filter(box=>box.count);
}
export function filterToolCatalog(entries, query, remoteIds=[]) {
  const words=normalize(query).trim().split(/\s+/).filter(Boolean);
  if(!words.length)return entries;
  const local=entries.filter(tool=>{
    const c=tool.catalog;
    const terms=[c.name,c.description,tool.id,...c.path,c.boxEnglish,...(c.aliases||[]),...(!c.suffix?Object.values(tool.localizations||{}).flatMap(value=>value.aliases||[]):[])];
    const haystack=normalize(terms.join(' '));return words.every(word=>haystack.includes(word));
  });
  const localKeys=new Set(local.map(catalogKey)),localTools=new Set(local.map(tool=>tool.id)),remote=new Set(remoteIds);
  return entries.filter(tool=>localKeys.has(catalogKey(tool))||remote.has(tool.id)&&!localTools.has(tool.id));
}
export function toolFormSchema(tool) {
  return {...tool.input_schema,required:[...new Set([...(tool.input_schema.required||[]),...(tool.catalog?.requiredFields||[])])]};
}

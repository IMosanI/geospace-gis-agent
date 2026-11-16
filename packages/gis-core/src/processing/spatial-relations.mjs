export const spatialRelationships = [
  ['intersects', '相交', '输入要素与任一选择要素有公共位置，包含边界接触。'],
  ['contains', '包含（含边界）', '输入要素覆盖任一选择要素的全部位置，包含落在边界上的要素。'],
  ['within', '位于内部（含边界）', '任一选择要素覆盖输入要素的全部位置。'],
  ['contains_clementini', '包含（Clementini）', '输入要素包含选择要素，且两者内部有公共位置；仅落在边界上不算。'],
  ['within_clementini', '位于内部（Clementini）', '输入要素位于某个选择要素内部，且两者内部有公共位置。'],
  ['touches', '边界接触', '两个要素有公共位置，但内部不相交。'],
  ['overlaps', '重叠', '同维度要素部分重叠；完全包含或几何相同不算重叠。'],
  ['equals', '几何相同', '位置和形状拓扑相同，忽略要素 ID 与属性。'],
  ['within_distance', '在距离范围内', '输入几何到任一选择几何的最短平面距离不大于给定值。'],
];

// Send only geometry to the Worker; original positions remain unchanged.
export function selectionGeometryCollection(collection) {
  return {type:'FeatureCollection',...(collection.crs?{crs:collection.crs}:{}),features:collection.features.map(feature=>({type:'Feature',properties:null,geometry:feature?.geometry??null}))};
}

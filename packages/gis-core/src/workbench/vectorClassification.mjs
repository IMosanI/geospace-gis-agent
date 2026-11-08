// Linear R-7 sample quantiles, inclusive upper bounds; source properties remain
// unchanged. Empty/null/string/boolean values receive the explicit NoData color.
export const VECTOR_PALETTES={
 blues:['#eff6ff','#dbeafe','#bfdbfe','#93c5fd','#60a5fa','#3b82f6','#2563eb','#1d4ed8','#1e3a8a'],
 warm:['#fff7ed','#ffedd5','#fed7aa','#fdba74','#fb923c','#f97316','#ea580c','#c2410c','#7c2d12'],
 viridis:['#440154','#472d7b','#3b528b','#2c728e','#21918c','#27ad81','#5cc863','#aadc32','#fde725'],
};
const numeric=value=>typeof value==='number'&&Number.isFinite(value);
const features=collection=>collection?.type==='Feature'?[collection]:collection?.features||[];
export function numericVectorFields(collection){
 const counts=new Map();
 for(const feature of features(collection))for(const [field,value] of Object.entries(feature.properties||{}))if(numeric(value))counts.set(field,(counts.get(field)||0)+1);
 return [...counts].map(([name,count])=>({name,count}));
}
export function graduatedModel(collection,settings){
 if(!settings)return null;
 const all=features(collection),values=all.map(feature=>feature.properties?.[settings.field]).filter(numeric).sort((a,b)=>a-b);
 if(!values.length)throw new Error('当前字段没有可用数值，请更换字段或恢复单色。');
 const min=values[0],max=values.at(-1),requested=settings.classes;
 if(!Number.isInteger(requested)||requested<2||requested>9||!['equal_interval','quantile'].includes(settings.method)||!VECTOR_PALETTES[settings.palette])throw new Error('分级设置无效');
 const breaks=[];
 if(min===max)breaks.push(max);
 else for(let index=1;index<=requested;index++){
  let upper=max;
  if(index<requested){
   if(settings.method==='equal_interval')upper=min+(max-min)*index/requested;
   else{const position=(values.length-1)*index/requested,lo=Math.floor(position),weight=position-lo;upper=values[lo]+((values[lo+1]??values[lo])-values[lo])*weight;}
  }
  if(!breaks.length||upper>breaks.at(-1))breaks.push(upper);
 }
 const palette=VECTOR_PALETTES[settings.palette],colors=breaks.map((_,index)=>palette[breaks.length===1?4:Math.round(index*(palette.length-1)/(breaks.length-1))]);
 const model={field:settings.field,method:settings.method,requested,minimum:min,maximum:max,breaks,colors,counts:breaks.map(()=>0),valid:values.length,missing:all.length-values.length,missingColor:settings.missing_color||'#8b929c'};
 for(const value of values)model.counts[classIndex(model,value)]++;
 return model;
}
export function classIndex(model,value){
 if(!numeric(value))return -1;
 const index=model.breaks.findIndex(upper=>value<=upper);
 return index<0?model.breaks.length-1:index;
}
export function classifiedColor(model,value){const index=classIndex(model,value);return index<0?model.missingColor:model.colors[index];}
export function classificationExpression(model){
 if(!model)return null;
 const value=['get',model.field],number=['number',value,0],expression=['case',['!=',['typeof',value],'number'],model.missingColor];
 for(let index=0;index<model.breaks.length-1;index++)expression.push(['<=',number,model.breaks[index]],model.colors[index]);
 expression.push(model.colors.at(-1));return expression;
}
const numberLabel=value=>new Intl.NumberFormat('zh-CN',{maximumSignificantDigits:6}).format(value);
export function graduationRows(model){return model.breaks.map((upper,index)=>({color:model.colors[index],label:(index?'('+numberLabel(model.breaks[index-1]):'['+numberLabel(model.minimum))+' – '+numberLabel(upper)+']',count:model.counts[index]}));}

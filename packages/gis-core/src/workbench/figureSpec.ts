export const chartKinds = {
  bars:'条形图', histogram:'直方图', line:'折线图', scatter:'散点与回归',
  grouped:'分组柱状图', stacked:'堆叠柱状图', box:'箱线图', violin:'小提琴图',
  detector:'地理探测器 q 交互矩阵',shap:'SHAP 贡献排序',seasonal:'时间序列分解',
  correlation:'相关性热力图', matrix:'数值矩阵', map:'工程成图',
};
export type Kind = keyof typeof chartKinds;
export type Table = {columns:string[];rows:Record<string,unknown>[]};
export type Draft = {
  kind:Kind; title:string; xlabel:string; ylabel:string; source:string; text:string;
  table:Table; fields:string[]; label:string; x:string; error:string;
  period?:number;bins:number; decimals:number; limit:number; order:string; regression:boolean;
  values:boolean; lower:string; upper:string;
};
export const example='分区\t水面占比 (%)\t草甸占比 (%)\nA1\t0\t26\nA2\t0\t35\nA3\t6.82\t24\nA4\t0\t40\nB1\t28.24\t14\nB2\t33.4\t10\nB3\t22.74\t12\nB4\t11.74\t23\nC1\t7.76\t31\nC2\t0\t39\nC3\t0\t33\nC4\t0\t42';

export function readTable(text:string):Table {
  const lines=text.replace(/\r/g,'').split('\n').filter(line=>line.trim());
  const sep=lines[0]?.includes('\t')?'\t':',';
  const columns=(lines.shift()||'').split(sep).map(x=>x.trim());
  if(!columns.length||columns.some(x=>!x)||new Set(columns).size!==columns.length)
    throw Error('首行需填写不重复的列名');
  if(!lines.length||lines.length>10000||columns.length>100)throw Error('支持 1–10000 行、最多 100 列');
  const rows=lines.map((line,i)=>{
    const cells=line.split(sep).map(x=>x.trim());
    if(cells.length!==columns.length)throw Error('第 '+(i+2)+' 行列数不一致');
    return Object.fromEntries(columns.map((name,j)=>[name,cells[j]===''?null:
      /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(cells[j])?Number(cells[j]):cells[j]]));
  });
  return {columns,rows};
}

export function numeric(t:Table){
  return t.columns.filter(k=>t.rows.some(row=>Number.isFinite(row[k])));
}
export function multi(k:Kind){return !['bars','histogram','scatter','map','seasonal'].includes(k);}
export function draft(table:Table,source='',text='',title=''):Draft {
  const cols=numeric(table);
  return {kind:'bars',source,text,title,table,fields:cols.slice(0,1),
    label:table.columns.find(k=>!cols.includes(k))||'',x:'',error:'',xlabel:'',ylabel:'',
    bins:0,decimals:2,limit:12,order:'desc',regression:true,values:true,lower:'',upper:''};
}
export function panel(d:Draft) {
  if(d.kind==='map'){
    if(!d.source)throw Error('请先选择一张工程成图');
    return {kind:d.kind,title:d.title,asset:d.source};
  }
  const {rows}=d.table;
  if(!d.fields.length)throw Error('请选择至少一列数值');
  if(rows.length>10000)throw Error('数据超过 10000 行，请先汇总');
  if(d.kind==='scatter'&&!d.x)throw Error('散点图需要横轴数值列');
  const names=multi(d.kind)?d.fields:d.fields.slice(0,1);
  const column=(name:string)=>rows.map(r=>Number.isFinite(r[name])?r[name]:null);
  const horizontal=['bars','histogram'].includes(d.kind);
  const x=['scatter','line'].includes(d.kind)?d.x:'';
  const matrix=['matrix','correlation'].includes(d.kind);
  return {kind:d.kind,title:d.title,names,series:names.map(column),
    x:x?column(x):[],error:d.kind==='bars'&&d.error?column(d.error):[],
    labels:d.label?rows.map(row=>String(row[d.label]??'—')):[],
    xlabel:d.xlabel||(horizontal?names[0]:x),ylabel:d.ylabel||(d.kind==='histogram'?'频数':!horizontal&&!matrix&&names.length===1?names[0]:''),
    period:d.period??12,regression:d.regression,show_values:d.values,decimals:d.decimals,bins:d.bins,
    order:d.order,limit:d.limit,lower:matrix||!d.lower?null:Number(d.lower),upper:matrix||!d.upper?null:Number(d.upper)};
}

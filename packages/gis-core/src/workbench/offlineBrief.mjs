const escape = value=>String(value).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (value,digits=4)=>Number.isFinite(value)
  ? value.toLocaleString('zh-CN',{maximumFractionDigits:digits}) : '未计算';
const area = value=>Number.isFinite(value) ? (value>0&&value<0.0001 ? fmt(value*1e6,3)+' m²' : fmt(value)+' km²') : '未计算';

export function otsuBrief(artifact,task,png,scope='',date=''){
  const m=artifact.metadata,r=artifact.raster;
  if(m?.operation!=='otsu'||r?.role!=='mask'||!Number.isFinite(m.otsu_threshold)||
     !Number.isInteger(m.valid_count)||!Number.isInteger(m.selected_count)||!(m.valid_count>0)||!(m.selected_count>=0 && m.selected_count<=m.valid_count))
    throw new Error('缺少可信的 Otsu 分类统计。');
  if(typeof png!=='string'||!/^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(png))throw new Error('无法读取成果预览图，请重新导出。');
  const percent=m.selected_count/m.valid_count*100;
  const bounds=r.bounds?.map(n=>fmt(n,6)).join('，') || '未记录';
  const title=escape(scope.trim() || '局部影像');
  const run=task?.created_at ? escape(task.created_at.slice(0,10)) : '未记录';
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title} · Otsu 分类简报</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:920px;padding:4%;background:#fff;color:#15344a;font:16px/1.65 system-ui,sans-serif;overflow-wrap:anywhere}
header{border-top:5px solid #116c76;padding-top:12px;color:#116c76;font-weight:700}
h1{font-size:clamp(24px,4vw,36px);line-height:1.3;margin:.5em 0}h2{font-size:18px;margin:1.2em 0 .3em}
p,figure{margin:.45em 0}main{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:center}
img{width:100%;height:310px;object-fit:contain;background:#eef3f6}
small,figcaption,footer{font-size:13px;color:#455e70}strong{display:block;color:#10616b;font-size:30px}
.bar{height:16px;background:#dde5eb;border-radius:4px;overflow:hidden}.bar div{height:100%;background:#2584eb}
b{color:#1673cd}aside{padding:12px 16px;margin:18px 0;background:#eaf6f5;border-left:4px solid #116c76}
footer{border-top:1px solid #b8c9d2;padding-top:10px}
@media(max-width:580px){main{grid-template-columns:1fr;gap:4px}img{height:240px}}
@media print{body{padding:0;font-size:11pt;print-color-adjust:exact}main{break-inside:avoid}img{height:70mm}}
</style></head><body>
<header>GeoSpace　/　遥感分析简报　·　Otsu 二值分类</header>
<h1>${title}的候选目标分布</h1>
<p>影像日期　${date?escape(date)+'（用户填写）':'未提供'}　·　任务提交日期　${run}（UTC）</p>
<main><figure><img alt="Otsu 提取区域分布图" src="data:image/png;base64,${png}">
<figcaption>北向上 · Web Mercator 预览<br><b>■ 蓝色</b> 为候选目标。浅底合并显示背景与无效区。</figcaption></figure>
<section><h2>候选目标面积</h2><strong>${area(m.area_km2)}</strong>
<p>统计范围内有效面积　${area(m.valid_area_km2)}</p>
<h2>有效像元中有 ${fmt(percent,2)}% 被选中</h2>
<div class="bar"><div style="width:${percent}%"></div></div>
<p>目标　${fmt(m.selected_count)} 像元<br>背景　${fmt(m.valid_count-m.selected_count)} 像元<br>有效合计　${fmt(m.valid_count)} 像元</p>
<small>百分比按像元数计算，面积口径为${escape(m.area_label||m.area_method||'未标明')}。</small></section></main>
<h2>范围与方法</h2>
<p>WGS84 西、南、东、北边界为 ${escape(bounds)}。网格 ${escape(r.width)} × ${escape(r.height)}，坐标系 ${escape(r.crs || '未记录')}。</p>
<p>取第 ${fmt(m.band)} 波段，将统计值域划分为 ${fmt(m.bins)} 箱，用 Otsu 法确定阈值。有效像元中，数值${m.direction==='below'?'小于或等于':'大于或等于'} ${fmt(m.otsu_threshold,10)} 的像元归入目标区。</p>
${m.value_min!=null||m.value_max!=null?'<p>估计阈值的值域为 '+(m.value_min==null?'无下限':fmt(m.value_min,8))+' 至 '+(m.value_max==null?'无上限':fmt(m.value_max,8))+'。分类覆盖全部有效像元。</p>':''}
<aside>结果仅适用于这幅影像的有效范围。用于水体识别时，阴影、云和湿地可能影响分类。未经独立验证，不能将候选面积直接作为全湖水域面积或变化趋势。</aside>
<footer>GeoSpace · raster.otsu　${escape(task?.tool_version || '版本未记录')}　·　成果版本 ${escape(String(r.version||'未记录').slice(0,24))}<br>本页已内嵌预览图，可离线阅读或打印为 PDF。</footer>
</body></html>`;
}

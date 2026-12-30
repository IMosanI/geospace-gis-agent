// This report is portable. Keep all content local and use only native HTML controls.
export const maskLabels = {
  equal:'网格、有效区与目标像元位置一致', grid_mismatch:'网格不同，已停止逐像元比较',
  mask_mismatch:'像元分布有差异', no_common_valid:'两份掩膜没有共同有效像元',
  summary_only:'仅有统计摘要，无法核实位置', no_reference:'此次运行没有研究包参考记录',
};
export const gridLabels = {crs:'坐标系', dimensions:'行列数', affine:'仿射变换', pixel_interpretation:'像元定义'};
export const maskColors = [
  ['#196e88','共同目标','2'], ['#c7501d','仅参考','3'], ['#4344bf','仅本次','4'],
  ['#f2bd2e','有效区不同','5'], ['#e7ecf0','共同背景','1'],
];
const escape = value => String(value ?? '—').replace(/[&<>"']/g, c =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const count = value => Number.isSafeInteger(value) ? value.toLocaleString('zh-CN') : '—';
const fraction = n => Number.isFinite(n) ? n.toFixed(6) : '目标并集为空';
const grid = s => s?.width && s?.height ? count(s.width)+' × '+count(s.height) : '—';

function evidence(name, s) {
  if (!s) return '';
  return `<h3>${name} · ${s.pixel_interpretation==='Area'?'像元区域':'像元中心点'}</h3>
    <p>仿射变换 <code>[${escape(s.transform.join(', '))}]</code></p>
    <p>有效区 <code>${escape(s.validity_sha256)}</code></p>
    <p>目标区 <code>${escape(s.foreground_sha256)}</code></p>`;
}

// A TIFF preview preserves rows and columns. Only infer a horizontal metric
// scale and grid north for square, north-up WGS 84 UTM cells.
function scaleBar(s) {
  const [a,b,,d,e] = s.transform;
  if (!/^EPSG:32[67](0[1-9]|[1-5][0-9]|60)$/.test(s.crs) ||
      b!==0 || d!==0 || a<=0 || e!==-a) return '';
  const width=a*s.width;
  if (!Number.isFinite(width) || width<1 || s.width<s.height/3) return '';
  const unit=10**Math.floor(Math.log10(width*0.3));
  const distance=[5,2,1].map(n=>n*unit).find(n=>n<=width*0.3) ?? unit;
  const label=distance>=1000?distance/1000+' km':distance+' m';
  return `<div class="scale"><span style="width:${distance/width*100}%"></span>${label}<b>网格北 ↑</b></div>`;
}

function differenceFigure(r) {
  if (!r.difference_png || !['mask_mismatch','equal','no_common_valid'].includes(r.status)) return '';
  if (typeof r.difference_png!=='string' || !/^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(r.difference_png))
    throw new Error('无法读取差异图，请重新核验。');
  const legend = maskColors.map(([color,label,code]) =>
    `<span><i style="background:${color}"></i>${code} ${label}</span>`).join('');
  return `<figure>
    <div class="sheet"><div class="frame" style="--ratio:${r.candidate.width/r.candidate.height}">
      <img src="data:image/png;base64,${r.difference_png}" alt="按原栅格行列显示的逐像元差异图">
      ${scaleBar(r.candidate)}
    </div></div>
    <figcaption>${legend}<span>0 共同无数据（透明）</span></figcaption>
  </figure>`;
}

function panel({result:r,referenceName,outputName,caption}, i) {
  const a=r.reference, b=r.candidate;
  const figure=differenceFigure(r);
  const mismatch=Object.entries(r.grid_checks || {}).filter(([,ok])=>!ok).map(([key])=>gridLabels[key]).join('、');
  const matched=r.exact_match===true && r.definition_matches!==false;
  const metrics=[];
  if (r.common_valid!=null && !mismatch) {
    metrics.push(['共同有效像元',count(r.common_valid)],['有效区差异',count(r.validity_diff)]);
    if (r.common_valid>0) {
      metrics.push(['共同有效区内分类差异',count(r.label_diff_on_common_valid)],
        ['仅参考 / 仅本次',count(r.reference_only)+' / '+count(r.candidate_only)],
        ['目标交集 / 并集',count(r.foreground_intersection)+' / '+count(r.foreground_union)],
        ['目标交并比 IoU',fraction(r.foreground_iou_common_valid)]);
    }
  }
  if (r.definition_matches!=null) metrics.push(['模型与输入',r.definition_matches?'与导入时一致':'已变化']);
  if (r.validity_match!=null) metrics.push(['有效区位置',r.validity_match?'一致':'不同']);
  if (r.foreground_match!=null) metrics.push(['目标位置',r.foreground_match?'一致':'不同']);
  const rows = [
    ['有效像元',count(a?.valid_count??r.summary?.band1_valid_count),count(b.valid_count)],
    ['目标像元',count(a?.selected_count??r.summary?.selected_count),count(b.selected_count)],
    ['列 × 行',grid(a??r.summary),grid(b)],['坐标系',a?.crs,b.crs],
  ];
  return `<section id="panel-${i}" aria-labelledby="title-${i}">
    <h2 id="title-${i}">${escape(referenceName)} <span>→</span> ${escape(outputName)}</h2>
    ${caption?`<p class="caption">${escape(caption)}</p>`:''}
    <div class="layout${figure?' map':''}">
      ${figure}
      <div>
        <div class="verdict${matched?' match':''}">${escape(maskLabels[r.status])}</div>
        ${mismatch?`<p>${escape(mismatch)}不一致。未重采样，请核对参考数据。</p>`:''}
        ${r.definition_matches===false?'<p>模型、工具版本或输入有变化，不能据此确认原实验复现。</p>':''}
        ${r.status==='summary_only'?'<p>原包没有空间摘要，数量相同也不能证明位置相同。</p>':''}
        <table><thead><tr><th>指标</th><th>参考</th><th>本次</th></tr></thead>
        <tbody>${rows.map(row=>'<tr>'+row.map((v,j)=>j?`<td>${escape(v)}</td>`:`<th scope="row">${v}</th>`).join('')+'</tr>').join('')}</tbody></table>
        ${metrics.length?`<dl>${metrics.map(([k,v])=>`<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>`:''}
        ${figure?'<p class="caption">只在共同有效区比较分类。黄色表示仅一侧有观测值，不计入分类差异。</p>':''}
      </div>
    </div>
    <details${mismatch?' open':''}><summary>运行记录、网格与 SHA-256 摘要</summary>
      <p>运行 <code>${escape(r.run_id)}</code> · 输出 <code>${escape(r.node_id)}</code></p>
      ${r.reference_resource?`<p>参考版本 <code>${escape(r.reference_resource.version)}</code></p>`:''}
      ${r.candidate_version?`<p>本次版本 <code>${escape(r.candidate_version)}</code></p>`:''}
      ${evidence('参考',a)}${evidence('本次',b)}
    </details>
  </section>`;
}

export function maskReport(cases, title='二值掩膜核验', credit='') {
  if (!cases.length) throw new Error('没有可导出的核验记录。');
  const multiple=cases.length>1;
  const rules=multiple?cases.map((_,i)=>
    `#view-${i}:checked ~ #panel-${i}{display:block}`).join(''):'';
  const controls=multiple?cases.map(({label},i)=>
    `<input id="view-${i}" name="view" type="radio" aria-controls="panel-${i}" ${i===0?'checked':''}>
    <label for="view-${i}">${escape(label)}</label>`).join(''):'';
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${escape(title)} · GeoSpace</title>
<style>
*{box-sizing:border-box}
body{max-width:980px;margin:auto;padding:clamp(14px,4vw,42px);color:#183547;background:white;font:15px/1.6 system-ui,sans-serif;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
header{border-top:4px solid #146a72;padding-top:12px;color:#146a72;font-weight:650;letter-spacing:.06em}
h1,h2,h3,p,figure,dl{margin:0}
h1{font-size:clamp(23px,4vw,33px);margin:6px 0 14px}
h2{font-size:clamp(18px,3vw,22px);margin:0 0 6px}h2 span{color:#5d7582}
h3{font-size:15px;margin:14px 0 4px}p{margin:6px 0}
input{position:absolute;opacity:0;width:1px;height:1px}
label{display:inline-block;padding:8px 13px;background:#eef3f6;color:#254352;margin:0 6px 6px 0;border-radius:5px;cursor:pointer}
input:checked + label{background:#135f67;color:white;font-weight:650}
input:focus-visible + label{outline:3px solid #c7501d;outline-offset:2px}
input ~ section{display:none}${rules}
section{margin-top:12px}.layout{margin:16px 0}.map{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.09fr);gap:clamp(18px,3vw,34px)}
.sheet{background:#f6f8fa;padding:8px}
.frame{width:min(100%,calc(485px * var(--ratio)));margin:auto}
img{display:block;width:100%;height:auto;image-rendering:pixelated}
.scale{display:flex;align-items:center;gap:6px;font-size:12px;padding-top:6px;flex-wrap:wrap}
.scale span{height:7px;border:solid currentColor;border-width:0 1px 2px}
.scale b{margin-left:auto;font-weight:500}
figcaption{display:flex;gap:2px 13px;flex-wrap:wrap;margin-top:9px}figcaption span{display:flex;align-items:center;gap:5px}
i{width:12px;height:12px;border-radius:2px;print-color-adjust:exact}
.verdict{font-size:17px;font-weight:650;border-left:4px solid #c7501d;padding:8px 12px;background:#fff5ee}
.match{background:#e5f5f1;border-color:#146a72}
table{width:100%;border-collapse:collapse;text-align:right;table-layout:fixed;margin:13px 0}
th,td{padding:6px 0 6px 6px;border-bottom:1px solid #dde6ea;font-size:14px}
th:first-child{text-align:left;width:29%;padding-left:0}tbody th{font-weight:400}
dl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,auto);gap:4px 12px;margin:14px 0}
dd{text-align:right;margin:0;font-weight:600}details{border-top:1px solid #c8d6da;padding:12px 0}
summary{cursor:pointer;font-weight:600;font-size:15px}
details,figcaption,footer,.caption{color:#435c6b;font-size:13px}
code{font:12px/1.5 ui-monospace,monospace;word-break:break-all}
footer{border-top:1px solid #c8d6da;padding-top:8px}
@media(max-width:670px){.map{grid-template-columns:1fr}.frame{width:min(100%,calc(410px * var(--ratio)))}label{padding:10px}}
@media print{@page{size:A4;margin:12mm}body{padding:0;font-size:12px}h1{font-size:23px}label,input{display:none}.map{grid-template-columns:1fr 1.1fr;gap:18px}.frame{width:min(100%,calc(410px * var(--ratio)))}.layout,figure,table{break-inside:avoid}details,figcaption,footer,.caption,th,td{font-size:11px}}
</style></head>
<body><header>GeoSpace　/　空间核验</header><h1>${escape(title)}</h1>
<main>${controls}${cases.map(panel).join('')}</main>
<footer>核验反映结果一致性。分类精度需用独立真值评估。${credit?`<p>${escape(credit)}</p>`:''}</footer></body></html>`;
}

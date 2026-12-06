import React, {useMemo, useRef, useState} from 'react';
import {chartTicks, reportNumericColumns, reportSeries} from './analysisChart.mjs';

type Props = {
  reportTitle?: string;
  columns: string[];
  rows: Record<string, unknown>[];
  columnName: (key: string) => string;
};

const number = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 8});
const axisPlain = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 4});
function makeAxisFormatter(values: number[]): (v: number) => string {
  const maxAbs = Math.max(0, ...values.filter(Number.isFinite).map(Math.abs));
  if (maxAbs >= 1e8) {
    return v => (v === 0 ? '0' : axisPlain.format(Number((v / 1e8).toFixed(2))) + '亿');
  }
  if (maxAbs >= 1e5) {
    return v => (v === 0 ? '0' : axisPlain.format(Number((v / 1e4).toFixed(2))) + '万');
  }
  return v => axisPlain.format(v);
}
const width = 720;
const ink = '#17233b', muted = '#43536a', grid = '#dfe6ef', blue = '#3869aa';

function ratio(value: number, min: number, max: number) {
  const scale = Math.max(Math.abs(min), Math.abs(max));
  return (value / scale - min / scale) / (max / scale - min / scale);
}

export function AnalysisReportChart({columns, rows, columnName, reportTitle}: Props) {
  const metrics = useMemo(() => reportNumericColumns(columns, rows), [columns, rows]);
  const [metric, setMetric] = useState('');
  const [category, setCategory] = useState<string | null>(null);
  const [kind, setKind] = useState('bars');
  const [order, setOrder] = useState('desc');
  const [limit, setLimit] = useState(12);
  const currentMetric = metrics.includes(metric) ? metric :
    ['mean', 'count', 'feature_count', 'area_km2'].find(key => metrics.includes(key)) || metrics[0] || '';
  const defaultCategory = ['label', 'group', 'class_value', 'zone_value', 'class', 'category', 'code', 'source_id', 'shortboard_count'].find(key => columns.includes(key));
  const currentCategory = category ?? defaultCategory ?? '';
  const {points, total, boundaries} = useMemo(() => reportSeries(rows, currentMetric, currentCategory, kind, order, limit),
    [rows, currentMetric, currentCategory, kind, order, limit]);
  const chart = useRef<SVGSVGElement>(null);
  if (!metrics.length) return <p className="gs-muted">这份报告没有可绘制的数值字段。</p>;

  const histogram = kind === 'histogram';
  const metricName = columnName(currentMetric);
  const title = (reportTitle || metricName) + (histogram ? ' · 频数分布' : ' · 按行比较');
  const height = histogram ? 340 : 105 + points.length * 26;
  const plot = histogram ? {left:72,right:695,top:45,bottom:272} : {left:172,right:602,top:45,bottom:height-59};
  const min = Math.min(0, ...points.map(point => point.value));
  const max = Math.max(0, ...points.map(point => point.value));
  const ticks = chartTicks(min, max, histogram);
  const formatTick = makeAxisFormatter(ticks);
  const formatBoundary = makeAxisFormatter(boundaries);
  const start = ticks[0], end = ticks[ticks.length - 1];
  const x = (value: number) => plot.left + (plot.right - plot.left) * ratio(value, start, end);
  const y = (value: number) => plot.bottom - (plot.bottom - plot.top) * ratio(value, start, end);
  const binWidth = (plot.right - plot.left) / points.length;

  function saveChart() {
    if (!chart.current) return;
    const node = chart.current.cloneNode(true) as SVGSVGElement;
    node.setAttribute('width', String(width));
    node.setAttribute('height', String(height));
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(node)], {type:'image/svg+xml;charset=utf-8'}));
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = (reportTitle || metricName).replace(/[\/:*?"<>|]/g, '_') + (histogram?'－直方图.svg':'－条形图.svg');
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <section className="gs-report-chart" aria-label="统计图表">
    <div className="gs-report-chart-controls">
      <label>图表类型<select value={kind} onChange={event => setKind(event.target.value)}>
        <option value="bars">条形图</option><option value="histogram">直方图</option>
      </select></label>
      <label>数值字段<select value={currentMetric} onChange={event => setMetric(event.target.value)}>
        {metrics.map(key => <option key={key} value={key}>{columnName(key)}</option>)}
      </select></label>
      {!histogram && <>
        <label>分类标签<select value={currentCategory} onChange={event => setCategory(event.target.value)}>
          <option value="">报告行号</option>{columns.map(key => <option key={key} value={key}>{columnName(key)}</option>)}
        </select></label>
        <label>排序<select value={order} onChange={event => setOrder(event.target.value)}>
          <option value="desc">数值从高到低</option><option value="asc">数值从低到高</option><option value="report">报告顺序</option>
        </select></label>
        <label>显示条数<select value={limit} onChange={event => setLimit(Number(event.target.value))}>
          {[12,24,50].map(value => <option key={value}>{value}</option>)}
        </select></label>
      </>}
      <button type="button" onClick={saveChart}>下载 SVG 图表</button>
    </div>
    <p className="gs-muted">{histogram ? `使用全部 ${total} 个有效数值。` : `显示 ${points.length} 项，共 ${total} 个有效值。`}</p>
    <div className="gs-report-chart-scroll">
      <svg ref={chart} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={title} fontFamily="system-ui, sans-serif" fontSize="12">
        <title>{title}</title>
        <rect width={width} height={height} fill="#fff"/>
        <text x={20} y={26} fontSize={17} fontWeight={600} fill={ink}>{title}</text>
        {ticks.map(value => histogram ? <g key={value} fill={muted}>
          <line x1={plot.left} x2={plot.right} y1={y(value)} y2={y(value)} stroke={grid}/>
          <text x={plot.left-8} y={y(value)+4} textAnchor="end">{formatTick(value)}</text>
        </g> : <g key={value} fill={muted}>
          <line x1={x(value)} x2={x(value)} y1={plot.top} y2={plot.bottom} stroke={grid}/>
          <text x={x(value)} y={plot.bottom+19} textAnchor="middle">{formatTick(value)}</text>
        </g>)}
        {histogram ? <>
          {points.map((point, index) => <g key={index}>
            <title>{point.label}：{point.value}</title>
            <rect x={plot.left+index*binWidth} y={y(point.value)} width={binWidth} height={plot.bottom-y(point.value)} fill={blue} stroke="#fff"/>
          </g>)}
          <line x1={plot.left} x2={plot.left} y1={plot.top} y2={plot.bottom} stroke={muted}/>
          {boundaries.map((value,index) => {
            if (boundaries.length>8 && index%2 && index!==boundaries.length-1) return null;
            const position=boundaries.length===1 ? (plot.left+plot.right)/2 : plot.left+index*binWidth;
            return <g key={index}>
              <line x1={position} x2={position} y1={plot.bottom} y2={plot.bottom+5} stroke={muted}/>
              <text x={position} y={plot.bottom+20} fill={muted} textAnchor={index===boundaries.length-1?'end':'middle'}>{formatBoundary(value)}</text>
            </g>;
          })}
          <text x={19} y={(plot.top+plot.bottom)/2} fill={ink} textAnchor="middle" transform={`rotate(-90 19 ${(plot.top+plot.bottom)/2})`}>频数（报告行）</text>
        </> : <>
          {points.map((point,index) => {
            const row = plot.top + index*26;
            const label = Array.from(point.label);
            return <g key={index}>
              <title>{point.label}：{point.value}</title>
              <text x={plot.left-9} y={row+16} fill={muted} textAnchor="end">{label.length>15?label.slice(0,14).join('')+'…':point.label}</text>
              <rect x={Math.min(x(0),x(point.value))} y={row+5} width={Math.abs(x(point.value)-x(0))} height={17} fill={blue}/>
              <text x={width-18} y={row+17} textAnchor="end" fill={ink}>{number.format(point.value)}</text>
            </g>;
          })}
          <line x1={x(0)} x2={x(0)} y1={plot.top} y2={plot.bottom} stroke={muted}/>
        </>}
        <line x1={plot.left} x2={plot.right} y1={plot.bottom} y2={plot.bottom} stroke={muted}/>
        <text x={(plot.left+plot.right)/2} y={height-13} textAnchor="middle" fill={ink}>{metricName}</text>
      </svg>
    </div>
  </section>;
}

/** @param {unknown} value @returns {value is number} */
const finite = value => typeof value === 'number' && Number.isFinite(value);
const number = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 5});

/**
 * @param {string[]} columns
 * @param {Record<string, unknown>[]} rows
 */
export function reportNumericColumns(columns, rows) {
  return columns.filter(key => rows.some(row => finite(row[key])));
}

/**
 * @param {Record<string, unknown>[]} rows
 * @param {string} metric
 * @param {string} label
 * @param {string} kind
 * @param {string} order
 * @param {number} limit
 */
export function reportSeries(rows, metric, label, kind, order = 'report', limit = 24) {
  const values = rows.flatMap((row, index) => {
    const value = row[metric];
    if (!finite(value)) return [];
    const category = row[label];
    return [{
      value,
      label: !label ? String(index + 1) : category == null ? '（空值）' :
        typeof category === 'object' ? JSON.stringify(category) : String(category),
    }];
  });
  if (kind !== 'histogram') {
    if (order === 'desc') values.sort((a, b) => b.value - a.value);
    if (order === 'asc') values.sort((a, b) => a.value - b.value);
    return {points: values.slice(0, limit), total: values.length, boundaries: []};
  }
  if (!values.length) return {points: [], total: 0, boundaries: []};

  let min = Infinity, max = -Infinity;
  for (const {value} of values) {
    min = Math.min(min, value);
    max = Math.max(max, value);
  }
  if (min === max) return {points: [{label: number.format(min), value: values.length}], total: values.length, boundaries: [min]};
  const size = Math.min(12, Math.ceil(Math.sqrt(values.length)));
  const scale = Math.max(Math.abs(min), Math.abs(max));
  const start = min / scale, range = max / scale - start;
  const edge = index => index === size ? max : index === 0 ? min : (start + range * index / size) * scale;
  const points = Array.from({length: size}, (_, index) => ({
    label: number.format(edge(index)) + ' ～ ' + number.format(edge(index + 1)),
    value: 0,
  }));
  for (const {value} of values) {
    const index = Math.floor((value / scale - start) / range * size);
    points[Math.min(size - 1, Math.max(0, index))].value++;
  }
  return {points, total: values.length, boundaries: Array.from({length:size+1}, (_, index)=>edge(index))};
}


/** @param {number} min @param {number} max @param {boolean} integer */
export function chartTicks(min, max, integer = false) {
  if (min === max) max = min + 1;
  const span = max - min;
  const stepGuess = span / 5;
  const magnitude = 10 ** Math.floor(Math.log10(stepGuess));
  if (!Number.isFinite(span) || !magnitude) return min < 0 && max > 0 ? [min, 0, max] : [min, max];
  const step = Math.max(integer ? 1 : 0, ([1, 2, 2.5, 5, 10].find(value => value * magnitude >= stepGuess) || 10) * magnitude);
  const start = Math.floor(min / step) * step, end = Math.ceil(max / step) * step;
  if (!Number.isFinite(start) || !Number.isFinite(end)) return min < 0 && max > 0 ? [min, 0, max] : [min, max];
  return Array.from({length:Math.round((end - start) / step) + 1}, (_, index) => Number((start + index * step).toPrecision(14)));
}

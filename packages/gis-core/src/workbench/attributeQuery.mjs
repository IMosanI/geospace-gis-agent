// A small, non-executable SQL predicate grammar for local feature selections.
const own = (object, key) => object != null && Object.hasOwn(object, key);
const scalar = value => value == null || ['string', 'number', 'boolean'].includes(typeof value);
export const selectionMethods = [
  ['new', '新建选择集'], ['add', '添加到当前选择集'], ['remove', '从当前选择集中移除'],
  ['subset', '从当前选择集中选取'], ['switch', '反选当前选择集'], ['clear', '清除当前选择集'],
];
export const queryOperators = [
  ['eq', '等于'], ['ne', '不等于'], ['gt', '大于'], ['gte', '大于等于'], ['lt', '小于'], ['lte', '小于等于'],
  ['contains', '包含文字'], ['starts', '开头是'], ['ends', '结尾是'], ['like', '匹配 LIKE'],
  ['in', '属于列表 IN'], ['not_in', '不属于列表 NOT IN'], ['between', '介于 BETWEEN'],
  ['is_null', '为空 IS NULL'], ['not_null', '不为空 IS NOT NULL'],
];
export function queryFields(collection) {
  const names = new Set();
  for (const feature of collection?.features || []) for (const name of Object.keys(feature?.properties || {})) names.add(name);
  const refs = [{kind: 'id'}, ...[...names].map(name => ({kind: 'property', name}))];
  return refs.map(ref => {
    const types = new Set((collection?.features || []).map(feature => fieldValue(feature, ref)).filter(value => value != null).map(value => typeof value));
    return {key: JSON.stringify(ref), ref, label: ref.kind === 'id' ? '要素 ID（@id）' : ref.name, type: types.size === 1 && types.has('number') ? 'number' : types.size === 1 && types.has('boolean') ? 'boolean' : 'text'};
  });
}
function fieldValue(feature, ref) {
  return ref.kind === 'id' ? feature?.id : own(feature?.properties, ref.name) ? feature.properties[ref.name] : null;
}
export function uniqueQueryValues(collection, ref, limit = 200) {
  const values = new Map();
  for (const feature of collection?.features || []) {
    const value = fieldValue(feature, ref) ?? null;
    if (scalar(value) && (typeof value !== 'number' || Number.isFinite(value))) values.set(JSON.stringify(value), value);
  }
  const sorted = [...values.values()].sort((a, b) => a === null ? b === null ? 0 : 1 : b === null ? -1 : typeof a === typeof b ? a < b ? -1 : a > b ? 1 : 0 : typeof a < typeof b ? -1 : 1);
  return {values: sorted.slice(0, limit), total: sorted.length};
}
const sqlField = ref => ref.kind === 'id' ? '@id' : '"' + ref.name.replaceAll('"', '""') + '"';
const sqlLiteral = value => value == null ? 'NULL' : typeof value === 'string' ? "'" + value.replaceAll("'", "''") + "'" : typeof value === 'boolean' ? value ? 'TRUE' : 'FALSE' : String(value);
function typedValue(text, type) {
  if (type === 'number') {
    if (!text.trim() || !Number.isFinite(Number(text))) throw new Error('请输入有效数值');
    return Number(text);
  }
  if (type === 'boolean') {
    if (text !== 'true' && text !== 'false') throw new Error('布尔值请选择 true 或 false');
    return text === 'true';
  }
  return text;
}
export function clausesToSql(clauses, logic, fields) {
  if (!clauses.length) throw new Error('请添加至少一个条件');
  if (!['and', 'or'].includes(logic)) throw new Error('请选择 AND 或 OR');
  return clauses.map((clause, index) => {
    const field = fields.find(item => item.key === clause.field);
    if (!field) throw new Error('条件 ' + (index + 1) + '：请选择字段');
    const name = sqlField(field.ref), op = clause.operator;
    if (op === 'is_null' || op === 'not_null') return '(' + name + (op === 'is_null' ? ' IS NULL' : ' IS NOT NULL') + ')';
    if (op === 'in' || op === 'not_in') {
      let values;
      try { values = JSON.parse(clause.value); } catch { throw new Error('值列表需要 JSON 数组，例如 ["住宅区", "公园"]'); }
      if (!Array.isArray(values) || !values.length || values.some(value => !scalar(value) || typeof value === 'number' && !Number.isFinite(value))) throw new Error('值列表需要非空的文本、数值、布尔值或 null 数组');
      return '(' + name + (op === 'in' ? ' IN (' : ' NOT IN (') + values.map(sqlLiteral).join(', ') + '))';
    }
    const value = typedValue(clause.value, clause.type), literal = sqlLiteral(value);
    const symbols = {eq: '=', ne: '<>', gt: '>', gte: '>=', lt: '<', lte: '<='};
    if (own(symbols, op)) return '(' + name + ' ' + symbols[op] + ' ' + literal + ')';
    if (op === 'between') return '(' + name + ' BETWEEN ' + literal + ' AND ' + sqlLiteral(typedValue(clause.upper, clause.type)) + ')';
    if (['contains', 'starts', 'ends', 'like'].includes(op)) {
      if (clause.type !== 'text') throw new Error('文字匹配需要文本值');
      if (op === 'like') return '(' + name + ' LIKE ' + literal + ')';
      const escaped = value.replaceAll('!', '!!').replaceAll('%', '!%').replaceAll('_', '!_');
      return '(' + name + ' LIKE ' + sqlLiteral((op !== 'starts' ? '%' : '') + escaped + (op !== 'ends' ? '%' : '')) + " ESCAPE '!')";
    }
    throw new Error('不支持的条件运算符');
  }).join(logic === 'and' ? ' AND ' : ' OR ');
}

function tokenize(sql) {
  const tokens = []; let pos = 0;
  while (pos < sql.length) {
    const rest = sql.slice(pos), space = /^\s+/.exec(rest);
    if (space) { pos += space[0].length; continue; }
    const quoted = /^'(?:[^']|'')*'/.exec(rest) || /^"(?:[^"]|"")*"/.exec(rest);
    if (quoted) {
      const text = quoted[0]; tokens.push({kind: text[0] === "'" ? 'value' : 'field', value: text.slice(1, -1).replaceAll(text[0] + text[0], text[0])}); pos += text.length; continue;
    }
    const number = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(rest);
    if (number) { const value = Number(number[0]); if (!Number.isFinite(value)) throw new Error('数值超出范围'); tokens.push({kind: 'value', value}); pos += number[0].length; continue; }
    const id = /^(?:@id\b|[\p{L}_][\p{L}\p{N}_$]*)/iu.exec(rest);
    if (id) { const word = id[0], upper = word.toUpperCase(); tokens.push(upper === 'NULL' || upper === 'TRUE' || upper === 'FALSE' ? {kind: 'value', value: upper === 'NULL' ? null : upper === 'TRUE'} : {kind: 'word', value: word, upper}); pos += word.length; continue; }
    const symbol = /^(?:<>|!=|<=|>=|[=<>(),])/.exec(rest);
    if (symbol) { tokens.push({kind: 'symbol', value: symbol[0]}); pos += symbol[0].length; continue; }
    throw new Error('无法识别的 SQL，位置 ' + (pos + 1) + '。文本请用单引号，字段请用双引号');
  }
  return tokens;
}
export function parseAttributeSql(sql, fields) {
  if (!sql.trim()) throw new Error('请输入选择表达式');
  if (sql.length > 16000) throw new Error('表达式最多 16000 个字符');
  const tokens = tokenize(sql); let cursor = 0, depth = 0;
  if (tokens.length > 512) throw new Error('表达式过长，请减少条件数量（最多 512 个 SQL 词元）');
  const at = value => tokens[cursor]?.upper === value || tokens[cursor]?.value === value;
  const take = value => { if (!at(value)) return false; cursor++; return true; };
  const expect = value => { if (!take(value)) throw new Error('此处需要 ' + value); };
  const literal = () => { const token = tokens[cursor++]; if (token?.kind !== 'value') throw new Error('此处需要文本、数值、布尔值或 NULL'); return token.value; };
  function primary() {
    if (++depth > 32) throw new Error('表达式括号或 NOT 嵌套最多 32 层');
    let node;
    if (take('NOT')) node = {op: 'not', child: primary()};
    else if (take('(')) { node = or(); expect(')'); }
    else {
      const token = tokens[cursor++];
      if (!token || !['field', 'word'].includes(token.kind)) throw new Error('此处需要字段名');
      const field = fields.find(item => token.kind === 'word' && token.upper === '@ID' ? item.ref.kind === 'id' : item.ref.kind === 'property' && item.ref.name === token.value);
      if (!field) throw new Error('未知字段：' + token.value);
      if (take('IS')) { const negative = take('NOT'); if (literal() !== null) throw new Error('IS 仅支持 NULL / NOT NULL'); node = {op: negative ? 'not_null' : 'is_null', field: field.ref}; }
      else {
        const negative = take('NOT');
        if (take('IN')) { expect('('); const values = [literal()]; while (take(',')) values.push(literal()); expect(')'); node = {op: 'in', field: field.ref, values}; }
        else if (take('BETWEEN')) { const lower = literal(); expect('AND'); node = {op: 'between', field: field.ref, lower, upper: literal()}; }
        else if (take('LIKE')) {
          const pattern = literal(); if (typeof pattern !== 'string') throw new Error('LIKE 需要文本模式');
          let escape = null;
          if (take('ESCAPE')) { escape = literal(); if (typeof escape !== 'string' || [...escape].length !== 1) throw new Error('ESCAPE 需要一个字符'); }
          node = {op: 'like', field: field.ref, pattern: likePattern(pattern, escape)};
        } else {
          if (negative) throw new Error('字段后的 NOT 仅支持 IN / BETWEEN / LIKE');
          const operator = tokens[cursor++]?.value;
          if (!['=', '<>', '!=', '>', '>=', '<', '<='].includes(operator)) throw new Error('需要比较符、IN、BETWEEN、LIKE 或 IS NULL');
          node = {op: operator, field: field.ref, value: literal()};
        }
        if (negative) node = {op: 'not', child: node};
      }
    }
    depth--; return node;
  }
  function and() { let node = primary(); while (take('AND')) node = {op: 'and', left: node, right: primary()}; return node; }
  function or() { let node = and(); while (take('OR')) node = {op: 'or', left: node, right: and()}; return node; }
  const node = or(); if (cursor !== tokens.length) throw new Error('表达式末尾存在多余内容'); return node;
}
function likePattern(pattern, escape) {
  const tokens = []; let escaped = false;
  for (const character of pattern) {
    if (!escaped && character === escape) { escaped = true; continue; }
    const token = !escaped && character === '%' ? {kind: 'many'} : !escaped && character === '_' ? {kind: 'one'} : {kind: 'literal', value: character};
    if (token.kind !== 'many' || tokens.at(-1)?.kind !== 'many') tokens.push(token);
    escaped = false;
  }
  if (escaped) throw new Error('LIKE 模式不能以转义字符结束');
  return tokens;
}
function matchLike(value, pattern) {
  const characters = [...value]; let input = 0, cursor = 0, wildcard = -1, checkpoint = 0;
  while (input < characters.length) {
    const token = pattern[cursor];
    if (token?.kind === 'one' || token?.kind === 'literal' && token.value === characters[input]) { input++; cursor++; }
    else if (token?.kind === 'many') { wildcard = cursor++; checkpoint = input; }
    else if (wildcard >= 0) { cursor = wildcard + 1; input = ++checkpoint; }
    else return false;
  }
  while (pattern[cursor]?.kind === 'many') cursor++;
  return cursor === pattern.length;
}
function compare(left, right, operator) {
  if (left == null || right == null) return null;
  if (operator === '=') return scalar(left) && left === right;
  if (operator === '<>' || operator === '!=') return scalar(left) && left !== right;
  if (typeof left !== typeof right || !['string', 'number'].includes(typeof left)) return false;
  return operator === '>' ? left > right : operator === '>=' ? left >= right : operator === '<' ? left < right : left <= right;
}
const sqlAnd = (a, b) => a === false || b === false ? false : a == null || b == null ? null : true;
const sqlOr = (a, b) => a === true || b === true ? true : a == null || b == null ? null : false;
function evaluate(node, feature) {
  if (node.op === 'not') { const value = evaluate(node.child, feature); return value == null ? null : !value; }
  if (node.op === 'and' || node.op === 'or') return (node.op === 'and' ? sqlAnd : sqlOr)(evaluate(node.left, feature), evaluate(node.right, feature));
  const value = fieldValue(feature, node.field);
  if (node.op === 'is_null') return value == null;
  if (node.op === 'not_null') return value != null;
  if (node.op === 'like') return value == null ? null : typeof value === 'string' && matchLike(value, node.pattern);
  if (node.op === 'between') return sqlAnd(compare(value, node.lower, '>='), compare(value, node.upper, '<='));
  if (node.op === 'in') return node.values.reduce((result, candidate) => sqlOr(result, compare(value, candidate, '=')), false);
  return compare(value, node.value, node.op);
}
export function queryAttributeIndices(collection, expression, {invert = false} = {}) {
  const fields = queryFields(collection), node = parseAttributeSql(expression, fields), result = [];
  for (const [index, feature] of (collection?.features || []).entries()) if ((evaluate(node, feature) === true) !== invert) result.push(index);
  return result;
}
export function applySelectionMethod(current, matches, count, method) {
  if (!selectionMethods.some(([value]) => value === method)) throw new Error('未知选择方式');
  const old = new Set(current.filter(index => Number.isInteger(index) && index >= 0 && index < count));
  const found = new Set(matches.filter(index => Number.isInteger(index) && index >= 0 && index < count));
  if (method === 'clear') return [];
  if (method === 'switch') return Array.from({length: count}, (_, index) => index).filter(index => !old.has(index));
  if (method === 'new') return [...found];
  if (method === 'add') return [...new Set([...old, ...found])];
  return [...old].filter(index => method === 'remove' ? !found.has(index) : found.has(index));
}

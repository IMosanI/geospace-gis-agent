// Connection entry is human-only. No credential is written to project/task state.
export function connectionPayload(values) {
  const port=Number(values.port);
  if (!Number.isInteger(port)||port<1024||port>65535) throw new Error('端口请输入 1024–65535 的整数');
  for (const key of ['name','host','dbname','user']) if (typeof values[key]!=='string'||!values[key].trim()) throw new Error('请填写连接名称、主机、数据库和用户名');
  if (!['disable','require','verify-full'].includes(values.sslmode)) throw new Error('请选择 SSL 模式');
  if (typeof values.password!=='string'||values.password.length>1024) throw new Error('密码长度超出范围');
  return {name:values.name.trim(),host:values.host.trim(),port,dbname:values.dbname.trim(),user:values.user.trim(),password:values.password,sslmode:values.sslmode};
}
export function databaseTask(tool,connection,values) {
  if (!connection?.id||!connection.connected) throw new Error('请先连接数据库');
  const input={connection:{kind:'connection',id:connection.id}};
  if (tool==='db.query') {
    if (!values.sql?.trim()) throw new Error('请填写 SELECT 查询');
    const limit=Number(values.queryLimit);if (!Number.isInteger(limit)||limit<1||limit>1000) throw new Error('查询行数请输入 1–1000');
    return {...input,sql:values.sql.trim(),limit};
  }
  if (tool!=='db.export') throw new Error('未支持的数据库操作');
  if (!values.table?.table_name||!values.table?.schema_name) throw new Error('请选择空间表');
  const limit=Number(values.exportLimit);if (!Number.isInteger(limit)||limit<1||limit>10000) throw new Error('导入要素数请输入 1–10000');
  const source=values.sourceCrs?.trim();if (!values.table.srid&&!source) throw new Error('空间表 SRID 未知，请填写原始坐标系');if (source&&!/^EPSG:[0-9]{4,6}$/.test(source)) throw new Error('坐标系请输入 EPSG:编号');
  return {...input,schema_name:values.table.schema_name,table:values.table.table_name,where:values.where?.trim()||'',limit,...(source?{source_crs:source}:{})};
}

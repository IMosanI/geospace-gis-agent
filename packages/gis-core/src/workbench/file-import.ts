export async function fileEnvelope(file: File, signal: AbortSignal) {
  const csv = /[.]csv$/i.test(file.name);
  const maximum = csv ? (24*1024*1024-64*1024)*3/4 : 16*1024*1024;
  if (file.size > maximum) throw new Error(csv?'CSV 最大约 18 MiB；请拆分后导入。':'此导入支持 16 MiB；请裁剪/分块后导入。');
  const content_base64 = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    const stop = () => reader.abort(); signal.addEventListener('abort', stop, { once: true });
    const done = () => signal.removeEventListener('abort', stop);
    reader.onload = () => { done(); resolve(String(reader.result).split(',')[1]); };
    reader.onerror = () => { done(); reject(new Error('文件读取失败')); };
    reader.onabort = () => { done(); reject(new Error('文件读取已取消')); };
    if (signal.aborted) { done(); reject(new Error('文件读取已取消')); } else reader.readAsDataURL(file);
  });
  return { filename: file.name, content_base64 };
}
export async function importEnvelope(files: File[], signal: AbortSignal) {
  if (!files.length) throw new Error('请选择 GIS 文件');
  const isComponent = (file: File) => /[.](shp|shx|dbf|prj|cpg|qix|sbn|sbx|qpj)$/i.test(file.name);
  if (files.some(isComponent)) {
    if (!files.every(isComponent)) throw new Error('Shapefile 配套文件不能与其他数据混合选择');
    if (files.length > 16 || files.reduce((sum, f) => sum + f.size, 0) > 16 * 1024 * 1024) throw new Error('Shapefile 配套文件合计不得超过 16 MiB 或 16 个文件');
    const shp = files.filter(f => /[.]shp$/i.test(f.name));
    if (shp.length !== 1) throw new Error('请选择一个 SHP 及其同名配套文件');
    const stem = shp[0].name.replace(/[.][^.]+$/, '').toLowerCase();
    const names = new Set<string>();
    for (const file of files) {
      if (file.name.replace(/[.][^.]+$/, '').toLowerCase() !== stem) throw new Error('所有配套文件必须与 SHP 同名');
      const key = file.name.toLowerCase();
      if (names.has(key)) throw new Error('Shapefile 配套文件重复');
      names.add(key);
    }
    const missing = ['shx', 'dbf'].filter(ext => !names.has(stem + '.' + ext));
    if (missing.length) throw new Error('Shapefile 缺少同名配套文件：' + missing.join('、'));
    const components = [];
    for (const file of files) components.push(await fileEnvelope(file, signal));
    return { filename: shp[0].name.replace(/[.]shp$/i, '.zip'), components };
  }
  if (files.length !== 1) throw new Error('一次请选择一个 GIS 文件，或一个 Shapefile 的全部配套文件');
  return fileEnvelope(files[0], signal);
}


export type ImportRequest = (method: string, path: string, body?: unknown, signal?: AbortSignal) => Promise<any>;
export async function uploadTiff(file: File, signal: AbortSignal, request: ImportRequest, progress: (percent: number) => void) {
  if (file.size > 1024 * 1024 * 1024) throw new Error('TIFF 最大支持 1 GiB；请裁剪或分块后导入。');
  if (file.size < 8) throw new Error('TIFF 文件为空或不完整。');
  // Keep start alive long enough to receive the cancellation handle even if the
  // dialog closes while the server is creating its staging session.
  const session = await request('POST', '/v1/files/uploads', { filename: file.name, size: file.size });
  try {
    if (signal.aborted) throw new Error('文件读取已取消');
    const chunkSize = Math.min(session.chunk_size, 4 * 1024 * 1024);
    if (!Number.isInteger(chunkSize) || chunkSize < 1) throw new Error('上传分片大小无效');
    for (let offset = 0; offset < file.size;) {
      const end = Math.min(offset + chunkSize, file.size);
      const part = new File([file.slice(offset, end)], file.name);
      const envelope = await fileEnvelope(part, signal);
      const reply = await request('POST', '/v1/files/uploads/' + session.id + '/chunks', { offset, content_base64: envelope.content_base64 }, signal);
      if (reply.offset !== end) throw new Error('上传偏移不一致，请重新选择文件');
      offset = end;
      progress(Math.round(offset / file.size * 100));
    }
    const info = await request('POST', '/v1/files/uploads/' + session.id + '/inspect', {}, signal);
    return { uploadId: session.id as string, info };
  } catch (error) {
    try { await request('DELETE', '/v1/files/uploads/' + session.id); } catch { /* Server staging also expires after 24 hours. */ }
    throw error;
  }
}

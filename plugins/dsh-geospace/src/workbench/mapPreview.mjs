export function mapPreviewInfo(artifact) {
  const metadata = artifact.metadata || {};
  const text = value => typeof value === 'string' && value ? value : '未记录';
  return {
    title: typeof artifact.title === 'string' && artifact.title ? artifact.title : 'GIS 地图',
    format: text(artifact.format),
    project: text(metadata.project_name || artifact.project_id || metadata.project_id || metadata.context?.project_id),
    projection: text(artifact.projection || metadata.projection),
  };
}

export function mapPreviewPath(artifactId, artifact) {
  if (artifact?.type !== 'MapLayout') throw new Error('此产物不是地图，无法显示地图预览');
  if (!artifact.preview_url) throw new Error('此地图未生成 PNG 预览，可下载主文件查看');
  if (artifact.preview_url !== '/v1/artifacts/' + artifactId + '/assets/map.png') throw new Error('地图预览地址不属于当前产物');
  return artifact.preview_url;
}

export function mapPreviewBytes(reply) {
  if (reply?.encoding !== 'base64' || reply.media_type?.split(';')[0] !== 'image/png' || typeof reply.data !== 'string') throw new Error('地图预览响应不是 PNG 图像');
  let bytes;
  try { bytes = Uint8Array.from(atob(reply.data), character => character.charCodeAt(0)); }
  catch { throw new Error('地图预览图像数据无法解码'); }
  if ([137, 80, 78, 71, 13, 10, 26, 10].some((value, index) => bytes[index] !== value)) throw new Error('地图预览图像数据不是有效 PNG');
  return bytes;
}

export async function readMapPreview(artifactId, request, signal, onArtifact = () => {}) {
  const artifact = await request('GET', '/v1/artifacts/' + artifactId, undefined, signal);
  if (signal.aborted) return null;
  if (artifact?.type !== 'MapLayout') throw new Error('此产物不是地图，无法显示地图预览');
  onArtifact(artifact);
  const reply = await request('GET', mapPreviewPath(artifactId, artifact), undefined, signal);
  if (signal.aborted) return null;
  return { artifact, bytes: mapPreviewBytes(reply) };
}

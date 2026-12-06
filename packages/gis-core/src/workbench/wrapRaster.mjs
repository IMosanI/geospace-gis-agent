import ImageCanvasSource from 'ol/source/ImageCanvas.js';

/** Visible copies of an image extent, in the view projection's coordinate units.
 * Use a raster reprojected into that projection before applying these offsets.
 * Native source offsets cannot be substituted for target offsets during reprojection.
 */
export function rasterWorldCopies(viewExtent, imageExtent, projection, maxCopies = 9) {
  const valid = extent => Array.isArray(extent) && extent.length === 4 && extent.every(Number.isFinite) && extent[2] > extent[0] && extent[3] > extent[1];
  if (!valid(viewExtent) || !valid(imageExtent)) return [];
  if (viewExtent[3] < imageExtent[1] || viewExtent[1] > imageExtent[3]) return [];
  const world = projection?.getExtent?.();
  const width = world && world[2] - world[0];
  if (!projection?.canWrapX?.() || !Number.isFinite(width) || width <= 0) {
    return viewExtent[2] >= imageExtent[0] && viewExtent[0] <= imageExtent[2] ? [{world: 0, offset: 0, extent: imageExtent.slice()}] : [];
  }
  let first = Math.ceil((viewExtent[0] - imageExtent[2]) / width);
  let last = Math.floor((viewExtent[2] - imageExtent[0]) / width);
  if (!Number.isSafeInteger(first) || !Number.isSafeInteger(last) || first > last) return [];
  const limit = Number.isFinite(maxCopies) ? Math.max(1, Math.min(64, Math.floor(maxCopies))) : 9;
  if (last - first + 1 > limit) {
    const nearest = Math.round(((viewExtent[0] + viewExtent[2]) / 2 - (imageExtent[0] + imageExtent[2]) / 2) / width);
    first = Math.max(first, Math.min(last - limit + 1, nearest - Math.floor((limit - 1) / 2)));
    last = first + limit - 1;
  }
  return Array.from({length: last - first + 1}, (_, index) => {
    const world = first + index, offset = world * width;
    return {world, offset, extent: [imageExtent[0] + offset, imageExtent[1], imageExtent[2] + offset, imageExtent[3]]};
  });
}

export function createWrappedRasterSource(image, extent, projection) {
  return new ImageCanvasSource({
    projection,
    // OL reuses the last image throughout a gesture. Include its default pan margin.
    ratio: 1.5,
    canvasFunction(viewExtent, resolution, pixelRatio, size) {
      const canvas = document.createElement('canvas');
      canvas.width = size[0];
      canvas.height = size[1];
      const ctx = canvas.getContext('2d');
      const scale = pixelRatio / resolution;
      for (const copy of rasterWorldCopies(viewExtent, extent, projection)) {
        const [west,south,east,north] = copy.extent;
        ctx.drawImage(image,(west-viewExtent[0])*scale,(viewExtent[3]-north)*scale,(east-west)*scale,(north-south)*scale);
      }
      return canvas;
    },
  });
}

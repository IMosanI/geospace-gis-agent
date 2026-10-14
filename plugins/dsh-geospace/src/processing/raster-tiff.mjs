import { writeArrayBuffer } from 'geotiff';
const MAX_PIXELS = 262144;
const MAX_BYTES = 2 * 1024 * 1024;
/** Encode a trusted processing result as a bounded single-band Float32 GeoTIFF. */
export function encodeRasterTiff(result) {
  const { width, height, values, grid, metadata = {} } = result ?? {};
  if (!Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0
      || width > 65535 || height > 65535 || width * height > MAX_PIXELS) throw new TypeError('Invalid raster dimensions');
  if (!(values instanceof Float32Array) || values.length !== width * height
      || values.some(v => !Number.isFinite(v) && !Number.isNaN(v))) throw new TypeError('Expected finite-or-NaN Float32 pixels');
  if (!grid || !Number.isInteger(grid.epsg) || grid.epsg < 1 || grid.epsg > 65535
      || grid.crs !== 'EPSG:' + grid.epsg || typeof grid.projected !== 'boolean') throw new TypeError('Invalid trusted EPSG grid');
  const t = grid.transform;
  if (!Array.isArray(t) || t.length !== 6 || !t.every(Number.isFinite) || t[0] <= 0 || t[4] >= 0
      || t[1] !== 0 || t[3] !== 0 || !Number.isFinite(t[2] + t[0] * width)
      || !Number.isFinite(t[5] + t[4] * height)) throw new TypeError('Expected finite north-up affine');
  const unit = metadata.output_unit;
  if (unit !== undefined && unit !== 'mm' && unit !== 'mm/year') throw new TypeError('Unsupported output unit');
  const xml = '<GDALMetadata><Item name="SCALE" sample="0" role="scale">1</Item>'
    + '<Item name="OFFSET" sample="0" role="offset">0</Item>'
    + (unit ? '<Item name="UNITTYPE" sample="0" role="unittype">' + unit + '</Item>' : '') + '</GDALMetadata>';
  const tags = {
    width, height, BitsPerSample: [32], SampleFormat: [3], SamplesPerPixel: [1],
    PhotometricInterpretation: 1, Compression: 1, PlanarConfiguration: 1,
    ModelPixelScale: [t[0], -t[4], 0], ModelTiepoint: [0, 0, 0, t[2], t[5], 0],
    GTModelTypeGeoKey: grid.projected ? 1 : 2, GTRasterTypeGeoKey: 1,
    [grid.projected ? 'ProjectedCSTypeGeoKey' : 'GeographicTypeGeoKey']: grid.epsg,
    GDAL_NODATA: 'nan', ImageDescription: 'GeoSpace raster processing',
    // 3.0.5 lacks GDAL_METADATA's ASCII writer type. Encode fixed XML via
    // supported Artist ASCII, then rename only that IFD entry to GDAL_METADATA.
    Artist: xml,
  };
  const bytes = new Uint8Array(writeArrayBuffer(values, tags));
  if (bytes.byteLength > MAX_BYTES) throw new RangeError('GeoTIFF exceeds 2 MiB');
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const le = view.getUint16(0) === 0x4949;
  const ifd = view.getUint32(4, le);
  let replaced = false;
  for (let i = 0, count = view.getUint16(ifd, le); i < count; i++) {
    const offset = ifd + 2 + i * 12;
    if (view.getUint16(offset, le) === 315) { view.setUint16(offset, 42112, le); replaced = true; }
  }
  if (!replaced) throw new Error('GeoTIFF metadata encoding failed');
  // TIFF requires entries in ascending tag order; offsets remain unchanged.
  const count = view.getUint16(ifd, le);
  const entries = Array.from({ length: count }, (_, i) => bytes.slice(ifd + 2 + i * 12, ifd + 14 + i * 12))
    .filter(entry => {
      const tag = new DataView(entry.buffer);
      // GeoTIFF.js emits a zero-length ExtraSamples entry for a single band.
      // Remove the empty optional tag; pixel/metadata offsets stay unchanged.
      return !(tag.getUint16(0, le) === 338 && tag.getUint32(4, le) === 0);
    });
  entries.sort((a, b) => new DataView(a.buffer).getUint16(0, le) - new DataView(b.buffer).getUint16(0, le));
  view.setUint16(ifd, entries.length, le);
  entries.forEach((entry, i) => bytes.set(entry, ifd + 2 + i * 12));
  view.setUint32(ifd + 2 + entries.length * 12, 0, le);
  return bytes;
}

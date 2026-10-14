import {executeRaster} from './raster.mjs';
import {encodeRasterTiff} from './raster-tiff.mjs';
self.onmessage=({data})=>{
  try{const result=executeRaster(data);result.tiff=encodeRasterTiff(result);self.postMessage({result},[result.values.buffer,result.tiff.buffer]);}
  catch(error){self.postMessage({error:error instanceof Error?error.message:'浏览器栅格计算失败'});}
};

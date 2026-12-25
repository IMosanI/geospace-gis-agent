// An ephemeral capability for exactly one project and active planar canvas.
// It never exposes the Project, a layer, IDs or geometry to a transport.
export type LinkExtent = [number,number,number,number];
export type MapLinkSample = {kind:'viewport'|'selection';view:{crs:'OGC:CRS84';extent:LinkExtent};selection_count?:number};
export type MapLinkCanvas = {
  sample:(kind:MapLinkSample['kind'])=>MapLinkSample;
  follow:(bbox:LinkExtent)=>void;
  restore:()=>void;
  watch:(listener:()=>void)=>()=>void;
  following:()=>boolean;
};
let nextPort = 0;
export class MapLinkPort {
  readonly key = ++nextPort;
  canvas:MapLinkCanvas|null = null;
  private listeners = new Set<()=>void>();
  subscribe(fn:()=>void) { this.listeners.add(fn); return ()=>{this.listeners.delete(fn);}; }
  bind(canvas:MapLinkCanvas) {
    this.canvas?.restore(); this.canvas=canvas;
    this.listeners.forEach(fn=>fn());
    return ()=>{if(this.canvas===canvas){canvas.restore(); this.canvas=null; this.listeners.forEach(fn=>fn());}};
  }
}

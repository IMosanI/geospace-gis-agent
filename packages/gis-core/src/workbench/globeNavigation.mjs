import {NavigationControl} from 'maplibre-gl';

const svg = content => '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+content+'</svg>';
const icons = {
  'zoom-in': svg('<path d="M12 5v14M5 12h14"/>'),
  'zoom-out': svg('<path d="M5 12h14"/>'),
  compass: svg('<path d="m12 3-5 9h10Z" fill="currentColor" stroke="none"/><path d="m12 21-5-7h10Z" fill="currentColor" opacity=".4" stroke="none"/>'),
  globe: svg('<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>'),
};

// Extend the public control lifecycle so all view actions share the zoom group.
export class GlobeNavigationControl extends NavigationControl {
  constructor() { super({visualizePitch:true}); }
  onAdd(map) {
    const group=super.onAdd(map);
    group.classList.add('gs-globe-navigation');
    group.setAttribute('role','group');
    group.setAttribute('aria-label','三维地图导航');
    group.title='三维地球 · WGS84；右键拖动地图可旋转 / 倾斜';
    for(const [name,label] of [['zoom-in','放大'],['zoom-out','缩小'],['compass','正北俯视']]) {
      const button=group.querySelector('.maplibregl-ctrl-'+name);
      button.title=label+(name==='compass'?'；右键拖动地图可旋转 / 倾斜':'');
      button.setAttribute('aria-label',label);
      button.querySelector('.maplibregl-ctrl-icon').innerHTML=icons[name];
    }
    this.globeButton=document.createElement('button');
    this.globeButton.type='button';
    this.globeButton.className='gs-globe-home';
    this.globeButton.title='全球视图 · WGS84';
    this.globeButton.setAttribute('aria-label','全球视图');
    this.globeButton.innerHTML=icons.globe;
    this.globeButton.disabled=true;
    this.globeButton.onclick=()=>{
      const container=map.getContainer(),size=Math.min(container.clientWidth,container.clientHeight);
      map.flyTo({zoom:Math.max(-1,Math.min(3,Math.log2(Math.max(80,size-60)/(512/Math.PI)))),bearing:0,pitch:0});
    };
    group.appendChild(this.globeButton);
    return group;
  }
  setReady(ready) { this.globeButton.disabled=!ready; }
  onRemove() {
    this.globeButton.onclick=null;
    super.onRemove();
  }
}

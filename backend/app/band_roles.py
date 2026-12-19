"""Resolve spectral roles to one-based file positions, never to sensor band numbers."""
import base64
import re

import numpy as np

SENSORS = {
    'Sentinel-2': {2:'blue', 3:'green', 4:'red', 8:'nir', 11:'swir1', 12:'swir2'},
    'Landsat 8/9': {2:'blue', 3:'green', 4:'red', 5:'nir', 6:'swir1', 7:'swir2'},
    'Landsat 5/7': {1:'blue', 2:'green', 3:'red', 4:'nir', 5:'swir1', 7:'swir2'},
    'GF-1/2': {1:'blue', 2:'green', 3:'red', 4:'nir'},
}
PATTERNS = {
    'mask': r'qa\w*|scl|cloud|mask|alpha|质量|掩膜|透明',
    'rededge': r'red\s*edge\d*|红边',
    'swir2': r'swir\s*2|短波红外\s*2',
    'swir1': r'swir\s*1?|短波红外',
    'thermal': r'thermal|tir|热红外',
    'nir': r'nir|near\s*infrared|近红外',
    'red': r'red|红光|红波段',
    'green': r'green|绿光|绿波段',
    'blue': r'blue|蓝光|蓝波段',
}


def spectral_info(ds, filename='', thumbnails=False):
    names = []
    numbers = {}
    roles = {}
    tags = ds.tags()
    masked = []
    for i, name in enumerate(ds.descriptions, 1):
        meta = ds.tags(i)
        common = meta.get('common_name') or meta.get('COMMON_NAME')
        name = (name or meta.get('BANDNAME') or common or f'Band {i}')[:128]
        names.append(name)
        token = re.sub(r'[_\-]+', ' ', common or name).lower()
        match = re.search(r'\bb(?:and\s*)?0?(\d{1,2})\b', token)
        if match and (ds.descriptions[i-1] or meta.get('BANDNAME')):
            numbers[i] = int(match[1])
        for role, pattern in PATTERNS.items():
            if re.search(r'(?<![a-z0-9])(?:'+pattern+r')(?![a-z0-9])', token):
                roles[i] = role
                break
        color = ds.colorinterp[i-1].name
        if color in ('red','green','blue','alpha','palette'):
            roles[i] = color
        if roles.get(i) in ('mask','alpha'):
            masked.append(i)
    hint = ' '.join([filename or '', *names, *(tags.get(k,'') for k in ('SPACECRAFT_ID','SATELLITE','PLATFORM','platform'))])
    sensor = next((s for s, pattern in zip(SENSORS, (
        r'sentinel[ _-]?2|\bS2[ABCD](?:_|\b)', r'landsat[ _-]?[89]|LC0[89]',
        r'landsat[ _-]?[57]|L[ET]0[57]', r'GF[ _-]?[12]|高分[一二12]')) if re.search(pattern,hint,re.I)), None)
    if not sensor and {2,3,4,8} == set(numbers.values()) and len(numbers)==4 and all(re.search(r'(?i)\bB0?\d',n) for n in names):
        sensor = 'Sentinel-2'
    def mapping(template):
        assigned = {i: template[n] for i,n in numbers.items() if n in template}
        assigned.update(roles)
        return {v:k for k,v in assigned.items() if list(assigned.values()).count(v)==1}
    inferred = mapping(SENSORS.get(sensor, {}))
    explicit = {ds.colorinterp[i-1].name:i for i in ds.indexes if ds.colorinterp[i-1].name in ('red','green','blue')}
    inferred.update(explicit)
    available = [i for i in ds.indexes if roles.get(i) not in ('alpha','mask','palette','rededge')]
    colors = [inferred.get(role) for role in ('red','green','blue')]
    recognized = all(colors)
    if not recognized:
        colors = available[:3] if len(available)>=3 else []
    result = dict(sensor=sensor, mask_indices=masked, roles=inferred, names=names, rgb=colors, recognized=recognized,
                  templates={s:mapping(t) for s,t in SENSORS.items()} if numbers else {},
                  available=available, warning='未能唯一识别真彩色，请检查通道。' if not recognized and ds.count>=3 else None)
    result['basis'] = '颜色标签' if len(explicit)==3 else '波段名称或传感器编号' if recognized else '可用波段顺序'
    if thumbnails:
        h,w = max(1,round(ds.height*112/max(ds.shape))),max(1,round(ds.width*112/max(ds.shape)))
        result['samples'] = []
        result['shape'] = [h,w]
        for i in ds.indexes:
            raw = ds.read(i, out_shape=(h,w), masked=True).astype('float64')
            data = raw.filled(np.nan)*ds.scales[i-1]+ds.offsets[i-1]
            valid = np.isfinite(data)
            lo,hi = np.percentile(data[valid], [2,98]) if valid.any() else (0,1)
            sample = np.zeros((h,w), dtype='uint8')
            sample[valid] = 1+np.clip((data[valid]-lo)/max(hi-lo,1e-12)*254,0,254)
            result['samples'].append(base64.b64encode(sample).decode())
    return result

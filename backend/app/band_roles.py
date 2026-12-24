"""Resolve spectral roles to one-based file positions, never to sensor band numbers."""
import base64
from pathlib import PurePath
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
    'swir2': r'swir\s*(?:22|2)|短波红外\s*2',
    'swir1': r'swir\s*(?:16|1)?|短波红外',
    'thermal': r'thermal|tir|热红外',
    'nir': r'nir(?:08)?|near\s*infrared|近红外',
    'red': r'red|红光|红波段',
    'green': r'green|绿光|绿波段',
    'blue': r'blue|蓝光|蓝波段',
}


def role_from_name(name, sensor=None):
    """Use explicit role names or sensor band codes, never unnamed positions."""
    token = re.sub(r'[_\-]+', ' ', name or '').strip().lower()
    for role, pattern in PATTERNS.items():
        if re.search(r'(?<![a-z0-9])(?:'+pattern+r')(?![a-z0-9])', token):
            return role
    match = re.fullmatch(r'b0?(\d{1,2})', token)
    return SENSORS.get(sensor, {}).get(int(match[1])) if match else None


RGB_ROLES = ('red', 'green', 'blue')
_CATEGORICAL_LABEL = re.compile(
    r'(?<![a-z0-9])(?:qa(?:\d+|\s*(?:pixel|radsat|aerosol|band|flags?))?|bqa|fmask|scl|'
    r'categorical|class(?:es|ification)?|land\s*cover|cloud\s*mask|mask|alpha|质量|分类|掩膜|透明|土地利用)'
    r'(?![a-z0-9])'
)
_CATEGORICAL_TAGS = ('common_name', 'bandname', 'band_name', 'long_name', 'role', 'roles')


def categorical_label(value):
    return bool(_CATEGORICAL_LABEL.search(re.sub(r'[_-]+', ' ', value or '').lower()))


def categorical_tags(tags):
    return any(categorical_label(value) for key, value in tags.items() if key.lower() in _CATEGORICAL_TAGS)


def categorical_band_role(descriptor, band, *, count=None, band_name=None):
    """Use identical discrete-band rules for a live grid and a preflight descriptor."""
    role = getattr(descriptor, 'role', None)
    if role in ('mask', 'classification'):
        return role
    count = descriptor.count if count is None else count
    name = descriptor.bands[band - 1].name if band_name is None else band_name
    spectral = descriptor.provenance.get('spectral') or {}
    if band in spectral.get('mask_indices', ()):
        return 'classification'
    if count == 1 and spectral.get('continuous_semantics') == 'interpolated_binary_fraction':
        # A verified explicitly continuousized float mask is no longer a class raster.
        # Explicit class role and band tags always outrank this weaker hint.
        return None
    if (categorical_label(name) or (count == 1 and categorical_label(descriptor.name))):
        return 'classification'
    return None


def rgb_label_conflicts(ds):
    labels = [color.name for color in ds.colorinterp]
    return {role for role in RGB_ROLES if labels.count(role) > 1}


def spectral_info(ds, filename='', thumbnails=False):
    names = []
    numbers = {}
    roles = {}
    tags = ds.tags()
    continuous = (ds.count == 1 and ds.dtypes[0] in ('float32', 'float64')
                  and ds.descriptions[0] == 'Interpolated binary proportion (continuous)'
                  and tags.get('GEOSPACE_SEMANTICS') == 'interpolated_binary_fraction'
                  and tags.get('GEOSPACE_RESAMPLING') in ('bilinear', 'average')
                  and tags.get('GEOSPACE_SOURCE_ROLE') == 'binary_analytical_mask'
                  and tags.get('GEOSPACE_BAND_1_ROLE') != 'categorical'
                  and not categorical_tags(ds.tags(1))
                  and ds.colorinterp[0].name not in ('alpha', 'palette')
                  and ds.scales[0] == 1 and ds.offsets[0] == 0)
    # A filename identifies the role of a standalone asset, not of every band in a stack.
    standalone_mask = ds.count == 1 and not continuous and (
        categorical_label(PurePath((filename or '').replace(chr(92), '/')).stem) or categorical_tags(tags)
    )
    conflicts = rgb_label_conflicts(ds)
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
        explicit_role = role_from_name(token)
        if explicit_role:
            roles[i] = explicit_role
        color = ds.colorinterp[i-1].name
        if color in ('alpha', 'palette'):
            roles[i] = color
        elif (not continuous and (standalone_mask or roles.get(i) == 'mask' or categorical_label(name) or categorical_tags(meta)
              or tags.get(f'GEOSPACE_BAND_{i}_ROLE') == 'categorical')):
            # GDAL may assign default RGB labels to a stack that embeds a QA band.
            roles[i] = 'mask'
        elif color in RGB_ROLES:
            roles[i] = color
        if roles.get(i) in ('mask','alpha','palette'):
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
        return {v:k for k,v in assigned.items() if v not in conflicts and list(assigned.values()).count(v)==1}
    inferred = mapping(SENSORS.get(sensor, {}))
    explicit = {
        color.name: i for i, color in enumerate(ds.colorinterp, 1)
        if color.name in RGB_ROLES and color.name not in conflicts and i not in masked
    }
    inferred.update(explicit)
    available = [i for i in ds.indexes if roles.get(i) not in ('alpha','mask','palette','rededge')]
    colors = [inferred.get(role) for role in RGB_ROLES]
    recognized = all(colors)
    if not recognized:
        colors = available[:3] if len(available)>=3 else []
    result = dict(sensor=sensor, mask_indices=masked, roles=inferred, names=names, rgb=colors, recognized=recognized,
                  templates={s:mapping(t) for s,t in SENSORS.items()} if numbers else {},
                  available=available, warning=(
                      '色彩标签重复，无法唯一识别真彩色，请手动检查通道。' if conflicts
                      else '未能唯一识别真彩色，请检查通道。' if not recognized and ds.count>=3 else None
                  ))
    if continuous:
        result['continuous_semantics'] = 'interpolated_binary_fraction'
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

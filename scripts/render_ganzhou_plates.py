"""Rebuild the Ganzhou paper set from an isolated validate_native_study.py run."""
import argparse
import base64
import json
from pathlib import Path

from app.cartography_engine.plates import Plate, produce
from app.store import Store
from app.workspace_store import WorkspaceStore


def render(root, output, formats):
    repo = WorkspaceStore(Store((root / 'gis-data/geospace.sqlite3').resolve()))
    pid = (root / 'pid').read_text().strip()
    ids = {layer.name: layer.id for layer in repo.get_project(pid).layers}
    output.mkdir(parents=True, exist_ok=True)
    years = ['2001','2011','2021']
    for name in ['series','locator','change','rank','flow','matrix','density','combined']:
        params = dict(kind=name, layers=[ids['RSEI_'+y] for y in years], labels=years, zones=ids['赣州18县区'])
        if name == 'combined':
            params.update(kind='series', companion='rank')
        if name in ['series','locator','combined']:
            params['limits'] = (.35,.95)
        if name == 'change':
            params['limits'] = (-.36,.36)
        for fmt in formats:
            result = produce(repo,pid,Plate(**params,fmt=fmt,dpi=600 if fmt=='tiff' else 300))
            (output/f'{name}.{fmt}').write_bytes(base64.b64decode(result.pop('image')))
            (output/f'{name}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('root',type=Path)
    cli.add_argument('output',type=Path)
    cli.add_argument('--formats',nargs='+',default=['png','pdf','svg','tiff'],choices=['png','pdf','svg','tiff'])
    args = cli.parse_args()
    render(args.root,args.output,args.formats)

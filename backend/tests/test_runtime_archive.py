import importlib.util
import json
from pathlib import Path
import zipfile


def test_separate_runtime_archive_preserves_paths_and_executable_mode(tmp_path):
    spec=importlib.util.spec_from_file_location('runtime_pack',Path(__file__).resolve().parents[2]/'scripts/pack_gis_runtime.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    root=tmp_path/'runtime';(root/'python/bin').mkdir(parents=True);(root/'backend/app').mkdir(parents=True)
    python=root/'python/bin/python3';python.write_text('fixture');python.chmod(0o755)
    (root/'backend/app/main.py').write_text('# fixture')
    (root/'manifest.json').write_text(json.dumps({'format':1,'platform':'linux-x64','python':'python/bin/python3','backend':'backend'}))
    receipt=module.pack_runtime(root,tmp_path/'release','test')
    with zipfile.ZipFile(tmp_path/'release'/receipt['filename']) as bundle:
        assert 'runtimes/linux-x64/manifest.json' in bundle.namelist()
        assert bundle.getinfo('runtimes/linux-x64/python/bin/python3').external_attr>>16 & 0o111
        assert not any('node_modules' in name for name in bundle.namelist())

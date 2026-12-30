"""QGIS probes must finish while the managed service's stdin stays open."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize('action', ['list', 'help'])
def test_probe_does_not_inherit_the_open_parent_control_pipe(action):
    probe = r'''
import json
from pathlib import Path
import subprocess
import sys
from app.providers import qgis

run = subprocess.run
def vendor(argv, **options):
    return run([sys.executable, '-c', 'import json,sys; print(json.dumps({"received":sys.stdin.read()}))'], **options)
qgis.subprocess.run = vendor
qgis.executable = lambda: Path(sys.executable)
print(json.dumps(qgis.invoke(sys.argv[1], 'native:buffer' if sys.argv[1] == 'help' else None, timeout=3)))
'''
    backend = Path(__file__).resolve().parents[1]
    with subprocess.Popen([sys.executable, '-c', probe, action], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env={**os.environ, 'PYTHONPATH': str(backend)}) as process:
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            pytest.fail('QGIS probe waited for the still-open service control pipe')
        # Leave the parent's write end open until the vendor has already exited.
        assert process.returncode == 0, process.stderr.read().decode()
        assert json.loads(process.stdout.read()) == {'received': ''}


@pytest.mark.parametrize('tail,accepted', [
    ('', True), ('\n', True), ('{"log_history":[]}', True),
    ('\n{"log_history":[{"text":"sensitive local message"}]}\n', True),
    ('{"log_history":{}}', False), ('{"log_history":[],"results":{}}', False),
    ('{"log_history":[]}{}', False), ('{"results":{}}', False), ('debug output', False),
])
def test_qgis_json_only_allows_a_single_log_history_trailer(tail, accepted, monkeypatch):
    from app.providers import qgis
    from app.registry import ToolError
    response = {'results': {'OUTPUT': 'a { brace } in a path'}}
    stdout = '  '+json.dumps(response)+tail
    monkeypatch.setattr(qgis.subprocess, 'run', lambda *a, **kw: subprocess.CompletedProcess([], 0, stdout, ''))
    if accepted:
        assert qgis.invoke('run', 'native:buffer', {}, _path=Path(sys.executable)) == response
    else:
        with pytest.raises(ToolError) as rejected:
            qgis.invoke('run', 'native:buffer', {}, _path=Path(sys.executable))
        assert rejected.value.status_code == 502 and 'path' not in str(rejected.value)

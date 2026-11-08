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

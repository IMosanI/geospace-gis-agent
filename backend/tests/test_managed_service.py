"""Exercise Host-pipe shutdown, directory ownership and real worker persistence."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def start(state, log):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    env = os.environ.copy(); env['PYTHONPATH'] = str(ROOT/'backend')
    process = subprocess.Popen([sys.executable,'-m','app.managed_service','--port',str(port),
        '--state-dir',str(state),'--instance',str(uuid4())],env=env,cwd=ROOT/'backend',
        stdin=subprocess.PIPE,stdout=log,stderr=log)
    return process, 'http://127.0.0.1:'+str(port)


def request(origin, path, body=None):
    req = urllib.request.Request(origin+path, data=None if body is None else json.dumps(body).encode(),
        headers={} if body is None else {'content-type':'application/json'})
    with urllib.request.urlopen(req, timeout=3) as response: return json.load(response)


def ready(process, origin):
    for _ in range(150):
        assert process.poll() is None
        try:
            result = request(origin,'/v1/system/status')
            if result['ready']:return result
        except (OSError,ValueError):pass
        time.sleep(.1)
    raise AssertionError('bundled service not ready')


def test_managed_service_owns_directory_and_stdin_eof_stops_workers_without_losing_project(tmp_path):
    state = tmp_path/'data'
    with (tmp_path/'service.log').open('wb') as log:
        process, origin = start(state, log)
        try:
            status = ready(process, origin);assert status['runtime']['pid'] == process.pid
            project = request(origin,'/v1/projects',{'name':'Bundled persistence'})
            contender, _ = start(state, log)
            try:assert contender.wait(timeout=10) != 0
            finally:
                if contender.poll() is None:contender.kill();contender.wait()
                contender.stdin.close()
            dataset = request(origin,'/v1/datasets',{'name':'point','geojson':{'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Point','coordinates':[114.17,22.32]}}]}})
            ref = {'kind':'dataset','id':dataset['id'],'version':dataset['version']}
            request(origin,'/v1/projects/'+project['id']+'/layers',{'name':'point','resource':ref})
            task = request(origin,'/v1/projects/'+project['id']+'/tasks',{'request_key':'managed-buffer','tool_id':'vector.buffer','input':{'source':{'kind':'dataset','id':dataset['id']},'distance':100,'unit':'m'}})
            for _ in range(150):
                task = request(origin,'/v1/projects/'+project['id']+'/tasks/'+task['id'])
                if task['status'] in ('failed','succeeded'):break
                time.sleep(.1)
            assert task['status'] == 'succeeded',task
            process.stdin.close();assert process.wait(timeout=15) == 0
            process, origin = start(state, log);ready(process, origin)
            recovered = request(origin,'/v1/projects/'+project['id'])
            assert len(recovered['layers']) == 2
            assert request(origin,'/v1/projects/'+project['id']+'/tasks/'+task['id'])['status'] == 'succeeded'
        finally:
            process.stdin.close()
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait()

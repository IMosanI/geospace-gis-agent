#!/usr/bin/env python3
"""Local service controller: explicit paths, no shell, no config/key reads.

Run with the repository virtualenv. start owns only its PID/instance receipt;
stop verifies the live service identity before signalling a process.
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
from importlib import metadata
import urllib.error
import urllib.request
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
SERVICE = 'geospace-gis'


class ControlError(ValueError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def direct_json(origin, path='/v1/system/status', timeout=1):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(origin + path, timeout=timeout) as response:
        if response.status != 200: raise ControlError('服务响应不是HTTP 200。')
        blob = response.read(256 * 1024 + 1)
        if len(blob) > 256 * 1024: raise ControlError('服务响应过大。')
        result = json.loads(blob)
    if not isinstance(result, dict): raise ControlError('服务响应格式不正确。')
    if path == '/v1/system/status' and result.get('service') != SERVICE:
        raise ControlError('该端口不是新版GeoSpace GIS服务。')
    return result


def origin_for(args):
    if args.host not in ('127.0.0.1', 'localhost', '::1') or not 1 <= args.port <= 65535:
        raise ControlError('服务仅支持本机回环地址和有效端口。')
    return 'http://' + ('[::1]' if args.host == '::1' else args.host) + ':' + str(args.port)


def directory(args):
    return Path(args.state_dir).expanduser().resolve()


def receipt_path(args):
    return directory(args) / '.service' / 'runtime.json'


def read_receipt(args):
    try: record = json.loads(receipt_path(args).read_text())
    except (OSError, ValueError): raise ControlError('没有有效的受管理服务记录；不会停止其它进程。') from None
    if record.get('service') != SERVICE or type(record.get('pid')) is not int or record['pid'] <= 0 or record.get('origin') != origin_for(args):
        raise ControlError('服务记录不匹配；不会停止其它进程。')
    try: UUID(record['instance_id'])
    except (KeyError, ValueError, TypeError): raise ControlError('服务实例记录无效。') from None
    return record


def child_environment(args, instance_id):
    env = os.environ.copy()
    env['PYTHONPATH'] = str(ROOT / 'backend') + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    env['GEOSPACE_STATE_DIR'] = str(directory(args))
    env['GEOSPACE_SERVICE_INSTANCE_ID'] = instance_id
    if args.qgis_executable: env['GEOSPACE_QGIS_EXECUTABLE'] = str(Path(args.qgis_executable).expanduser().resolve())
    return env


def doctor(args):
    packages = {}
    for line in (ROOT / 'backend' / 'requirements.txt').read_text().splitlines():
        if not line.strip() or line.startswith('#'): continue
        name = re.split('[<>=!~' + re.escape('[') + ']', line.strip())[0]
        try: packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError: packages[name] = None
    return {'python':sys.version.split()[0], 'python_supported':sys.version_info >= (3,12),
        'packages':packages, 'missing':[key for key,value in packages.items() if value is None],
        'origin':origin_for(args), 'state_dir':str(directory(args)),
        'note':'依赖安装元信息初检；实际可运行性由服务启动和诊断接口确认。不调用模型或GIS程序。'}


def ensure_environment(args):
    report = doctor(args)
    if not report['python_supported'] or report['missing']:
        raise ControlError('请使用Python 3.12或以上的项目虚拟环境，并安装backend/requirements.txt；可先运行doctor。')


def command(args):
    return [sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', args.host, '--port', str(args.port), '--no-access-log']


def start(args):
    ensure_environment(args)
    origin = origin_for(args)
    try:
        live = direct_json(origin)
    except (OSError, ValueError): live = None
    if live is not None:
        try: record = read_receipt(args)
        except ControlError: raise ControlError('端口已有GIS服务，但无法确认对应的数据目录；请检查启动记录或使用其它端口。') from None
        runtime = live.get('runtime', {})
        if runtime.get('instance_id') != record['instance_id'] or runtime.get('pid') != record['pid']:
            raise ControlError('端口已有GIS服务，但不属于所选启动记录；请检查数据目录或使用其它端口。')
        return {'state':'already_running', 'origin':origin, 'pid':runtime['pid'], 'service_version':live.get('service_version'),
            'ready':live.get('ready'), 'note':'未启动第二个进程，也未替换已有服务记录。'}
    family = socket.AF_INET6 if args.host == '::1' else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        # POSIX permits immediate reuse after our own graceful stop; listening
        # still rejects an active owner. Windows keeps its stricter default.
        if os.name != 'nt': sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((args.host, args.port))
            sock.listen(1)
        except OSError: raise ControlError('端口已被占用或不可用，请选择其它端口；不会终止占用进程。') from None
    receipt = receipt_path(args)
    if receipt.exists():
        read_receipt(args)  # Never overwrite an unrelated/malformed file.
    receipt.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    instance = str(uuid4())
    kwargs = {'cwd':str(ROOT), 'env':child_environment(args,instance), 'stdin':subprocess.DEVNULL}
    if os.name == 'nt': kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else: kwargs['start_new_session'] = True
    with (receipt.parent / 'service.log').open('ab') as log:
        process = subprocess.Popen(command(args), stdout=log, stderr=subprocess.STDOUT, **kwargs)
    record = {'service':SERVICE, 'pid':process.pid, 'instance_id':instance, 'origin':origin}
    deadline = time.monotonic() + 25
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None: raise ControlError('GIS服务启动失败，请查看所选数据目录下.service/service.log。')
            try:
                live = direct_json(origin)
                if live['runtime']['instance_id'] != instance or live['runtime']['pid'] != process.pid:
                    raise ControlError('该端口的服务身份不匹配。')
                if not live['ready']: raise ControlError('GIS服务环境检查未通过，请查看诊断与日志。')
                # Warm the persistent workspace runner on this managed start.
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
                with opener.open(origin + '/v1/projects', timeout=5) as warm:
                    if warm.status != 200: raise ControlError('GIS工程服务初始化失败。')
                receipt.write_text(json.dumps(record,ensure_ascii=False,indent=2))
                if os.name != 'nt': receipt.chmod(0o600)
                return {'state':'started', 'origin':origin, 'pid':process.pid, 'service_version':live['service_version'], 'ready':True}
            except (urllib.error.URLError, TimeoutError): pass
            time.sleep(0.2)
        raise ControlError('GIS服务启动超时，请查看.service/service.log。')
    except BaseException:
        process.terminate()
        try: process.wait(timeout=8)
        except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=2)
        raise


def stop(args):
    record = read_receipt(args)
    try: live = direct_json(record['origin'])
    except (OSError, ValueError): raise ControlError('记录的服务没有响应；未发送终止信号。可先检查日志与端口。') from None
    runtime = live.get('runtime', {})
    if runtime.get('instance_id') != record['instance_id'] or runtime.get('pid') != record['pid']:
        raise ControlError('运行实例与本机启动记录不匹配；不会终止其它进程。')
    os.kill(record['pid'], signal.SIGTERM)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try: remaining = direct_json(record['origin'], timeout=0.25)
        except (OSError, ValueError):
            return {'state':'stop_requested', 'origin':record['origin'], 'note':'已向验证过的服务发送停止信号，服务端口已不响应；未删除工程或资源。'}
        if remaining.get('runtime',{}).get('instance_id') != record['instance_id']:
            return {'state':'stop_requested','origin':record['origin'],'note':'原实例已停止响应，该端口可能已由其它实例使用。'}
        time.sleep(0.2)
    raise ControlError('已发送停止信号但服务仍响应，请检查本机日志；未强制结束其它进程。')


def main(argv=None):
    parser = argparse.ArgumentParser(description='GeoSpace本机服务运行与诊断；不修改DSH配置')
    parser.add_argument('action', choices=['doctor','start','serve','status','stop'])
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=18768)
    parser.add_argument('--state-dir', default=str(ROOT / '.state' / 'gis-service'))
    parser.add_argument('--qgis-executable')
    args = parser.parse_args(argv)
    try:
        origin_for(args)
        if args.action == 'doctor':
            result = doctor(args); code = 0 if result['python_supported'] and not result['missing'] else 1
        elif args.action == 'start': result,code = start(args),0
        elif args.action == 'stop': result,code = stop(args),0
        elif args.action == 'status': result,code = direct_json(origin_for(args)),0
        else:
            ensure_environment(args)
            return subprocess.call(command(args), cwd=ROOT, env=child_environment(args,str(uuid4())))
        print(json.dumps(result,ensure_ascii=False,indent=2)); return code
    except (ControlError, OSError, ValueError) as error:
        message = str(error) if isinstance(error,ControlError) else '服务检查失败，请确认地址、版本和本机日志。'
        print(json.dumps({'state':'error','message':message},ensure_ascii=False)); return 1


if __name__ == '__main__':
    raise SystemExit(main())

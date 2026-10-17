"""Bundled core service. Host stdin is its lifetime; the data lock outlives tasks."""
import argparse
import os
from pathlib import Path
import sys
import threading
from uuid import UUID


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--state-dir', required=True)
    parser.add_argument('--instance', required=True, type=UUID)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('invalid loopback port')
    directory = Path(args.state_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    lock = (directory / '.runtime.lock').open('a+b')
    lock.seek(0)
    if lock.read(1) == b'':
        lock.write(b'0'); lock.flush()
    lock.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit('GIS data directory is already in use; choose a separate data directory.')
    os.environ['GEOSPACE_STATE_DIR'] = str(directory)
    os.environ['GEOSPACE_SERVICE_INSTANCE_ID'] = str(args.instance)
    os.environ['MPLCONFIGDIR'] = str(directory / '.cache' / 'matplotlib')
    import uvicorn
    from .main import app
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port, access_log=False, log_level='warning'))

    def watch_host():
        # EOF covers a crashed/killed Host as well as normal disposal. No PID reuse.
        sys.stdin.buffer.readline()
        server.should_exit = True

    threading.Thread(target=watch_host, name='gis-host-lifetime', daemon=True).start()
    try:
        if not server.should_exit:
            server.run()
    finally:
        from .task_runtime import stop_all
        stop_all()
        lock.close()


if __name__ == '__main__':
    main()

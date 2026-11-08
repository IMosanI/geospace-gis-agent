"""Bounded, redacted worker diagnostics, owned by a task and execution attempt."""
import json
import os
from pathlib import Path
import re
import sys
import threading
import traceback
from uuid import UUID

LOG_LIMIT = 32 * 1024
RETAIN_ATTEMPTS = 5


def redact(text):
    for name, value in os.environ.items():
        if value and re.search(r'key|token|password|secret|credential', name, re.I):
            text = text.replace(value, '[redacted]')
    text = re.sub(r'(https?://)[^\s/@]+:[^\s/@]+@', r'\1[redacted]@', text)
    text = re.sub(r'(?i)(bearer\s+)[^\s"\x27,}]+', r'\1[redacted]', text)
    text = re.sub(r'(?i)((?:password|api[_-]?key|token|secret|authorization)["\x27]?\s*[:=]\s*)("[^"\r\n]*"|\x27[^\x27\r\n]*\x27|[^\s,}]+)', r'\1[redacted]', text)
    return text.replace(str(Path.home()), '<home>')


def report_exception(error):
    # No locals, source lines, tool inputs or environment dumps.
    frames = [{'file': Path(frame.filename).name, 'function': frame.name, 'line': frame.lineno}
              for frame in traceback.extract_tb(error.__traceback__)[-12:]]
    print(json.dumps({'event': 'exception', 'type': type(error).__name__,
                      'message': redact(str(error))[:1000], 'frames': frames}), file=sys.stderr, flush=True)


def directory(store, task_id):
    UUID(task_id)  # Never accept a caller-selected file path.
    return store.path.parent / 'task-logs' / task_id


class TaskLog:
    def __init__(self, store, task):
        self.store, self.task_id, self.attempt = store, task.id, task.attempt
        self.raw = bytearray()
        self.truncated = False
        self.thread = None
        self.lock = threading.Lock()
        self.finished = False
        self.header = {'event': 'worker_started', 'task_id': task.id, 'attempt': task.attempt,
                       'tool_id': task.request.tool_id, 'implementation_id': task.request.implementation_id}

    def start(self, stream):
        def drain():
            try:
                with stream:
                    while chunk := stream.read(4096):
                        with self.lock:
                            self.raw.extend(chunk)
                            if len(self.raw) > LOG_LIMIT * 2:
                                del self.raw[:-LOG_LIMIT * 2]
                                self.truncated = True
            except OSError:
                pass
        self.thread = threading.Thread(target=drain, name='gis-task-diagnostics', daemon=True)
        self.thread.start()

    def finish(self, reason, **detail):
        if self.finished:
            return
        self.finished = True
        if self.thread:
            self.thread.join(timeout=1)
        with self.lock:
            raw = bytes(self.raw)
        if self.truncated:
            # Drop an incomplete leading line so truncation cannot expose a
            # suffix of a secret that was cut before redaction.
            raw = raw.partition(b'\n')[2]
        content = redact(raw.decode('utf-8', errors='replace'))
        header = json.dumps(self.header) + '\n'
        footer = '\n' + json.dumps({'event': reason, **detail}) + '\n'
        budget = LOG_LIMIT - len(header.encode()) - len(footer.encode()) - 100
        encoded = content.encode()
        if len(encoded) > budget:
            # Keep complete redacted lines; never split a redaction marker.
            encoded = encoded[-budget:].partition(b'\n')[2]
            self.truncated = True
        if self.truncated:
            header += '{"event":"log_truncated"}\n'
        payload = header.encode() + encoded + footer.encode()
        try:
            root = directory(self.store, self.task_id)
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = root / f'attempt-{self.attempt:08d}.log'
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as stream:
                stream.write(payload)
            for old in sorted(root.glob('attempt-*.log'))[:-RETAIN_ATTEMPTS]:
                old.unlink()
        except OSError:
            # Diagnostic storage failure must not strand a GIS task.
            pass


def read_logs(repo, project_id, task_id):
    repo.get_task(project_id, task_id)  # Project ownership precedes all file access.
    root = directory(repo.store, task_id)
    attempts = []
    for path in sorted(root.glob('attempt-*.log'))[-RETAIN_ATTEMPTS:]:
        with path.open('rb') as stream:
            content = stream.read(LOG_LIMIT).decode('utf-8', errors='replace')
        attempts.append({'attempt': int(path.stem.split('-')[1]), 'log': content})
    return {'task_id': task_id, 'attempts': attempts}

"""Own a GIS worker and its descendants for the entire task lifetime."""
import os
import subprocess


class _WindowsJob:
    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_longlong),
                        ('PerJobUserTimeLimit', ctypes.c_longlong),
                        ('LimitFlags', wintypes.DWORD),
                        ('MinimumWorkingSetSize', ctypes.c_size_t),
                        ('MaximumWorkingSetSize', ctypes.c_size_t),
                        ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t),
                        ('PriorityClass', wintypes.DWORD),
                        ('SchedulingClass', wintypes.DWORD)]

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in
                        ('ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
                         'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [('BasicLimitInformation', BasicLimits), ('IoInfo', IoCounters),
                        ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                        ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]

        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        signatures = {
            'CreateJobObjectW': ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            'SetInformationJobObject': ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
            'AssignProcessToJobObject': ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            'TerminateJobObject': ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            'CloseHandle': ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (args, result) in signatures.items():
            function = getattr(self.api, name)
            function.argtypes, function.restype = args, result
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def assign(self, process):
        import ctypes
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self):
        import ctypes
        if self.handle and not self.api.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


class _JobProcess:
    def __init__(self, process, job):
        self.process, self.job = process, job
        self.pid = process.pid
        self.stdin = process.stdin
        self.stdout = process.stdout

    def poll(self):
        code = self.process.poll()
        if code is not None:
            # A worker may exit before its vendor process. Never orphan it.
            self.job.close()
        return code

    def wait(self, timeout=None):
        code = self.process.wait(timeout=timeout)
        self.job.close()
        return code

    def terminate(self):
        self.job.terminate()

    kill = terminate


def _spawn_windows_gated(command, *, keep_stdin=False, **kwargs):
    job = _WindowsJob()
    process = None
    try:
        # The stdlib-only bootstrap waits before importing any GIS/vendor code.
        # Assignment therefore precedes every possible descendant process.
        process = subprocess.Popen([*command, '--parent-gate'], stdin=subprocess.PIPE,
                                   creationflags=subprocess.CREATE_NO_WINDOW, **kwargs)
        job.assign(process)
        process.stdin.write(b'1')
        if keep_stdin:
            process.stdin.flush()
        else:
            process.stdin.close()
        return _JobProcess(process, job)
    except BaseException:
        job.close()
        if process is not None:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            if process.poll() is None:
                process.kill()
            process.wait()
        raise


def spawn_worker(command, **kwargs):
    if os.name != 'nt':
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=True, **kwargs)
    return _spawn_windows_gated(command, keep_stdin=False, **kwargs)


def spawn_warm_worker(command, **kwargs):
    if os.name != 'nt':
        return subprocess.Popen(command, stdin=subprocess.PIPE, start_new_session=True, **kwargs)
    return _spawn_windows_gated(command, keep_stdin=True, **kwargs)

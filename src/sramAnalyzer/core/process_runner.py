"""Run one simulator process with a timeout and clean cancellation."""

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import time


def now():
    """Return the current UTC time as text."""
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    """Write JSON to a temporary file, then move it into place."""
    path = Path(path)
    temp = path.with_name(path.name + '.writing')
    with temp.open('x', encoding='utf-8') as f:
        json.dump(value, f, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


class OwnedJob:
    """Windows kill-on-close job: terminate only the owned process tree."""

    def __init__(self):
        self.handle = None
        if os.name != 'nt':
            return

        class BASIC(ctypes.Structure):
            """JOBOBJECT_BASIC_LIMIT_INFORMATION."""

            _fields_ = [
                ('PerProcessUserTimeLimit', ctypes.c_longlong),
                ('PerJobUserTimeLimit', ctypes.c_longlong),
                ('LimitFlags', wintypes.DWORD),
                ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t),
                ('ActiveProcessLimit', wintypes.DWORD),
                ('Affinity', ctypes.c_size_t),
                ('PriorityClass', wintypes.DWORD),
                ('SchedulingClass', wintypes.DWORD),
            ]

        class IO(ctypes.Structure):
            """IO_COUNTERS."""

            _fields_ = [
                (n, ctypes.c_ulonglong)
                for n in (
                    'ReadOperationCount',
                    'WriteOperationCount',
                    'OtherOperationCount',
                    'ReadTransferCount',
                    'WriteTransferCount',
                    'OtherTransferCount',
                )
            ]

        class EXTENDED(ctypes.Structure):
            """JOBOBJECT_EXTENDED_LIMIT_INFORMATION."""

            _fields_ = [
                ('BasicLimitInformation', BASIC),
                ('IoInfo', IO),
                ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t),
            ]

        k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel = k
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        k.SetInformationJobObject.restype = wintypes.BOOL
        k.AssignProcessToJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
        ]
        k.AssignProcessToJobObject.restype = wintypes.BOOL
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.TerminateJobObject.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = EXTENDED()
        limits.BasicLimitInformation.LimitFlags = 0x2000
        if not k.SetInformationJobObject(
            self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def assign(self, process):
        """Put the process in the job so that both stop together."""
        if self.handle and not self.kernel.AssignProcessToJobObject(
            self.handle, wintypes.HANDLE(int(process._handle))
        ):
            if process.poll() is None:
                raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self, process):
        """Stop the process and its children."""
        if self.handle:
            if not self.kernel.TerminateJobObject(self.handle, 1):
                if process.poll() is None:
                    raise ctypes.WinError(ctypes.get_last_error())
        elif process.poll() is None:
            import signal

            os.killpg(process.pid, signal.SIGKILL)

    def close(self):
        """Release the job handle."""
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def execute_process(
    argv, cwd, env, timeout, on_start=lambda p: None, cancel=lambda: False
):
    """Run a command and return a record of how it ended."""
    cwd = Path(cwd)
    record = {
        'argv': list(argv),
        'cwd': str(cwd),
        'started_utc': now(),
        'status': 'failed_to_start',
        'pid': None,
    }
    process = None
    job = None
    start = time.monotonic()
    try:
        with (cwd / 'stdout.txt').open('xb') as stdout, (
            cwd / 'stderr.txt'
        ).open('xb') as stderr:
            job = OwnedJob()
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                shell=False,
                creationflags=(
                    subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
                ),
                start_new_session=os.name != 'nt',
            )
            record['pid'] = process.pid
            # Record PID immediately even if assignment/observer setup fails.
            on_start(process.pid)
            job.assign(process)
            record['status'] = 'running'
            while process.poll() is None:
                if cancel():
                    record['status'] = 'cancelled'
                    job.terminate(process)
                    break
                if time.monotonic() - start >= timeout:
                    record['status'] = 'timed_out'
                    job.terminate(process)
                    break
                time.sleep(0.05)
            record['exit_code'] = process.wait(timeout=5)
            if record['status'] == 'running':
                record['status'] = (
                    'succeeded' if record['exit_code'] == 0 else 'failed'
                )
    except BaseException as exc:
        record['error'] = type(exc).__name__ + ': ' + str(exc)
        if process is not None:
            record['status'] = (
                'interrupted'
                if isinstance(exc, KeyboardInterrupt)
                else 'failed'
            )
            if process.poll() is None:
                # Job assignment may have failed, so stop the process too.
                if job:
                    job.terminate(process)
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
            record['exit_code'] = process.returncode
    finally:
        if job:
            job.close()
    record.update(ended_utc=now(), elapsed_seconds=time.monotonic() - start)
    return record

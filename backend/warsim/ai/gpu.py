"""One GPU for two models: the language model and the picture model never work at the same time.

Every request to a local language model runs inside `text()`, the drawing of pictures inside `pictures()`.
Pictures wait until the last request is finished; new requests wait until the pictures are done."""
from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
from contextlib import contextmanager

_cond = threading.Condition()
_texts = 0
_drawing = False


@contextmanager
def text():
    global _texts
    with _cond:
        _cond.wait_for(lambda: not _drawing)
        _texts += 1
    try:
        yield
    finally:
        with _cond:
            _texts -= 1
            _cond.notify_all()


@contextmanager
def pictures():
    global _drawing
    with _cond:
        _cond.wait_for(lambda: not _drawing)
        _drawing = True          # from now on no new request starts
        _cond.wait_for(lambda: _texts == 0)
    try:
        yield
    finally:
        with _cond:
            _drawing = False
            _cond.notify_all()


def free_mb() -> int | None:
    """Free memory of the GPU with the most of it; None when it cannot be found out."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True).stdout
        return max(int(x) for x in out.split())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def end_with_us(p: subprocess.Popen) -> object | None:
    """Windows: the child ends when the game ends, even after a crash, so it cannot keep the GPU memory.
    The returned handle must stay referenced while the child runs."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", w.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.CloseHandle.argtypes = [w.HANDLE]
    job = k.CreateJobObjectW(None, None)
    if not job:
        return None
    info = Extended()
    info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and k.AssignProcessToJobObject(job, int(p._handle))
    if not ok:
        k.CloseHandle(job)
        return None

    class Job:
        def close(self) -> None:
            nonlocal job
            if job:
                k.CloseHandle(job)
                job = None
    return Job()

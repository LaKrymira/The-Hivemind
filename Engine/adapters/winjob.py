"""Run an asyncio subprocess in its own kill-on-close Windows Job Object.

Start suspended so no descendant can escape between process creation and
assignment. A job can nest inside the desktop host's job on Windows 10/11.
https://learn.microsoft.com/windows/win32/procthread/job-objects
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
import os
import subprocess
import weakref


if os.name == "nt":
    import ctypes as C
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LONG, LPCWSTR, LPVOID

    _kernel = C.WinDLL("kernel32", use_last_error=True)
    _CREATE_SUSPENDED = 0x00000004
    _KILL_ON_JOB_CLOSE = 0x00002000
    _EXTENDED_LIMIT_INFORMATION = 9

    def _api(name, result, *args):
        f = getattr(_kernel, name)
        f.argtypes, f.restype = args, result
        return f

    class _Limits(C.Structure):
        _fields_ = [("processTime", C.c_int64), ("jobTime", C.c_int64), ("flags", DWORD),
                    ("minWorkingSet", C.c_size_t), ("maxWorkingSet", C.c_size_t),
                    ("activeLimit", DWORD), ("affinity", C.c_size_t), ("priority", DWORD),
                    ("scheduling", DWORD), ("ioCounters", C.c_uint64 * 6),
                    ("memoryLimitsAndPeaks", C.c_size_t * 4)]

    class _Thread(C.Structure):
        _fields_ = [("size", DWORD), ("usage", DWORD), ("tid", DWORD), ("pid", DWORD),
                    ("priority", LONG), ("priorityDelta", LONG), ("flags", DWORD)]

    _close = _api("CloseHandle", BOOL, HANDLE)
    _create = _api("CreateJobObjectW", HANDLE, LPVOID, LPCWSTR)
    _set = _api("SetInformationJobObject", BOOL, HANDLE, C.c_int, LPVOID, DWORD)
    _assign = _api("AssignProcessToJobObject", BOOL, HANDLE, HANDLE)
    _process = _api("OpenProcess", HANDLE, DWORD, BOOL, DWORD)
    _snapshot = _api("CreateToolhelp32Snapshot", HANDLE, DWORD, DWORD)
    _first = _api("Thread32First", BOOL, HANDLE, C.POINTER(_Thread))
    _next = _api("Thread32Next", BOOL, HANDLE, C.POINTER(_Thread))
    _thread = _api("OpenThread", HANDLE, DWORD, BOOL, DWORD)
    _owner = _api("GetProcessIdOfThread", DWORD, HANDLE)
    _resume = _api("ResumeThread", DWORD, HANDLE)

    def _resume_primary(pid):
        # subprocess closes the primary thread handle. Reopen only a thread
        # belonging to this suspended process, and verify ownership again.
        snapshot = _snapshot(4, 0)  # TH32CS_SNAPTHREAD
        if snapshot == HANDLE(-1).value:
            raise C.WinError(C.get_last_error())
        try:
            entry = _Thread(C.sizeof(_Thread))
            more = _first(snapshot, C.byref(entry))
            while more:
                if entry.pid == pid:
                    thread = _thread(0x0802, False, entry.tid)  # QUERY_LIMITED + SUSPEND_RESUME
                    if not thread:
                        raise C.WinError(C.get_last_error())
                    try:
                        if _owner(thread) != pid or _resume(thread) != 1:
                            raise OSError("无法恢复受控进程的主线程。")
                    finally:
                        _close(thread)
                    return
                entry.size = C.sizeof(entry)
                more = _next(snapshot, C.byref(entry))
            raise OSError("找不到受控进程的主线程。")
        finally:
            _close(snapshot)

    def _attach(proc):
        job = _create(None, None)
        if not job:
            raise C.WinError(C.get_last_error())
        proc._hive_job = weakref.finalize(proc, _close, job)
        limits = _Limits(flags=_KILL_ON_JOB_CLOSE)
        if not _set(job, _EXTENDED_LIMIT_INFORMATION, C.byref(limits), C.sizeof(limits)):
            raise C.WinError(C.get_last_error())
        process = _process(0x0101, False, proc.pid)  # SET_QUOTA + TERMINATE
        if not process:
            raise C.WinError(C.get_last_error())
        try:
            if not _assign(job, process):
                raise C.WinError(C.get_last_error())
            _resume_primary(proc.pid)
        finally:
            _close(process)


async def spawn(*argv, **kwargs) -> asyncio.subprocess.Process:
    """Like create_subprocess_exec. Pair with release on exit or stop on abort."""
    if os.name != "nt":
        return await asyncio.create_subprocess_exec(*argv, **kwargs)
    kwargs.pop("start_new_session", None)
    kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW | _CREATE_SUSPENDED
    pending = asyncio.create_task(asyncio.create_subprocess_exec(*argv, **kwargs))
    try:
        proc = await asyncio.shield(pending)
    except asyncio.CancelledError:
        # Never let cancellation strand a suspended process before assignment.
        with suppress(OSError):
            await stop(await pending)
        raise
    try:
        _attach(proc)
    except BaseException:
        await stop(proc)
        raise
    return proc


def release(proc) -> None:
    """Drop this process's job handle, killing any remaining descendants."""
    finish = getattr(proc, "_hive_job", None)
    if finish is not None:
        finish()


async def stop(proc) -> None:
    """Terminate just this turn. Drain paused pipes so wait cannot deadlock."""
    release(proc)
    if proc.returncode is None:
        with suppress(ProcessLookupError, PermissionError):
            proc.kill()
    if proc.stdin is not None:
        proc.stdin.close()

    async def drain(reader):
        if reader is not None:
            # A protocol reader may already own this pipe.
            with suppress(OSError, RuntimeError):
                while await reader.read(65536):
                    pass

    async with asyncio.timeout(3):
        await asyncio.gather(proc.wait(), drain(proc.stdout), drain(proc.stderr))

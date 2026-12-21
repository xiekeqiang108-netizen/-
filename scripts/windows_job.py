"""Windows-only containment for trusted test commands; not a security sandbox.

Create the real command suspended (including Python venv redirectors), attach
it to a non-inheritable Job Object, then resume the initial thread. No fallback
runs an uncontained command. Uses the CPython Windows process API.
"""
import ctypes as C
from ctypes import wintypes as W
import os
import subprocess
import time


class BasicLimit(C.Structure):
    _fields_ = [('PerProcessUserTimeLimit', C.c_longlong), ('PerJobUserTimeLimit', C.c_longlong),
                ('LimitFlags', W.DWORD), ('MinimumWorkingSetSize', C.c_size_t),
                ('MaximumWorkingSetSize', C.c_size_t), ('ActiveProcessLimit', W.DWORD),
                ('Affinity', C.c_size_t), ('PriorityClass', W.DWORD), ('SchedulingClass', W.DWORD)]


class IoCounters(C.Structure):
    _fields_ = [(name, C.c_ulonglong) for name in ('ReadOperationCount', 'WriteOperationCount',
                'OtherOperationCount', 'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]


class ExtendedLimit(C.Structure):
    _fields_ = [('BasicLimitInformation', BasicLimit), ('IoInfo', IoCounters),
                *[(name, C.c_size_t) for name in ('ProcessMemoryLimit', 'JobMemoryLimit',
                                                  'PeakProcessMemoryUsed', 'PeakJobMemoryUsed')]]


class Accounting(C.Structure):
    _fields_ = [(name, C.c_longlong) for name in ('TotalUserTime', 'TotalKernelTime',
                 'ThisPeriodTotalUserTime', 'ThisPeriodTotalKernelTime')] + [
                 (name, W.DWORD) for name in ('TotalPageFaultCount', 'TotalProcesses',
                                              'ActiveProcesses', 'TotalTerminatedProcesses')]


def _kernel():
    k = C.WinDLL('kernel32', use_last_error=True)
    for name, args, result in [
        ('CreateJobObjectW', [C.c_void_p, W.LPCWSTR], W.HANDLE),
        ('SetInformationJobObject', [W.HANDLE, C.c_int, C.c_void_p, W.DWORD], W.BOOL),
        ('AssignProcessToJobObject', [W.HANDLE, W.HANDLE], W.BOOL),
        ('QueryInformationJobObject', [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p], W.BOOL),
        ('TerminateJobObject', [W.HANDLE, W.UINT], W.BOOL),
        ('ResumeThread', [W.HANDLE], W.DWORD),
        ('CloseHandle', [W.HANDLE], W.BOOL),
    ]:
        fn = getattr(k, name); fn.argtypes = args; fn.restype = result
    return k


def _check(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


class CpuRate(C.Structure):
    _fields_ = [('ControlFlags', C.c_uint32), ('CpuRate', C.c_uint32)]


class WindowsJob:
    def __init__(self, memory_limit=None, cpu_percent=None):
        if cpu_percent is not None and (type(cpu_percent) is not int or not 1 <= cpu_percent <= 100):
            raise ValueError("invalid CPU percentage")
        self.k = _kernel()
        self.handle = _check(self.k.CreateJobObjectW(None, None))
        try:
            limit = ExtendedLimit()
            # KILL_ON_JOB_CLOSE only; no breakaway flags, no inheritable handle.
            limit.BasicLimitInformation.LimitFlags = 0x2000
            if memory_limit is not None:
                if type(memory_limit) is not int or memory_limit <= 0:
                    raise ValueError("invalid job memory limit")
                limit.BasicLimitInformation.LimitFlags |= 0x200
                limit.JobMemoryLimit = memory_limit
            _check(self.k.SetInformationJobObject(self.handle, 9, C.byref(limit), C.sizeof(limit)))
            if cpu_percent is not None:
                rate = CpuRate(0x1 | 0x4, cpu_percent * 100)
                _check(self.k.SetInformationJobObject(self.handle, 15, C.byref(rate), C.sizeof(rate)))
        except BaseException:
            self.close()
            raise

    def attach(self, process_handle):
        _check(self.k.AssignProcessToJobObject(self.handle, process_handle))

    def active(self):
        info = Accounting()
        _check(self.k.QueryInformationJobObject(self.handle, 1, C.byref(info), C.sizeof(info), None))
        return info.ActiveProcesses

    def terminate(self):
        _check(self.k.TerminateJobObject(self.handle, 1))

    def close(self):
        if self.handle:
            _check(self.k.CloseHandle(self.handle))
            self.handle = None


def _launch(command, root, env, stream, job, stdin=None):
    import _winapi as api
    import msvcrt
    # Duplicates are inherited only by the selected process; stdin is NUL.
    handles = []
    hp = ht = None
    try:
        with open(os.devnull, 'rb') as null:
            for f in (stdin if stdin is not None else null, stream):
                handle = api.DuplicateHandle(api.GetCurrentProcess(), msvcrt.get_osfhandle(f.fileno()),
                            api.GetCurrentProcess(), 0, True, api.DUPLICATE_SAME_ACCESS)
                handles.append(handle)
            si = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESTDHANDLES,
                         hStdInput=handles[0], hStdOutput=handles[1], hStdError=handles[1],
                         lpAttributeList={'handle_list': handles})
            hp, ht, _, _ = api.CreateProcess(None, subprocess.list2cmdline(command), None, None,
                         True, 0x00000004, env, str(root), si)  # CREATE_SUSPENDED
            job.attach(hp)
            if job.k.ResumeThread(ht) != 1:
                raise OSError('Initial thread did not resume as expected')
        return hp
    except BaseException:
        if hp is not None:
            try:
                api.TerminateProcess(hp, 1)
            except OSError:
                pass  # May already have been terminated by failed job assignment.
            finally:
                try:
                    if api.WaitForSingleObject(hp, 2000) != api.WAIT_OBJECT_0:
                        raise OSError('Suspended process termination unconfirmed')
                finally:
                    api.CloseHandle(hp)
        raise
    finally:
        if ht is not None:
            api.CloseHandle(ht)
        for handle in handles:
            api.CloseHandle(handle)


def run_windows(command, root, env, stream, timeout, *, stdin=None, memory_limit=None, cpu_percent=None, output_limit=None):
    import _winapi as api
    status, code, clean, residual = 'launch_failed', None, False, False
    job = hp = None
    try:
        if output_limit is not None and (type(output_limit) is not int or output_limit <= 0):
            raise ValueError('invalid output limit')
        job = (WindowsJob(cpu_percent=cpu_percent, memory_limit=memory_limit) if cpu_percent is not None
               else WindowsJob() if memory_limit is None else WindowsJob(memory_limit))
        hp = (_launch(command, root, env, stream, job) if stdin is None
              else _launch(command, root, env, stream, job, stdin))
        deadline = time.monotonic() + timeout
        while True:
            wait = api.WaitForSingleObject(hp, max(0, min(100, int((deadline - time.monotonic()) * 1000))))
            if output_limit is not None and os.fstat(stream.fileno()).st_size > output_limit:
                status = 'output_limit'
                break
            if wait != api.WAIT_TIMEOUT or time.monotonic() >= deadline:
                break
        if status == 'output_limit':
            pass
        elif wait == api.WAIT_OBJECT_0:
            code = api.GetExitCodeProcess(hp)
            status = 'passed' if code == 0 else 'failed'
        elif wait == api.WAIT_TIMEOUT:
            status = 'timeout'
        else:
            raise OSError(f'Unexpected wait result: {wait}')
    except KeyboardInterrupt:
        status = 'interrupted'
    except OSError as exc:
        stream.write(f'Windows job launch/wait failed: {exc}\n'.encode('utf-8', 'replace'))
    finally:
        if job is not None:
            try:
                residual = job.active() > 0
                if residual:
                    job.terminate()
                deadline = time.monotonic() + 3
                while job.active() and time.monotonic() < deadline:
                    time.sleep(.05)
                clean = job.active() == 0 and hp is not None
            except OSError as exc:
                stream.write(f'Windows job cleanup failed: {exc}\n'.encode('utf-8', 'replace'))
            finally:
                try:
                    job.close()
                except OSError:
                    clean = False
        if hp is not None:
            api.CloseHandle(hp)
    return status, code, clean, residual

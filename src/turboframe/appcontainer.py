# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows isolation: a session in an AppContainer, inside a job object (docs/multiuser-web.md, 11.5).

Each account gets an AppContainer profile of its own, so a SID of its own: the session can open only what an
ACL grants to that SID (its workspace and home, read-write; the installation and ``ro_paths``, read and
execute) or to every packaged application (the system's folders, read-only). Without capabilities it has no
network; ``network: host`` gives it the client and private-network capabilities (loopback stays blocked unless
an administrator exempts the container). The job object ends the session's whole tree with it and bounds its
memory.

The Win32 calls go through ``ctypes``, loaded on first use: the module imports on every platform, and
``AppContainer.check()`` says why it cannot be used elsewhere. Use it through ``turboframe.isolation``.
"""

from __future__ import annotations

__all__ = ["AppContainer", "SandboxedProcess", "profile_name"]

import asyncio
import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from turboframe.i18n import _
from turboframe.isolation import Availability, Backend, Sandbox

INTERNET_CLIENT = "S-1-15-3-1"  # capability SIDs: internetClient, privateNetworkClientServer
PRIVATE_NETWORK = "S-1-15-3-3"
ALREADY_EXISTS = -2147024713  # HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS), 0x800700B7, as a signed long
SECURITY_CAPABILITIES = 0x00020009  # PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES
HANDLE_LIST = 0x00020002  # PROC_THREAD_ATTRIBUTE_HANDLE_LIST
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_SUSPENDED = 0x00000004
CREATE_UNICODE_ENVIRONMENT = 0x00000400
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x00000100
JOB_EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation
KILL_ON_JOB_CLOSE = 0x00002000
DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_MEMORY = 0x00000200
SE_GROUP_ENABLED = 0x00000004


def profile_name(application: str, account: str) -> str:
    """The AppContainer profile of an account of an application: ``TurboFrame.`` and a digest of both (a
    profile's name is at most 64 characters, and an account id may have characters a name may not)."""
    digest = hashlib.sha256(f"{application}\0{account}".encode()).hexdigest()[:24]
    return f"TurboFrame.{digest}"


@cache
def _api() -> SimpleNamespace:
    import ctypes
    from ctypes import wintypes as w

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    env = ctypes.WinDLL("userenv")

    class SidAndAttributes(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", w.DWORD)]

    class SecurityCapabilities(ctypes.Structure):
        _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.POINTER(SidAndAttributes)),
                    ("CapabilityCount", w.DWORD), ("Reserved", w.DWORD)]

    class StartupInfo(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
                    ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
                    ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
                    ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
                    ("lpReserved2", ctypes.c_void_p), ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE),
                    ("hStdError", w.HANDLE)]

    class StartupInfoEx(ctypes.Structure):
        _fields_ = [("StartupInfo", StartupInfo), ("lpAttributeList", ctypes.c_void_p)]

    class ProcessInformation(ctypes.Structure):
        _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD),
                    ("dwThreadId", w.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount",
            "WriteTransferCount", "OtherTransferCount")]

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    def sig(function, args, result=w.BOOL):
        function.argtypes, function.restype = args, result
        return function

    psid = ctypes.POINTER(ctypes.c_void_p)
    return SimpleNamespace(
        ctypes=ctypes, w=w, SidAndAttributes=SidAndAttributes, SecurityCapabilities=SecurityCapabilities,
        StartupInfo=StartupInfo, StartupInfoEx=StartupInfoEx, ProcessInformation=ProcessInformation,
        ExtendedLimits=ExtendedLimits,
        create_profile=sig(env.CreateAppContainerProfile, [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p,
                                                           w.DWORD, psid], ctypes.c_long),
        derive_sid=sig(env.DeriveAppContainerSidFromAppContainerName, [w.LPCWSTR, psid], ctypes.c_long),
        delete_profile=sig(env.DeleteAppContainerProfile, [w.LPCWSTR], ctypes.c_long),
        free_sid=sig(adv.FreeSid, [ctypes.c_void_p], ctypes.c_void_p),
        sid_to_string=sig(adv.ConvertSidToStringSidW, [ctypes.c_void_p, psid]),
        string_to_sid=sig(adv.ConvertStringSidToSidW, [w.LPCWSTR, psid]),
        local_free=sig(k32.LocalFree, [ctypes.c_void_p], ctypes.c_void_p),
        init_attributes=sig(k32.InitializeProcThreadAttributeList,
                            [ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.c_size_t)]),
        update_attribute=sig(k32.UpdateProcThreadAttribute, [ctypes.c_void_p, w.DWORD, ctypes.c_size_t,
                                                             ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                                                             ctypes.c_void_p]),
        delete_attributes=sig(k32.DeleteProcThreadAttributeList, [ctypes.c_void_p], None),
        create_process=sig(k32.CreateProcessW, [w.LPCWSTR, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p,
                                                w.BOOL, w.DWORD, ctypes.c_void_p, w.LPCWSTR, ctypes.c_void_p,
                                                ctypes.POINTER(ProcessInformation)]),
        create_job=sig(k32.CreateJobObjectW, [ctypes.c_void_p, w.LPCWSTR], w.HANDLE),
        set_job=sig(k32.SetInformationJobObject, [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]),
        assign=sig(k32.AssignProcessToJobObject, [w.HANDLE, w.HANDLE]),
        resume=sig(k32.ResumeThread, [w.HANDLE], w.DWORD),
        terminate_job=sig(k32.TerminateJobObject, [w.HANDLE, w.UINT]),
        close=sig(k32.CloseHandle, [w.HANDLE]),
        inheritable=sig(k32.SetHandleInformation, [w.HANDLE, w.DWORD, w.DWORD]),
    )


def _fail(what: str) -> OSError:
    import ctypes

    code = ctypes.get_last_error()
    return OSError(code, f"{what}: {ctypes.FormatError(code).strip()}")


class _Sid:
    """A SID made by the system (an AppContainer's or a capability's), freed with its owner's function."""

    def __init__(self, pointer: Any, free) -> None:
        self.pointer, self._free = pointer, free

    def text(self) -> str:
        api = _api()
        out = api.ctypes.c_void_p()
        if not api.sid_to_string(self.pointer, api.ctypes.byref(out)):
            raise _fail("ConvertSidToStringSidW")
        try:
            return api.ctypes.wstring_at(out.value)
        finally:
            api.local_free(out)

    def free(self) -> None:
        if self.pointer:
            self._free(self.pointer)
            self.pointer = None


def _container_sid(name: str) -> _Sid:
    api = _api()
    sid = api.ctypes.c_void_p()
    result = api.create_profile(name, name, "TurboFrame hosted session", None, 0, api.ctypes.byref(sid))
    if result == ALREADY_EXISTS:
        result = api.derive_sid(name, api.ctypes.byref(sid))
    if result != 0:
        raise OSError(result, f"AppContainer profile {name}: HRESULT {result & 0xFFFFFFFF:#010x}")
    return _Sid(sid.value, api.free_sid)


def _capability(text: str) -> _Sid:
    api = _api()
    sid = api.ctypes.c_void_p()
    if not api.string_to_sid(text, api.ctypes.byref(sid)):
        raise _fail("ConvertStringSidToSidW")
    return _Sid(sid.value, api.local_free)


def _icacls(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["icacls", *args], capture_output=True, text=True, check=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def grant(path: Path, sid: str, *, write: bool) -> None:
    """Give ``sid`` modify (``write``) or read-and-execute on ``path``, inherited by what is inside it: an
    explicit ACE that replaces any earlier one of that SID, so granting again changes nothing."""
    rights = "M" if write else "RX"
    inherit = "(OI)(CI)" if path.is_dir() else ""
    shown = _icacls(str(path)).stdout
    if f"{sid}:{inherit}({rights})" in shown or f"{sid}:{inherit}{rights}" in shown:
        return  # already there: granting again would walk the whole tree for nothing
    done = _icacls(str(path), "/grant:r", f"*{sid}:{inherit}{rights}", "/Q")
    if done.returncode != 0:
        raise OSError(f"icacls {path}: {(done.stdout + done.stderr).strip()}")


def revoke(path: Path, sid: str) -> None:
    """Take every ACE of ``sid`` off ``path`` (and what inherited them)."""
    if path.exists():
        _icacls(str(path), "/remove", f"*{sid}", "/Q")


def _environment(sandbox: Sandbox, temp: Path) -> str:
    system = os.environ.get("SYSTEMROOT", r"C:\Windows")
    paths = [str(p) for p in sandbox.install if p.is_dir()] + [rf"{system}\System32", system]
    env = {"SYSTEMROOT": system, "WINDIR": system, "PATH": ";".join(paths), "PATHEXT": ".COM;.EXE;.BAT;.CMD",
           "COMSPEC": rf"{system}\System32\cmd.exe", "HOME": str(sandbox.home), "USERPROFILE": str(sandbox.home),
           "TEMP": str(temp), "TMP": str(temp), "USERNAME": sandbox.account,
           # CreateProcessW points these at the container's own folder, and fails (203) if they are missing
           "LOCALAPPDATA": str(sandbox.home), "APPDATA": str(sandbox.home), **sandbox.env}
    return "\0".join(f"{k}={v}" for k, v in sorted(env.items(), key=lambda kv: kv[0].upper())) + "\0\0"


class SandboxedProcess:
    """A session in an AppContainer, with the parts of ``asyncio.subprocess.Process`` the server uses: ``pid``,
    ``stdin``, ``stdout``, ``stderr``, ``returncode``, ``wait()``, ``communicate()``, ``kill()``,
    ``terminate()``. Killing it, or its end, ends its whole tree (the job object)."""

    def __init__(self, process: int, pid: int, job: int, stdin, stdout, stderr) -> None:
        self._process, self._job = process, job
        self.pid = pid
        self.stdin, self.stdout, self.stderr = stdin, stdout, stderr
        self._returncode: int | None = None

    @property
    def returncode(self) -> int | None:
        if self._returncode is None and self._process:
            import _winapi

            if _winapi.WaitForSingleObject(self._process, 0) == _winapi.WAIT_OBJECT_0:
                self._finish()
        return self._returncode

    def _finish(self) -> None:
        import _winapi

        if self._process:
            self._returncode = _winapi.GetExitCodeProcess(self._process)
            _winapi.CloseHandle(self._process)
            self._process = 0
        if self._job:
            _api().close(self._job)  # what the session left running ends with it
            self._job = 0

    async def wait(self) -> int:
        import _winapi

        if self._process:
            await asyncio.get_running_loop().run_in_executor(None, _winapi.WaitForSingleObject, self._process,
                                                             _winapi.INFINITE)
            self._finish()
        return self._returncode  # type: ignore[return-value]

    def kill(self) -> None:
        if self._job:
            _api().terminate_job(self._job, 1)

    terminate = kill

    async def communicate(self, input: bytes | None = None) -> tuple[bytes | None, bytes | None]:
        if self.stdin is not None:
            if input:
                self.stdin.write(input)
                try:
                    await self.stdin.drain()
                except ConnectionError:
                    pass
            self.stdin.close()

        async def read(stream) -> bytes | None:
            return None if stream is None else await stream.read()

        out, err = await asyncio.gather(read(self.stdout), read(self.stderr))
        await self.wait()
        return out, err


class AppContainer(Backend):
    """Windows: the session in an AppContainer of its account, inside a job object (docs/multiuser-web.md,
    11.5). ``application`` names the profiles: two applications on one server keep their accounts apart."""

    name = "appcontainer"
    platforms = ("win32",)
    GUARANTEES = frozenset({"files", "processes", "identity", "network", "environment", "limits", "accounts"})
    TRIAL = "TurboFrame.trial"

    def __init__(self, application: str = "turboframe") -> None:
        self.application = application

    def profile(self, account: str) -> str:
        return profile_name(self.application, account)

    def _trial(self) -> Availability:
        if sys.platform != "win32":
            return Availability(False, _("AppContainer is for Windows"))
        try:
            sid = _container_sid(self.TRIAL)
            try:
                code = self._run_trial(sid)
            finally:
                sid.free()
        except OSError as error:
            return Availability(False, _("the AppContainer trial failed: {error}").format(error=error))
        if code != 7:
            return Availability(False, _("the AppContainer trial failed: {error}").format(error=f"status {code}"))
        return Availability(True, "", self.GUARANTEES)

    def _run_trial(self, sid: _Sid) -> int:
        import _winapi

        system = os.environ.get("SYSTEMROOT", r"C:\Windows")
        process, _pid, job = self._create([rf"{system}\System32\cmd.exe", "/d", "/c", "exit 7"], sid, [], None,
                                          system + "\\", None, None, 0)
        try:
            _winapi.WaitForSingleObject(process, 30_000)
            return _winapi.GetExitCodeProcess(process)
        finally:
            _winapi.CloseHandle(process)
            _api().close(job)

    def prepare(self, sandbox: Sandbox) -> str:
        """The account's profile, and its SID's grants on the sandbox's folders; the SID as text."""
        sid = _container_sid(self.profile(sandbox.account))
        try:
            text = sid.text()
        finally:
            sid.free()
        for path in (sandbox.workspace, sandbox.home, *sandbox.rw_paths):
            grant(path, text, write=True)
        for path in (*sandbox.install, *sandbox.ro_paths):
            grant(path, text, write=False)
        return text

    def forget(self, sandbox: Sandbox) -> None:
        """Take the account's grants off the sandbox's folders and delete its profile (``user remove``)."""
        sid = _container_sid(self.profile(sandbox.account))
        try:
            text = sid.text()
        finally:
            sid.free()
        for path in (sandbox.workspace, sandbox.home, *sandbox.rw_paths, *sandbox.install, *sandbox.ro_paths):
            revoke(path, text)
        _api().delete_profile(self.profile(sandbox.account))

    def _create(self, argv: Sequence[str], sid: _Sid, capabilities: list[_Sid], environment: str | None, cwd: str,
                handles: tuple[int, int, int] | None, memory: int | None, flags: int) -> tuple[int, int, int]:
        """CreateProcessW in the AppContainer, suspended, put in a new job object, then resumed: no instant of
        the process runs outside the job."""
        api = _api()
        ct, w = api.ctypes, api.w
        caps = (api.SidAndAttributes * max(len(capabilities), 1))()
        for i, cap in enumerate(capabilities):
            caps[i].Sid, caps[i].Attributes = cap.pointer, SE_GROUP_ENABLED
        security = api.SecurityCapabilities(sid.pointer, caps if capabilities else None, len(capabilities), 0)
        inherited = sorted(set(handles)) if handles else []
        handle_array = (w.HANDLE * max(len(inherited), 1))(*inherited)
        count = 2 if inherited else 1
        size = ct.c_size_t()
        api.init_attributes(None, count, 0, ct.byref(size))
        attributes = ct.create_string_buffer(size.value)
        if not api.init_attributes(attributes, count, 0, ct.byref(size)):
            raise _fail("InitializeProcThreadAttributeList")
        try:
            if not api.update_attribute(attributes, 0, SECURITY_CAPABILITIES, ct.byref(security),
                                        ct.sizeof(security), None, None):
                raise _fail("UpdateProcThreadAttribute")
            if inherited and not api.update_attribute(attributes, 0, HANDLE_LIST, handle_array,
                                                      ct.sizeof(w.HANDLE) * len(inherited), None, None):
                raise _fail("UpdateProcThreadAttribute")
            info = api.StartupInfoEx()
            info.StartupInfo.cb = ct.sizeof(info)
            info.lpAttributeList = ct.cast(attributes, ct.c_void_p)
            if handles:
                info.StartupInfo.dwFlags = STARTF_USESTDHANDLES
                info.StartupInfo.hStdInput, info.StartupInfo.hStdOutput, info.StartupInfo.hStdError = handles
            program = argv[0] if os.path.isabs(argv[0]) else (shutil.which(argv[0]) or argv[0])
            line = ct.create_unicode_buffer(subprocess.list2cmdline(list(argv)))
            env = ct.create_unicode_buffer(environment, len(environment)) if environment else None
            out = api.ProcessInformation()
            ok = api.create_process(program, line, None, None, bool(inherited),
                                    EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT
                                    | CREATE_NO_WINDOW | flags, env, cwd, ct.byref(info), ct.byref(out))
            if not ok:
                raise _fail(f"CreateProcessW {program}")
        finally:
            api.delete_attributes(attributes)
        job = api.create_job(None, None)
        try:
            if not job:
                raise _fail("CreateJobObjectW")
            limits = api.ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE | DIE_ON_UNHANDLED_EXCEPTION
            if memory:
                limits.BasicLimitInformation.LimitFlags |= JOB_MEMORY
                limits.JobMemoryLimit = memory
            if not api.set_job(job, JOB_EXTENDED_LIMITS, ct.byref(limits), ct.sizeof(limits)):
                raise _fail("SetInformationJobObject")
            if not api.assign(job, out.hProcess):
                raise _fail("AssignProcessToJobObject")
        except BaseException:
            import _winapi

            _winapi.TerminateProcess(out.hProcess, 1)
            _winapi.CloseHandle(out.hProcess)
            _winapi.CloseHandle(out.hThread)
            if job:
                api.close(job)
            raise
        api.resume(out.hThread)
        api.close(out.hThread)
        return out.hProcess, out.dwProcessId, job

    async def start(self, argv: Sequence[str], sandbox: Sandbox, *, stdin: Any = None, stdout: Any = None,
                    stderr: Any = None, **kwargs: Any) -> SandboxedProcess:
        """Run ``argv`` in the account's AppContainer, its workspace the current folder. ``stdin``, ``stdout``
        and ``stderr`` take ``asyncio.subprocess.PIPE``, ``DEVNULL`` or None (the null device)."""
        self.require()
        problems = sandbox.problems()
        if problems:
            raise ValueError("; ".join(problems))
        for key in ("env", "cwd", "shell", "preexec_fn"):
            if key in kwargs:
                raise TypeError(f"start() sets {key} itself")
        if kwargs:
            raise TypeError(f"unexpected arguments: {', '.join(kwargs)}")
        import _winapi
        import msvcrt
        from asyncio import windows_utils

        temp = sandbox.home / ".tmp"
        temp.mkdir(exist_ok=True)
        self.prepare(sandbox)
        sid = _container_sid(self.profile(sandbox.account))
        capabilities = [_capability(s) for s in (INTERNET_CLIENT, PRIVATE_NETWORK)] if sandbox.network == "host" \
            else []
        api = _api()
        loop = asyncio.get_running_loop()
        mine: list[int] = []  # the parent's ends
        theirs: list[int] = []  # the child's ends, closed here once it has them
        null = os.open(os.devnull, os.O_RDWR)
        null_handle = msvcrt.get_osfhandle(null)
        try:
            child = []
            for index, wanted in enumerate((stdin, stdout, stderr)):
                if wanted == asyncio.subprocess.PIPE:
                    if index == 0:
                        read, write = windows_utils.pipe(overlapped=(False, True), duplex=True)
                        mine.append(write)
                        theirs.append(read)
                        child.append(read)
                    else:
                        read, write = windows_utils.pipe(overlapped=(True, False))
                        mine.append(read)
                        theirs.append(write)
                        child.append(write)
                else:
                    mine.append(0)
                    child.append(null_handle)
            for handle in {*child}:
                if not api.inheritable(handle, 1, 1):  # HANDLE_FLAG_INHERIT
                    raise _fail("SetHandleInformation")
            process, pid, job = self._create(
                list(argv), sid, capabilities, _environment(sandbox, temp), str(sandbox.workspace),
                (child[0], child[1], child[2]), sandbox.limits.memory, 0)
        except BaseException:
            for handle in mine:
                if handle:
                    _winapi.CloseHandle(handle)
            raise
        finally:
            for handle in theirs:
                _winapi.CloseHandle(handle)
            os.close(null)
            sid.free()
            for cap in capabilities:
                cap.free()
        streams: list[Any] = [None, None, None]
        if mine[0]:
            transport, protocol = await loop.connect_write_pipe(lambda: asyncio.streams.FlowControlMixin(loop=loop),
                                                                windows_utils.PipeHandle(mine[0]))
            streams[0] = asyncio.StreamWriter(transport, protocol, None, loop)
        for index in (1, 2):
            if mine[index]:
                reader = asyncio.StreamReader(loop=loop)
                await loop.connect_read_pipe(lambda r=reader: asyncio.StreamReaderProtocol(r, loop=loop),
                                             windows_utils.PipeHandle(mine[index]))
                streams[index] = reader
        return SandboxedProcess(process, pid, job, *streams)


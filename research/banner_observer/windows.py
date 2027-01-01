"""Read-only foreground queries, foreground notifications and worker containment."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import PureWindowsPath
import sys
from uuid import uuid4

import psutil

PER_MONITOR_AWARE_V2 = -4


def bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


class GUI(C.Structure):
    _fields_ = [("size", W.DWORD), ("flags", W.DWORD)] + [
        (n, W.HWND) for n in ("active", "focus", "capture", "menu", "move", "caret")
    ] + [("rect", W.RECT)]


class Foreground:
    """Create, poll and close on a dedicated thread with a WinEvent message queue."""
    def __init__(self):
        user = C.WinDLL("user32", use_last_error=True)
        self.front = bind(user, "GetForegroundWindow", W.HWND)
        self.title = bind(user, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
        self.kind = bind(user, "GetClassNameW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
        self.thread = bind(user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
        self.gui = bind(user, "GetGUIThreadInfo", W.BOOL, W.DWORD, C.POINTER(GUI))
        self.visible = bind(user, "IsWindowVisible", W.BOOL, W.HWND)
        self.iconic = bind(user, "IsIconic", W.BOOL, W.HWND)
        self.rect = bind(user, "GetClientRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
        self.set_dpi = bind(user, "SetThreadDpiAwarenessContext", W.HANDLE, W.HANDLE)
        self.get_dpi = bind(user, "GetThreadDpiAwarenessContext", W.HANDLE)
        self.same_dpi = bind(user, "AreDpiAwarenessContextsEqual", W.BOOL, W.HANDLE, W.HANDLE)
        self.key = bind(user, "GetAsyncKeyState", C.c_short, C.c_int)
        self.peek = bind(user, "PeekMessageW", W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
        callback = C.WINFUNCTYPE(None, W.HANDLE, W.DWORD, W.HWND, W.LONG, W.LONG, W.DWORD, W.DWORD)
        install = bind(user, "SetWinEventHook", W.HANDLE, W.DWORD, W.DWORD, W.HMODULE, callback,
                       W.DWORD, W.DWORD, W.DWORD)
        self.unhook = bind(user, "UnhookWinEvent", W.BOOL, W.HANDLE)
        self.epoch = 0
        self.callback = callback(self.changed)
        self.peek(C.byref(W.MSG()), None, 0, 0, 0)
        self.hook = install(3, 3, None, self.callback, 0, 0, 0)  # EVENT_SYSTEM_FOREGROUND
        if not self.hook:
            raise OSError("foreground hook unavailable")
        self.focus_hook = install(0x8005, 0x8005, None, self.callback, 0, 0, 0)  # EVENT_OBJECT_FOCUS
        if not self.focus_hook:
            self.unhook(self.hook)
            raise OSError("focus hook unavailable")

    def changed(self, *_):
        self.epoch += 1  # Even a return to the same HWND retires the old epoch.

    def pump(self):
        # Bound work per check. An undrained queue cannot qualify a sample.
        msg = W.MSG()
        for _ in range(64):
            if not self.peek(C.byref(msg), None, 0, 0, 1):
                return
            if msg.message == 0x12:
                raise InterruptedError("quit")
        raise OSError("foreground queue busy")

    def _restore_client_dpi(self, token, original):
        replaced = self.set_dpi(token)
        if not replaced or not self.same_dpi(self.get_dpi(), original):
            raise OSError("physical client coordinate context restoration unverified")
        return replaced

    def physical_client_size(self, hwnd):
        rect = W.RECT()
        original = self.get_dpi()
        if not original:
            raise OSError("prior client coordinate context unavailable")
        restore_token = None
        try:
            try:
                previous = self.set_dpi(PER_MONITOR_AWARE_V2)
                if not previous or not self.same_dpi(previous, original):
                    raise OSError("physical client coordinate context transition unverified")
                restore_token = previous
                if not self.same_dpi(self.get_dpi(), PER_MONITOR_AWARE_V2):
                    raise OSError("physical client coordinate context unverified")
                if (not self.rect(hwnd, C.byref(rect)) or rect.left != 0 or rect.top != 0
                        or rect.right <= 0 or rect.bottom <= 0):
                    raise OSError("physical client rectangle unavailable")
                return rect.right, rect.bottom
            finally:
                if restore_token or not self.same_dpi(self.get_dpi(), original):
                    replaced = self._restore_client_dpi(restore_token or original, original)
                    if restore_token and not self.same_dpi(replaced, PER_MONITOR_AWARE_V2):
                        raise OSError("physical client coordinate context transition unverified")
        except KeyboardInterrupt:
            # The first interruption can arrive in the finally block itself.
            if not self.same_dpi(self.get_dpi(), original):
                self._restore_client_dpi(restore_token or original, original)
            raise

    def snapshot(self):
        self.pump()
        if self.key(27) & 0x8000:
            raise InterruptedError("operator Stop")
        epoch, hwnd = self.epoch, self.front()
        if not hwnd or not self.visible(hwnd) or self.iconic(hwnd):
            return None
        title, kind = C.create_unicode_buffer(256), C.create_unicode_buffer(128)
        self.title(hwnd, title, len(title))
        self.kind(hwnd, kind, len(kind))
        if title.value.strip() != "Star Citizen" or kind.value != "CryENGINE":
            return None
        pid = W.DWORD()
        tid = self.thread(hwnd, C.byref(pid))
        gui = GUI(size=C.sizeof(GUI))
        if (not tid or not self.gui(tid, C.byref(gui)) or gui.active != hwnd or gui.focus != hwnd
                or gui.flags & 0x1e or gui.caret or gui.capture not in (None, hwnd)
                or self.physical_client_size(hwnd) != (3840, 2160)):
            return None
        proc = psutil.Process(pid.value)
        if PureWindowsPath(proc.exe()).name.casefold() != "starcitizen.exe":
            return None
        target = hwnd, pid.value, tid, proc.create_time(), epoch
        self.pump()
        return target if self.front() == hwnd and epoch == self.epoch else None

    def close(self):
        focus_closed = self.unhook(self.focus_hook)
        if not self.unhook(self.hook) or not focus_closed:
            raise OSError("foreground unhook failed")


class Accounting(C.Structure):
    _fields_ = [(n, C.c_int64) for n in ("user", "kernel", "period_user", "period_kernel")] + [
        (n, W.DWORD) for n in ("faults", "total", "active", "terminated")]


class Job:
    """Workers block on stdin before helper launch. No breakaway permission."""
    def __init__(self):
        k = C.WinDLL("kernel32", use_last_error=True)
        self.assign = bind(k, "AssignProcessToJobObject", W.BOOL, W.HANDLE, W.HANDLE)
        self.kill = bind(k, "TerminateJobObject", W.BOOL, W.HANDLE, W.UINT)
        self.query = bind(k, "QueryInformationJobObject", W.BOOL, W.HANDLE, C.c_int, C.c_void_p,
                          W.DWORD, C.POINTER(W.DWORD))
        self.release = bind(k, "CloseHandle", W.BOOL, W.HANDLE)
        self.name = "Local\\AIMateBanner-" + uuid4().hex
        C.set_last_error(0)
        self.handle = bind(k, "CreateJobObjectW", W.HANDLE, C.c_void_p, W.LPCWSTR)(None, self.name)
        if not self.handle:
            raise C.WinError(C.get_last_error())
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on this slice's 64-bit Windows ABI.
        try:
            if C.get_last_error() == 183:
                raise OSError("job name already exists")
            if sys.maxsize <= 2**32:
                raise OSError("64-bit Windows required")
            limits = C.create_string_buffer(144)
            W.DWORD.from_buffer(limits, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
            set_info = bind(k, "SetInformationJobObject", W.BOOL, W.HANDLE, C.c_int, C.c_void_p, W.DWORD)
            if not set_info(self.handle, 9, limits, C.sizeof(limits)):
                raise C.WinError(C.get_last_error())
        except BaseException:
            self.close()
            raise

    def attach(self, proc):
        if not self.assign(self.handle, int(proc._handle)):
            raise C.WinError(C.get_last_error())

    def terminate(self):
        if not self.kill(self.handle, 1):
            raise C.WinError(C.get_last_error())

    def active(self):
        info = Accounting()
        if not self.query(self.handle, 1, C.byref(info), C.sizeof(info), None):
            raise C.WinError(C.get_last_error())
        return info.active

    def close(self):
        if not self.release(self.handle):
            raise C.WinError(C.get_last_error())


def require_worker_job(name):
    """Reject a worker run outside its supervisor's job, including an unrelated host job."""
    k = C.WinDLL("kernel32", use_last_error=True)
    handle = bind(k, "OpenJobObjectW", W.HANDLE, W.DWORD, W.BOOL, W.LPCWSTR)(4, False, name)
    if not handle:
        raise OSError("worker job unavailable")
    try:
        member = W.BOOL()
        check = bind(k, "IsProcessInJob", W.BOOL, W.HANDLE, W.HANDLE, C.POINTER(W.BOOL))
        if not check(-1, handle, C.byref(member)) or not member.value:
            raise OSError("worker outside job")
    finally:
        bind(k, "CloseHandle", W.BOOL, W.HANDLE)(handle)

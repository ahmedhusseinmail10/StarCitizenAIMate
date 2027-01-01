"""Observe F8 press edges and Escape while armed. Never suppress a key."""
import ctypes as C
from ctypes import wintypes as W
from collections import deque
import threading
import time


class KeyEdges:
    def __init__(self):
        self.lock = threading.Lock()
        self.presses = deque()
        self.down = self.escape = self.overflow = self.training = False
        self.focus_epoch = 0
        self.ready = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()
        self.ready.wait()
        if self.error:
            raise OSError(self.error)

    def observe(self, vk, pressed, hwnd, stamp):
        with self.lock:
            if vk == 27 and pressed:
                self.escape = True
            if vk == 0x77:
                if self.training and stamp <= self.sampled_through:
                    return
                if self.training and pressed and not self.down:
                    if len(self.presses) == 16:
                        self.overflow = True
                    else:
                        self.presses.append((hwnd, stamp, "hook"))
                self.down = pressed

    def sample_f8(self, hwnd, held, clock):
        """Recover a missing hook edge only after an observed release in game."""
        pressed = bool(hwnd and held(0x77))
        with self.lock:
            if not self.training:
                return
            if not hwnd:
                self.sample_ready = self.sample_was_down = False
                return
            if not pressed:
                self.sample_ready = True
                if self.sample_was_down and self.down and not self.presses:
                    # A hook may go quiet with its last reported state still down.
                    self.sampled_through = clock()
                    self.down = False
                self.sample_was_down = False
                return
            self.sample_was_down = True
            if self.sample_ready and not self.down and not self.presses:
                stamp = clock()
                self.presses.append((hwnd, stamp, "held fallback"))
                self.sampled_through = stamp
                self.down = True
            self.sample_ready = False

    def take(self):
        with self.lock:
            if self.error or self.overflow:
                raise OSError(self.error or "Keyboard queue full; re-arm")
            events = list(self.presses)
            self.presses.clear()
            return self.escape, events

    def set_training(self, enabled):
        with self.lock:
            self.training = enabled
            self.sample_ready = self.sample_was_down = False
            self.sampled_through = float('-inf')
            self.presses.clear()
            self.overflow = False

    def close(self):
        if self.thread.is_alive():
            self.user.PostThreadMessageW(self.tid, 0x12, 0, 0)
            self.thread.join(1)

    def _listen(self):
        hook = foreground_hook = None
        try:
            user = self.user = C.WinDLL("user32", use_last_error=True)
            kernel = C.WinDLL("kernel32", use_last_error=True)
            self.tid = kernel.GetCurrentThreadId()
            proc_type = C.WINFUNCTYPE(C.c_ssize_t, C.c_int, W.WPARAM, W.LPARAM)
            user.SetWindowsHookExW.argtypes = [C.c_int, proc_type, W.HINSTANCE, W.DWORD]
            user.SetWindowsHookExW.restype = W.HANDLE
            user.CallNextHookEx.argtypes = [W.HANDLE, C.c_int, W.WPARAM, W.LPARAM]
            user.CallNextHookEx.restype = C.c_ssize_t
            user.UnhookWindowsHookEx.argtypes = [W.HANDLE]
            user.GetForegroundWindow.restype = W.HWND
            kernel.GetModuleHandleW.restype = W.HMODULE
            kernel.GetTickCount.restype = W.DWORD

            @proc_type
            def callback(code, msg, data):
                if code == 0:
                    fields = C.cast(data, C.POINTER(W.DWORD))
                    vk = fields[0]
                    if vk in (0x77, 27):
                        age_ms = (kernel.GetTickCount() - fields[3]) & 0xffffffff
                        self.observe(vk, msg in (0x100, 0x104), user.GetForegroundWindow(),
                                     time.perf_counter() - age_ms / 1000)
                return user.CallNextHookEx(None, code, msg, data)

            # Out-of-context foreground events arrive on this message-loop thread,
            # including switches away and back while the UI thread waits on OCR.
            event_type = C.WINFUNCTYPE(None, W.HANDLE, W.DWORD, W.HWND, W.LONG,
                                       W.LONG, W.DWORD, W.DWORD)
            user.SetWinEventHook.argtypes = [W.DWORD, W.DWORD, W.HMODULE, event_type,
                                             W.DWORD, W.DWORD, W.DWORD]
            user.SetWinEventHook.restype = W.HANDLE
            user.UnhookWinEvent.argtypes = [W.HANDLE]

            @event_type
            def foreground_changed(hook_id, event, hwnd, obj, child, thread, stamp):
                self.focus_epoch += 1

            msg = W.MSG()
            user.PeekMessageW(C.byref(msg), None, 0, 0, 0)
            hook = user.SetWindowsHookExW(13, callback, kernel.GetModuleHandleW(None), 0)
            if not hook:
                raise C.WinError(C.get_last_error())
            foreground_hook = user.SetWinEventHook(3, 3, None, foreground_changed, 0, 0, 0)
            if not foreground_hook:
                raise C.WinError(C.get_last_error())
            self.down = bool(user.GetAsyncKeyState(0x77) & 0x8000)
            self.escape = bool(user.GetAsyncKeyState(27) & 0x8000)
            self.ready.set()
            while True:
                result = user.GetMessageW(C.byref(msg), None, 0, 0)
                if result == 0:
                    break
                if result < 0:
                    raise C.WinError(C.get_last_error())
        except Exception as exc:
            self.error = f"Keyboard listener unavailable: {exc}"
        finally:
            if foreground_hook:
                user.UnhookWinEvent(foreground_hook)
            if hook:
                user.UnhookWindowsHookEx(hook)
            self.ready.set()

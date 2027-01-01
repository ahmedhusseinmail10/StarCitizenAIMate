"""An active selection is retired permanently on a delivered destroy/hide event."""
import ctypes as C
from ctypes import wintypes as W
from visible_crop import api,user

Notify = C.WINFUNCTYPE(None,W.HANDLE,W.DWORD,W.HWND,W.LONG,W.LONG,W.DWORD,W.DWORD)
install = api(user,"SetWinEventHook",[W.DWORD,W.DWORD,W.HMODULE,Notify,W.DWORD,W.DWORD,W.DWORD],W.HANDLE)
remove = api(user,"UnhookWinEvent",[W.HANDLE],W.BOOL)


class Lifetime:
    def __init__(self, source, retired):
        self.observed_event = None
        self.retired = retired
        self.source = source
        self.callback = Notify(self.event)
        self.hook = install(0x8001,0x8003,None,self.callback,source.pid,source.tid,0)
        if not self.hook: raise OSError("Cannot watch selected window lifetime")

    def event(self, hook, event, hwnd, obj, child, tid, stamp):
        if hwnd == self.source.hwnd and obj == 0 and child == 0 and event in (0x8001,0x8003):
            self.observed_event = event
            self.retired.value = 1

    def close(self):
        if self.hook:
            remove(self.hook)
            self.hook = None

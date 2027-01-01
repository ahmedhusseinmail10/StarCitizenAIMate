"""Standard foreground Windows input only. All down/up ownership lives here."""
import ctypes as C
from ctypes import wintypes as W
import threading,time

u=C.WinDLL("user32",use_last_error=True)
class Mouse(C.Structure):
    _fields_=[("dx",W.LONG),("dy",W.LONG),("data",W.DWORD),("flags",W.DWORD),("time",W.DWORD),("extra",C.c_size_t)]
class Key(C.Structure):
    _fields_=[("vk",W.WORD),("scan",W.WORD),("flags",W.DWORD),("time",W.DWORD),("extra",C.c_size_t)]
class Data(C.Union):_fields_=[("mouse",Mouse),("key",Key)]
class Input(C.Structure):_fields_=[("kind",W.DWORD),("data",Data)]
send=u.SendInput;send.argtypes=[W.UINT,C.POINTER(Input),C.c_int];send.restype=W.UINT
def emit(kind,pressed=True,dx=0,dy=0):
    item=Input()
    if kind in ("W","F"):
        item.kind=1;item.data.key=Key(0,0x11,8|(0 if pressed else 2),0,0) if kind=="W" else Key(0,0x21,8|(0 if pressed else 2),0,0)
    else:item.data.mouse=Mouse(dx,dy,0,(1 if kind=="aim" else (2 if pressed else 4)),0,0)
    if send(1,C.byref(item),C.sizeof(item))!=1:raise OSError("Windows did not accept "+kind+" input")
def down(vk):return bool(u.GetAsyncKeyState(vk)&0x8000)

class Port:
    def __init__(self,guard,send_event=emit):
        self.walk_seconds=.25
        self.walk_interrupt=None
        self.guard=guard;self.send_event=send_event;self.cancel=threading.Event()
        self.lock=threading.RLock();self.owned=set();self.last_pulse=None
    def check(self):
        if self.cancel.is_set() or down(0x13) or not self.guard():raise RuntimeError("Stopped, focus lost, or capture no longer eligible")
    def release(self):
        with self.lock:
            for name in tuple(self.owned):
                self.send_event(name,False);self.owned.remove(name)
    def stop(self):
        self.cancel.set();self.release()
    def pulse(self,name,stamp,dx=0,dy=0):
        with self.lock:
            self.check()
            if time.monotonic()-stamp>=.35:raise RuntimeError("Observation expired before input")
            if name=="aim":
                self.send_event("aim",True,dx,dy);return
            if name not in ("W","F","click"):raise ValueError("Unknown input")
            if down({"W":87,"F":70,"click":1}[name]):raise RuntimeError("Input already held")
            self.owned.add(name)
            try:self.send_event(name,True)
            except BaseException:self.release();raise
        try:
            started=time.monotonic();seen=False
            until=started+self.walk_seconds if name=="W" else min(stamp+.35,time.monotonic()+{"F":.07,"click":.045}[name])
            while time.monotonic()<until:
                self.check();seen |= down({'W':87,'F':70,'click':1}[name])
                if name=="W" and self.walk_interrupt is not None and self.walk_interrupt.is_set():break
                self.cancel.wait(.005)
        finally:self.release()
        self.last_pulse=(round((time.monotonic()-started)*1000),seen)

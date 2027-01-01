"""Fixed-size native topmost status/Stop window, shown without activation."""
import ctypes as C
from ctypes import wintypes as W

u=C.WinDLL("user32",use_last_error=True)
g=C.WinDLL("gdi32",use_last_error=True)
k=C.WinDLL("kernel32",use_last_error=True)
def api(lib,name,out,*args):
    f=getattr(lib,name);f.argtypes=args;f.restype=out;return f
PROC=C.WINFUNCTYPE(C.c_ssize_t,W.HWND,W.UINT,W.WPARAM,W.LPARAM)
class Class(C.Structure):
    _fields_=[("style",W.UINT),("proc",PROC),("extra",C.c_int),("windowextra",C.c_int),("instance",W.HANDLE),("icon",W.HANDLE),("cursor",W.HANDLE),("brush",W.HANDLE),("menu",W.LPCWSTR),("name",W.LPCWSTR)]
class Paint(C.Structure):
    _fields_=[("dc",W.HDC),("erase",W.BOOL),("rect",W.RECT),("restore",W.BOOL),("update",W.BOOL),("reserved",C.c_byte*32)]
default=api(u,"DefWindowProcW",C.c_ssize_t,W.HWND,W.UINT,W.WPARAM,W.LPARAM)
create=api(u,"CreateWindowExW",W.HWND,W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,W.HMENU,W.HINSTANCE,W.LPVOID)
position=api(u,"SetWindowPos",W.BOOL,W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT)
begin=api(u,"BeginPaint",W.HDC,W.HWND,C.POINTER(Paint))
end=api(u,"EndPaint",W.BOOL,W.HWND,C.POINTER(Paint))
draw=api(u,"DrawTextW",C.c_int,W.HDC,W.LPCWSTR,C.c_int,C.POINTER(W.RECT),W.UINT)
fill=api(u,"FillRect",C.c_int,W.HDC,C.POINTER(W.RECT),W.HBRUSH)
brush=api(g,"CreateSolidBrush",W.HBRUSH,W.DWORD)
delete=api(g,"DeleteObject",W.BOOL,W.HANDLE)
color=api(g,"SetTextColor",W.DWORD,W.HDC,W.DWORD)
background=api(g,"SetBkMode",C.c_int,W.HDC,C.c_int)
invalidate=api(u,"InvalidateRect",W.BOOL,W.HWND,C.c_void_p,W.BOOL)
destroy=api(u,"DestroyWindow",W.BOOL,W.HWND)
class Hud:
    width,height=580,92
    def __init__(self,x,y,stop,close):
        self.status="Starting";self.detail="Pause/Break or click STOP"
        self.stop,self.close=stop,close
        self.callback=PROC(self.message)
        instance=api(k,"GetModuleHandleW",W.HMODULE,W.LPCWSTR)(None)
        name="AIMatePassiveApproach"
        wc=Class(proc=self.callback,instance=instance,name=name)
        if not api(u,"RegisterClassW",W.WORD,C.POINTER(Class))(C.byref(wc)):raise C.WinError(C.get_last_error())
        self.hwnd=create(0x08000000|0x80|0x8,name,"AIMate | Approach STOP",0x80000000,x,y,self.width,self.height,None,None,instance,None)
        if not self.hwnd or not position(self.hwnd,-1,x,y,self.width,self.height,0x10|0x40):raise C.WinError(C.get_last_error())
    def set(self,status,detail):
        self.status,self.detail=status,detail
        invalidate(self.hwnd,None,False)
    def message(self,h,msg,w,l):
        if msg==0x21:return 3  # MA_NOACTIVATE; deliver click
        if msg==0x201:
            if l&65535 >= 440:self.stop()
            return 0
        if msg==0x10:
            self.close();return 0
        if msg==15:
            p=Paint();dc=begin(h,C.byref(p))
            try:
                background(dc,1);color(dc,0xffffff)
                done = self.status == "COMPLETE"
                for rect,tint in [(W.RECT(0,0,440,92),0x38291b),(W.RECT(440,0,580,92),0x495029 if done else 0x3020ac)]:
                    b=brush(tint);fill(dc,C.byref(rect),b);delete(b)
                draw(dc,self.status,-1,C.byref(W.RECT(8,5,435,28)),0)
                draw(dc,self.detail,-1,C.byref(W.RECT(8,31,435,91)),0x10)
                draw(dc,"Dismiss" if done else "STOP   /   Pause",-1,C.byref(W.RECT(442,0,578,92)),0x25)
            finally:end(h,C.byref(p))
            return 0
        return default(h,msg,w,l)

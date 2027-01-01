"""Copy only a selected visible client rectangle, in physical screen pixels."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
from PIL import Image, ImageChops

user = C.WinDLL("user32",use_last_error=True)
gdi = C.WinDLL("gdi32",use_last_error=True)
dwm = C.WinDLL("dwmapi")
ptr = C.c_void_p
rectptr = C.POINTER(W.RECT)


def api(dll, name, args, result):
    fn = getattr(dll,name)
    fn.argtypes, fn.restype = args,result
    return fn


dpi = api(user,"SetThreadDpiAwarenessContext",[ptr],ptr)
get_client = api(user,"GetClientRect",[W.HWND,rectptr],W.BOOL)
to_screen = api(user,"ClientToScreen",[W.HWND,C.POINTER(W.POINT)],W.BOOL)
get_rect = api(user,"GetWindowRect",[W.HWND,rectptr],W.BOOL)
above = api(user,"GetWindow",[W.HWND,W.UINT],W.HWND)
visible = api(user,"IsWindowVisible",[W.HWND],W.BOOL)
iconic = api(user,"IsIconic",[W.HWND],W.BOOL)
attribute = api(dwm,"DwmGetWindowAttribute",[W.HWND,W.DWORD,ptr,W.DWORD],C.c_long)
monitor = api(user,"MonitorFromPoint",[W.POINT,W.DWORD],ptr)
get_dc = api(user,"GetDC",[W.HWND],W.HDC)
release_dc = api(user,"ReleaseDC",[W.HWND,W.HDC],C.c_int)
compatible = api(gdi,"CreateCompatibleDC",[W.HDC],W.HDC)
select = api(gdi,"SelectObject",[W.HDC,ptr],ptr)
delete = api(gdi,"DeleteObject",[ptr],W.BOOL)
delete_dc = api(gdi,"DeleteDC",[W.HDC],W.BOOL)
dib = api(gdi,"CreateDIBSection",[W.HDC,ptr,W.UINT,C.POINTER(ptr),ptr,W.DWORD],ptr)
blit = api(gdi,"BitBlt",[W.HDC,C.c_int,C.c_int,C.c_int,C.c_int,W.HDC,C.c_int,C.c_int,W.DWORD],W.BOOL)
flush = api(gdi,"GdiFlush",[],W.BOOL)


class Covered(ValueError):
    def __init__(self, message, bottom=None, code="layout"):
        super().__init__(message)
        self.bottom=bottom
        self.code=code


@contextmanager
def physical():
    old = dpi(-4)  # Per-monitor V2, this calling thread only.
    if not old: raise OSError("Physical-pixel coordinates unavailable")
    try: yield
    finally: dpi(old)


def cloaked(hwnd):
    value = W.DWORD()
    if attribute(hwnd,14,C.byref(value),C.sizeof(value)) != 0:
        raise OSError("Cannot verify window visibility")
    return bool(value.value)


ex_style = api(user,"GetWindowLongW",[W.HWND,C.c_int],W.LONG)
OVERLAY_BITS = 0x20 | 0x80000 | 0x08000000 | 0x80  # transparent, layered, noactivate, toolwindow


def client_rect(hwnd):
    with physical():
        if not visible(hwnd) or iconic(hwnd) or cloaked(hwnd):
            raise ValueError("Source hidden, closed or minimized")
        r = W.RECT()
        origin = W.POINT(0,0)
        if not get_client(hwnd,C.byref(r)) or not to_screen(hwnd,C.byref(origin)):
            raise OSError("Cannot locate source client area")
        x,y = origin.x,origin.y
        w,h = r.right,r.bottom
        if w < 16 or h < 16 or w*h > 36_000_000:
            raise ValueError("Invalid or unsupported source dimensions")
        m = monitor(origin,0)
        if not m or m != monitor(W.POINT(x+w-1,y+h-1),0):
            raise Covered("Place the entire source client on one display")
        return x,y,w,h


def intersects(a,b):
    x,y,w,h=a
    u,v,bw,bh=b
    return x<u+bw and u<x+w and y<v+bh and v<y+h


def unobstructed(hwnd, rect, compare_layers):
    """Return whether the source needs separate pixel verification."""
    layers=False
    with physical():
        other=above(hwnd,3)
        seen=set()
        while other:
            if other in seen or len(seen)>1024: raise Covered("Window order changing")
            seen.add(other)
            if visible(other) and not iconic(other) and not cloaked(other):
                b=W.RECT()
                if attribute(other,9,C.byref(b),C.sizeof(b))!=0 and not get_rect(other,C.byref(b)):
                    raise Covered("Cannot verify covering window bounds")
                if intersects(rect,(b.left,b.top,b.right-b.left,b.bottom-b.top)):
                    if compare_layers and ex_style(other,-20)&OVERLAY_BITS==OVERLAY_BITS:
                        layers=True
                    else:
                        cls=C.create_unicode_buffer(128)
                        user.GetClassNameW(other,cls,128)
                        raise Covered(f"Occluded by {cls.value}",b.bottom,"crop")
            other=above(other,3)
    return layers


foreground = api(user,"GetForegroundWindow",[],W.HWND)
position = api(user,"SetWindowPos",[W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT],W.BOOL)


def hud_bounds(hwnd):
    if not visible(hwnd) or iconic(hwnd) or cloaked(hwnd):
        raise Covered("HUD hidden or minimized")
    b=W.RECT()
    # Include the window frame. The reserved strip also has a physical-pixel margin.
    if not get_rect(hwnd,C.byref(b)): raise OSError("Cannot locate HUD")
    return b.left,b.top,b.right-b.left,b.bottom-b.top


class MonitorInfo(C.Structure):
    _fields_=[("size",W.DWORD),("display",W.RECT),("work",W.RECT),("flags",W.DWORD)]


def workarea(source):
    x,y,_,_=client_rect(source)
    info=MonitorInfo()
    info.size=C.sizeof(info)
    getinfo=api(user,"GetMonitorInfoW",[ptr,C.POINTER(MonitorInfo)],W.BOOL)
    if not getinfo(monitor(W.POINT(x,y),0),C.byref(info)): raise Covered("Monitor work area unavailable")
    r=info.work
    return r.left,r.top,r.right,r.bottom


def place_hud(hwnd,source,include_overlays=False):
    with physical():
        l,t,r,b=workarea(source)
        sx,sy,sw,sh=hud_bounds(source)
        _,_,w,h=hud_bounds(hwnd)
        gap=max(28,round((r-l)/40))  # leave room for DWM frame shadows
        sides=(sx+sw+gap,sx-w-gap)
        for x in sides:
            if x>=l and x+w<=r and h<=b-t:
                y=max(t,min(sy,b-h))
                if not position(hwnd,W.HWND(-1),x,y,0,0,0x11): raise OSError("Cannot position HUD")
                return
        raise Covered("No room beside source. Move or resize it yourself, then Re-arm.")


make_region=api(gdi,"CreateRectRgn",[C.c_int]*4,ptr)
read_region=api(user,"GetWindowRgn",[W.HWND,ptr],C.c_int)
combine_region=api(gdi,"CombineRgn",[ptr,ptr,ptr,C.c_int],C.c_int)


def check_client_shape(source,client,window):
    region=make_region(0,0,0,0)
    if not region:raise Covered("Cannot check source window shape")
    try:
        kind=read_region(source,region)
        if kind==0:return  # No application-defined region.
        x,y,w,h=client
        x-=window[0];y-=window[1]
        missing=make_region(x,y,x+w,y+h)
        if not missing:raise Covered("Cannot check client bounds")
        try:
            if combine_region(missing,missing,region,4)!=1:
                raise Covered("Window shape excludes part of client",code="crop")
        finally:delete(missing)
    finally:delete(region)


def capture_rect(source,hud,include_overlays):
    if foreground()!=source: raise Covered("Selected window is not foreground",code="focus")
    with physical():
        rect=client_rect(source)
        panel=hud_bounds(hud)
        window=hud_bounds(source)
        check_client_shape(source,rect,window)
        if intersects(panel,window):
            raise Covered("HUD overlaps source. Separate windows and Re-arm.",code="hud")
        l,t,r,b=workarea(source)
        x,y,w,h=panel
        if not (l<=x and x+w<=r and t<=y and y+h<=b):raise Covered("HUD outside work area")
        unobstructed(source,rect,include_overlays)
        return rect


class BitmapHeader(C.Structure):
    _fields_ = [("size",W.DWORD),("width",W.LONG),("height",W.LONG),
                ("planes",W.WORD),("depth",W.WORD),("compression",W.DWORD),
                ("bytes",W.DWORD),("xppm",W.LONG),("yppm",W.LONG),
                ("used",W.DWORD),("important",W.DWORD)]


print_window=api(user,"PrintWindow",[W.HWND,W.HDC,W.UINT],W.BOOL)


def screen_pixels(rect,source=None):
    x,y,w,h = rect
    with physical():
        screen = get_dc(None)
        mem = bmp = old = None
        try:
            mem = compatible(screen) if screen else None
            data = ptr()
            header = BitmapHeader(C.sizeof(BitmapHeader),w,-h,1,32)
            if mem: bmp = dib(screen,C.byref(header),0,C.byref(data),None,0)
            if bmp: old = select(mem,bmp)
            if not old or old==ptr(-1).value or not data:
                raise OSError("Cannot allocate screen-crop bitmap")
            copied=print_window(source,mem,3) if source else blit(mem,0,0,w,h,screen,x,y,0x40CC0020)
            if not copied or not flush():
                raise OSError("Windows screen copy failed")
            return Image.frombytes("RGB",(w,h),C.string_at(data,4*w*h),"raw","BGRX")
        finally:
            if old and old!=ptr(-1).value: select(mem,old)
            if bmp: delete(bmp)
            if mem: delete_dc(mem)
            if screen: release_dc(None,screen)

class PixelMismatch(Exception):
    """Visible and independently painted RGB differ for this read."""


def full_pixels(source,hud,rect,verify,require_pair=False):
    needs_reference=unobstructed(source,rect,verify)
    pixels=screen_pixels(rect)
    if require_pair or needs_reference or unobstructed(source,rect,verify):
        reference=screen_pixels(rect,source)
        delta=ImageChops.difference(reference,pixels).getbbox()
        if delta:
            raise PixelMismatch(delta)
        pixels=reference
    if capture_rect(source,hud,verify)!=rect: raise Covered("Source moved during capture")
    return pixels

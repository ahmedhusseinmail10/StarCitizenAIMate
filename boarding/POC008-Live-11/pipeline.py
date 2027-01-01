"""Local window capture and wide SSD inference. Only the child opens the source."""
import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from hashlib import sha256
import importlib.util
from pathlib import Path
from time import perf_counter_ns, sleep

from PIL import Image, ImageDraw
from visible_crop import PixelMismatch,Covered, capture_rect, full_pixels, visible, iconic

WIDTH, HEIGHT = 960, 432
TTL = 350_000_000
PERIOD = 1 / 12
MODEL = Path(r"G:\AIMate-Workspace\Models\Spatial-Vision-006-HF02A-20261226-191344-991061\wide.onnx")
HELPER = Path(r"G:\AIMate-Deployment\Development\POC008-B1\AIMate-POC008-B1-Spatial-Intelligence\onnx_spatial.py")
MODEL_PIN = "f6e66180fdabc7a73f7ee5f4d7bfcfbf49a48e08fa583454d17dba4febd32b79"
HELPER_PIN = "b6448960ed340066bcc42231369a311dcb127febda93c92516d35eb18c582567"

u = C.WinDLL("user32", use_last_error=True)
CALLBACK = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
for name, args, result in [
    ("IsWindowVisible",[W.HWND],W.BOOL), ("IsIconic",[W.HWND],W.BOOL),
    ("GetWindowThreadProcessId",[W.HWND,C.POINTER(W.DWORD)],W.DWORD),
    ("GetWindowTextW",[W.HWND,W.LPWSTR,C.c_int],C.c_int),
    ("GetClassNameW",[W.HWND,W.LPWSTR,C.c_int],C.c_int),
    ("EnumWindows",[CALLBACK,W.LPARAM],W.BOOL)]:
    fn = getattr(u,name)
    fn.argtypes, fn.restype = args, result


@dataclass(frozen=True)
class Source:
    hwnd: int
    pid: int
    tid: int
    kind: str
    title: str


def identity(hwnd):
    pid = W.DWORD()
    tid = u.GetWindowThreadProcessId(hwnd,C.byref(pid))
    kind = C.create_unicode_buffer(256)
    u.GetClassNameW(hwnd,kind,len(kind))
    title = C.create_unicode_buffer(512)
    u.GetWindowTextW(hwnd,title,len(title))
    return Source(hwnd,pid.value,tid,kind.value,title.value)


def available(s):
    return u.IsWindowVisible(s.hwnd) and not u.IsIconic(s.hwnd) and s == identity(s.hwnd)


def windows():
    rows = []
    @CALLBACK
    def visit(hwnd, _):
        title = C.create_unicode_buffer(512)
        if u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd) and u.GetWindowTextW(hwnd,title,len(title)):
            rows.append((title.value,identity(hwnd)))
        return True
    if not u.EnumWindows(visit,0):
        raise OSError("Window enumeration failed")
    return rows


LENS_W, LENS_H = 960, 480


class Packet(C.Structure):
    _fields_ = [("mismatches",C.c_uint64),("ack",C.c_uint64),("verifying",C.c_bool),("epoch",C.c_uint64),("hwnd",C.c_uint64),("seq",C.c_uint64),
                ("capture",C.c_int64),("infer_ns",C.c_int64),("count",C.c_int),
                ("score",C.c_double),("rect",C.c_int32*4),("block_code",C.c_char*16),("error",C.c_char*512),("sector",C.c_int),("lens",C.c_ubyte*(LENS_W*LENS_H*3)),("pixels",C.c_ubyte*(WIDTH*HEIGHT*3))]


def fresh(epoch, hwnd, seq, capture, expected, source, previous, now):
    return epoch == expected and hwnd == source and seq > previous and 0 <= now-capture < TTL


def detector():
    for path,pin in ((HELPER,HELPER_PIN),(MODEL,MODEL_PIN)):
        if sha256(path.read_bytes()).hexdigest()!=pin:
            raise ValueError("Unexpected file fingerprint: "+path.name)
    spec = importlib.util.spec_from_file_location("live_wide_contract",HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    session = module.new_session(MODEL,"wide",2)
    def infer(image):
        tensor, geom = module.prepare(image)
        return module.crop_detections(session.run(None,{"images":tensor}),"wide",geom)
    from shift_probe import with_shift_consensus
    return with_shift_consensus(infer)


def boarding_view(image, candidates):
    """Box the highest scoring platform in this capture. Other classes never imply a lift."""
    platforms = [c for c in candidates if c["label"] == "elevator_platform"]
    scaled = image.copy()
    scaled.thumbnail((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
    score = 0.0
    if platforms:
        best = max(platforms, key=lambda candidate: candidate["score"])
        score = best["score"]
        a, b, c, d = best["xyxy"]
        if not (.47 <= score <= 1 and 0 <= a < c <= 1 and 0 <= b < d <= 1):
            raise ValueError("Invalid platform result")
        w, h = scaled.size
        box = (round(a*(w-1)), round(b*(h-1)), round(c*(w-1)), round(d*(h-1)))
        draw = ImageDraw.Draw(scaled)
        draw.rectangle(box, outline="#171b20", width=9)
        draw.rectangle(box, outline="#ffcf40", width=6)
    surface = Image.new("RGB", (WIDTH, HEIGHT), "#101820")
    surface.paste(scaled, ((WIDTH-scaled.width)//2, (HEIGHT-scaled.height)//2))
    return surface.tobytes(), len(platforms), score


def candidate_lens(image, candidates):
    """Current crop only. A single platform gives one location and a context crop."""
    platforms = [row for row in candidates if row["label"] == "elevator_platform"]
    if len(platforms) != 1:
        return 0, None
    left, top, right, bottom = platforms[0]["xyxy"]
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("Invalid lens box")
    x, y = (left+right)/2, (top+bottom)/2
    sector = 1 + min(2,int(3*x)) + 3*min(2,int(3*y))
    w,h = image.size
    # Read native pixels before reducing. Keep 25 percent context on each side.
    cw = min(w,max(32,round(1.5*(right-left)*w)))
    ch = min(h,max(32,round(1.5*(bottom-top)*h)))
    sx = max(0,min(w-cw,round(x*w-cw/2)))
    sy = max(0,min(h-ch,round(y*h-ch/2)))
    detail = image.crop((sx,sy,sx+cw,sy+ch))
    factor = min(LENS_W/cw,LENS_H/ch)
    detail = detail.resize((max(1,round(cw*factor)),max(1,round(ch*factor))),Image.Resampling.BILINEAR)
    surface = Image.new("RGB",(LENS_W,LENS_H),"#101820")
    surface.paste(detail,((LENS_W-detail.width)//2,(LENS_H-detail.height)//2))
    return sector, surface.tobytes()


def produce(source, epoch, packet, lock, viewer_hwnd, include_overlays, retired):
    try:
        infer = detector()
        seq = 0
        recovering=False
        first_match=None
        while True:
            if retired.value or not available(source):
                raise ValueError("Window closed, minimized or hidden")
            if not visible(viewer_hwnd) or iconic(viewer_hwnd):
                raise ValueError("Viewer hidden or minimized")
            rect = capture_rect(source.hwnd,viewer_hwnd,include_overlays)
            capture = perf_counter_ns()
            try:
                image=full_pixels(source.hwnd,viewer_hwnd,rect,include_overlays,require_pair=recovering)
            except PixelMismatch:
                recovering=True
                first_match=None
                with lock:
                    packet.mismatches+=1
                    packet.verifying=True
                    packet.seq=0
                sleep(.010)
                continue
            if capture_rect(source.hwnd,viewer_hwnd,include_overlays) != rect:
                first_match=None
                sleep(PERIOD)
                continue
            if retired.value or not available(source):
                raise ValueError("Window lost during capture")
            # Some protected or accelerated windows return a uniform interior.
            probe = image.resize((32,24)).crop((4,6,28,21))
            if min(image.size)<16 or all(hi-lo<2 for lo,hi in probe.getextrema()):
                raise ValueError("Blank or unsupported window capture")
            if recovering:
                # Two separate exact pairs, same bounds, both within the live TTL.
                if first_match is None or first_match[0]!=rect or perf_counter_ns()-first_match[1]>=TTL:
                    first_match=(rect,capture)
                    continue
                with lock:
                    acknowledged=packet.ack==packet.mismatches
                if not acknowledged:
                    sleep(.020)
                    continue
            begin = perf_counter_ns()
            candidates = infer(image)
            infer_ns = perf_counter_ns()-begin
            if retired.value or not available(source):
                raise ValueError("Source retired during inference")
            raw, count, score = boarding_view(image,candidates)
            sector,lens = candidate_lens(image,candidates)
            if perf_counter_ns()-capture>=TTL or capture_rect(source.hwnd,viewer_hwnd,include_overlays)!=rect:
                first_match=None
                continue
            recovering=False
            first_match=None
            seq += 1
            with lock:
                C.memmove(C.addressof(packet)+Packet.pixels.offset,raw,len(raw))
                packet.epoch,packet.hwnd,packet.seq = epoch,source.hwnd,seq
                packet.verifying=False
                packet.sector = sector
                if lens is not None:
                    C.memmove(C.addressof(packet)+Packet.lens.offset,lens,len(lens))
                packet.score = score
                packet.rect[:] = rect
                packet.capture,packet.infer_ns,packet.count = capture,infer_ns,count
            sleep(max(0,PERIOD-(perf_counter_ns()-capture)/1e9))
    except Exception as exc:
        with lock:
            if isinstance(exc,Covered): packet.block_code = exc.code.encode("ascii")
            packet.error = (type(exc).__name__+": "+str(exc)).encode("utf-8","replace")[:510]

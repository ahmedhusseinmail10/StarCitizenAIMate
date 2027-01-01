import base64,ctypes as C,io,json,queue,subprocess,sys,threading,time
from pathlib import Path
from hashlib import sha256
from PIL import Image,ImageChops
import numpy as np
HOME=Path(__file__).resolve().parent
BASE=HOME.parent/"POC008-Live-11"
def pin(p):return sha256(p.read_bytes()).hexdigest()
manifest=BASE/"sha256.txt"
if pin(manifest)!="acf97dab186eafd154e033e425b5a5bb27e4e20ef459f60cdddd55b58ed2e9e1":raise ValueError("LIVE-11 manifest changed")
for row in manifest.read_text().splitlines():
    value,name=row.split("  ",1)
    if pin(BASE/name)!=value:raise ValueError("Parent file changed: "+name)
sys.path.insert(0,str(BASE))
import os
import pipeline
from pipeline import detector,windows,available,identity

# The pinned detector reads these paths when it constructs a session.
HELPER = HOME.parent / "POC008-B1" / "AIMate-POC008-B1-Spatial-Intelligence" / "onnx_spatial.py"
MODEL = Path(os.environ.get("AIMATE_SPATIAL_MODEL_DIR", pipeline.MODEL.parent)) / "wide.onnx"
pipeline.HELPER = HELPER
pipeline.MODEL = MODEL
from visible_crop import foreground,client_rect,hud_bounds,unobstructed,screen_pixels,dpi,user,W,api
from visible_crop import above,visible,iconic,cloaked
from policy import Frame,inside,center,Halt

def game():
    games=[s for _,s in windows() if s.kind=="CryENGINE" and s.title.strip()=="Star Citizen"]
    if len(games)!=1:raise Halt("Need one visible Star Citizen play window")
    s=games[0]
    from ctypes import wintypes
    kernel=C.WinDLL("kernel32",use_last_error=True)
    class Entry(C.Structure):
        _fields_=[("size",W.DWORD),("usage",W.DWORD),("pid",W.DWORD),("heap",C.c_size_t),("module",W.DWORD),("threads",W.DWORD),("parent",W.DWORD),("priority",W.LONG),("flags",W.DWORD),("name",W.WCHAR*260)]
    snap=api(kernel,"CreateToolhelp32Snapshot",[W.DWORD,W.DWORD],W.HANDLE)(2,0)
    if snap==C.c_void_p(-1).value:raise Halt("Cannot identify play process")
    try:
        entry=Entry();entry.size=C.sizeof(entry)
        ok=api(kernel,"Process32FirstW",[W.HANDLE,C.POINTER(Entry)],W.BOOL)(snap,C.byref(entry))
        nextp=api(kernel,"Process32NextW",[W.HANDLE,C.POINTER(Entry)],W.BOOL)
        while ok:
            if entry.pid==s.pid and entry.name.casefold()=="starcitizen.exe":return s
            ok=nextp(snap,C.byref(entry))
    finally:api(kernel,"CloseHandle",[W.HANDLE],W.BOOL)(snap)
    raise Halt("Play process identity unavailable")

def bounds(source,hud):
    if foreground()!=source.hwnd or not available(source):raise Halt("Game focus or source lost")
    x,y,w,h=client_rect(source.hwnd);hx,hy,hw,hh=hud_bounds(hud)
    top=max(y,hy+hh+16) if hx<x+w and hx+hw>x and hy<y+h and hy+hh>y else y
    # Top-anchored shell overlays may be outside the analyzed picture.
    # Never take pixels from those rows; other occluders must still pass the guard.
    other=above(source.hwnd,3);seen=set()
    while other:
        if other in seen or len(seen)>1024:raise Halt("Window order changed")
        seen.add(other)
        if visible(other) and not iconic(other) and not cloaked(other):
            tag=identity(other)
            if tag.kind=="WinUIDesktopWin32WindowClass":
                ox,oy,ow,oh=hud_bounds(other)
                if ox<x+w and ox+ow>x and oy<=y+16 and oy+oh<=y+h*.35:
                    top=max(top,oy+oh+16)
        other=above(other,3)
    if top-y>.35*h:raise Halt("Controller covers too much of the play view")
    rect=x,top,w,y+h-top
    layer=unobstructed(source.hwnd,rect,True)
    return rect,layer

class Capture:
    def __init__(self,source,hud):
        self.source=source;self.hud=hud;self.ref=None;self.report="";self.evidence=None;self.kept=0
    def read(self,cancel):
        from game_reference import WindowReference
        rect,_=bounds(self.source,self.hud);client=client_rect(self.source.hwnd)
        if self.ref is None:self.ref=WindowReference(self.source.hwnd,client,rect)
        if self.ref.rect!=rect:raise Halt("Source moved between observations")
        deadline=time.monotonic()+3;seq_at_request=self.ref.seq
        while time.monotonic()<deadline and not cancel.is_set():
            if bounds(self.source,self.hud)[0]!=rect:raise Halt("Capture geometry changed")
            if self.ref.error:raise Halt("Game-window stream ended")
            with self.ref.lock:latest=self.ref.frames[-1] if self.ref.frames else None
            if not latest or latest[0]<=max(seq_at_request,self.ref.used):
                cancel.wait(.005);continue
            seq,arrival,data=latest;seq_at_request=seq
            if time.monotonic()-arrival>.13:continue
            stamp=time.monotonic()
            display=screen_pixels(rect)
            copied=time.monotonic()
            if bounds(self.source,self.hud)[0]!=rect:raise Halt("Geometry changed during verification")
            image=Image.frombytes("RGB",self.ref.size,data)
            # Window RGB supplies recognition. Fresh desktop RGB only tests that
            # the foreground view agrees despite independent presentation times.
            def sampled(im):
                return np.asarray(im.resize((320,192),Image.Resampling.BILINEAR),dtype=np.int16)
            from pairs import bracket
            wi=sampled(image);desk=sampled(display)
            diff=np.abs(wi-desk)
            mae=float(diff.mean())
            cells=(diff.max(2)>14).reshape(12,16,20,16).mean(axis=(1,3))
            worst=float(cells.max())
            self.report=f"window frame {seq}, mean difference {mae:.2f}, worst tile {worst:.0%}"
            if self.evidence and (self.kept<3 or worst>.22 or mae>3.5):
                summary=dict(seq=seq,arrival=arrival,desktop_start=stamp,desktop_end=copied,worst=worst,mae=mae,tile=np.unravel_index(int(cells.argmax()),cells.shape))
                with (self.evidence/"pairs.jsonl").open("a") as out:out.write(json.dumps(summary,default=int)+"\n")
                prefix=f"pair-{seq}" if self.kept<12 else "last-reject"
                for side,im in (("window",image),("desktop",display)):
                    Image.fromarray(sampled(im).astype("uint8")).save(self.evidence/f"{prefix}-{side}.png")
                self.kept+=1
            if mae<=3.5 and worst<=.22 and time.monotonic()-arrival<.25:
                self.ref.used=seq
                self.last_display=display
                return min(arrival,stamp),image,rect
            # A desktop read can span a presentation change. Wait for a new
            # source frame and require it to agree with BOTH desktop snapshots.
            if cancel.is_set() or mae<=3.5 and worst<=.22:continue
            with self.ref.lock:
                newer=next((row for row in reversed(self.ref.frames) if row[0]>seq and row[1]>=copied),None)
            if not newer:continue
            seq2,arrival2,raw2=newer
            if time.monotonic()-stamp>=.18:continue
            if bounds(self.source,self.hud)[0]!=rect:raise Halt("Source changed before confirmation")
            start2=time.monotonic()
            display2=screen_pixels(rect)
            im2=Image.frombytes("RGB",self.ref.size,raw2);window2=sampled(im2);desk2=sampled(display2)
            if bounds(self.source,self.hud)[0]!=rect or cancel.is_set():raise Halt("Source changed during confirmation")
            if bracket(desk,window2,desk2,stamp,copied,arrival2,start2,time.monotonic()):
                self.ref.used=seq2;self.last_display=display2
                self.report=f"window frame {seq2} matched two desktop samples"
                if self.evidence:
                    with (self.evidence/"brackets.jsonl").open("a") as out:
                        out.write(json.dumps(dict(seq=seq2,first=stamp,first_end=copied,arrival=arrival2,last=start2))+"\n")
                return stamp,im2,rect
        raise Halt("No fresh, visually consistent game frame. "+self.report)
    def close(self):
        if self.ref:self.ref.close()

class Reader:
    def __init__(self):
        self.proc=subprocess.Popen(["powershell.exe","-NoProfile","-NonInteractive","-File",str(HOME/"read-panel.ps1")],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
        self.lines=queue.Queue()
        def receive():
            for line in self.proc.stdout:self.lines.put(line.strip())
            self.lines.put("EOF")
        threading.Thread(target=receive,daemon=True).start()
        try:
            if self.lines.get(timeout=8)!="READY":raise Halt("English OCR failed to start")
        except BaseException:self.close();raise
    def words(self,image):
        stream=io.BytesIO();image.save(stream,format="PNG",compress_level=1)
        self.proc.stdin.write(base64.b64encode(stream.getvalue()).decode()+"\n");self.proc.stdin.flush()
        payload=self.lines.get(timeout=2)
        rows=json.loads(base64.b64decode(payload,validate=True).decode('utf-8'))
        if not isinstance(rows,list):raise Halt('Invalid OCR response')
        return rows
    def close(self):
        if self.proc.poll() is None:self.proc.terminate()
        self.proc.wait(timeout=3)

class Eyes:
    def __init__(self):
        import importlib.util
        self.wide=detector()
        spec=importlib.util.spec_from_file_location("b1_live12",HELPER)
        self.m=m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        m.verify_package(MODEL.parent)
        self.detail=m.new_session(MODEL.parent/"detail.onnx","detail",2)
        self.surface=m.new_session(MODEL.parent/"surface.onnx","surface",2)
        self.reader=Reader()
    def marker(self,image,reticle,prior):
        from ship import parse_marker
        w,h=image.size
        cx,cy=prior[:2] if prior else (.50,min(.65,reticle[1]+.10))
        halfw,halfh=(min(w//2,390),min(h//2,190)) if prior else (min(w//2,900),min(h//2,400))
        x=max(0,min(w-2*halfw,round(w*cx)-halfw));y=max(0,min(h-2*halfh,round(h*cy)-halfh))
        crop=image.crop((x,y,x+2*halfw,y+2*halfh)).convert("L")
        return parse_marker(self.reader.words(crop),(x,y,*crop.size),image.size)

    def inspect(self,image,rect,ret,phase,stamp):
        w,h=image.size;m=self.m
        objects=self.wide(image)
        # Look for panels in a central field, plus the whole image. De-duplicate in source coordinates.
        detail=[]
        for patch in ((0,0,w,h),(w//4,h//5,3*w//4,4*h//5)):
            t,g=m.prepare(image.crop(patch))
            for b in m.crop_detections(self.detail.run(None,{"images":t}),"detail",g):
                b["xyxy"]=m.full_box(b["xyxy"],patch,w,h);detail.append(b)
        objects+=m.merge_detail(detail)
        def hits(label):return [tuple(b["xyxy"]) for b in objects if b["label"]==label]
        platform,call,console=[hits(s) for s in ("elevator_platform","elevator_call_panel","elevator_control_panel")]
        t,g=m.prepare(image,(320,192))
        mask=m.surface_mask(self.surface.run(None,{"images":t}),g)
        hh,ww=mask.shape
        corridor=mask[int(hh*.68):int(hh*.87),int(ww*.46):int(ww*.54)]
        floor=all((stripe==1).mean()>=.65 for stripe in np.array_split(corridor,3))
        first=lambda xs:xs[0] if len(xs)==1 else None
        panel=first(call) if phase=="CALL" else first(console) if phase=="SELECT UP" else None
        prompt=False;up=None
        if panel:
            a,b,c,d=panel
            crop=(max(0,int((a-.035)*w)),max(0,int((b-.05)*h)),min(w,int((c+.035)*w)),min(h,int((d+.05)*h)))
            patch=image.crop(crop);patch.thumbnail((800,600))
            sx=(crop[2]-crop[0])/patch.width;sy=(crop[3]-crop[1])/patch.height
            choices=[]
            for word in self.reader.words(patch):
                l,t,r,z=word["box"];box=((crop[0]+l*sx)/w,(crop[1]+t*sy)/h,(crop[0]+r*sx)/w,(crop[1]+z*sy)/h)
                text=word["word"].strip("[]() ").upper()
                if text=="F" and phase=="CALL" and inside(center(box),panel):prompt=True
                if word["line"].strip().upper() in ("UP","GO UP","MOVE UP","ELEVATOR: UP") and text=="UP" and inside(center(box),panel):choices.append(box)
            if len(choices)==1:up=choices[0]
        # Check contiguous supported rows along the central lane to the near
        # edge and just inside this candidate. A box alone supplies no support.
        self.edge=False
        if len(platform)==1:
            a,b,c,d=platform[0]
            if a<.46<.54<c and .52<d<.95:
                lane=mask[int(hh*(d-.035)):int(hh*max(.90,d+.02)),int(ww*.47):int(ww*.53)]
                self.edge=lane.size>0 and bool(np.all((lane==1).mean(axis=1)>=.70))
        signature=image.convert("L").resize((16,16)).tobytes()
        return Frame(stamp,first(platform),first(call),first(console),floor,prompt,up,ret,signature,
                     len(platform)>1 or (phase in ("APPROACH","CALL") and len(call)>1) or (phase in ("ENTER","SELECT UP") and len(console)>1))

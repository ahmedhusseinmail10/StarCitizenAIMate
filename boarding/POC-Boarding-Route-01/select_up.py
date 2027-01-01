from pathlib import Path
import cv2
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parent
def panel(im,wide=False):
    a=np.asarray(im.convert("RGB").resize((960,round(960*im.height/im.width)))).astype(np.int16)
    r,g,b=a.transpose(2,0,1)
    mask=((b-r>4)&(r-g>1)&(b-g>13)&(b-g<83)&(r>62)&(r<236)).astype('uint8')
    _,_,stats,_=cv2.connectedComponentsWithStats(mask)
    h,w=mask.shape
    xmin,xmax,aspect=(.015,.995,.95) if wide else (.28,.72,1.25)
    boxes=[]
    for x,y,bw,bh,n in stats[1:]:
        if (xmin*w<x+bw/2<xmax*w and .15*h<y+bh/2<.93*h and .007*w<bw<.16*w and
            aspect<bh/bw<2.35 and n>.66*bw*bh):
            boxes.append(((x+bw/2)/w,(y+bh/2)/h,bw/w,bh/h))
    if len(boxes)==1:return boxes[0]
    # A small purple HUD element can coexist with the real screen. Require the UP word.
    readable=[box for box in boxes if box[2]>.025 and glyph(im,box)>.80]
    return readable[0] if len(readable)==1 else None

def glyph(im,b):
    x,y,w,h=b
    W,H=im.size
    patch=im.crop((int((x-w*.42)*W),int((y-h*.22)*H),int((x+w*.42)*W),int((y+h*.22)*H)))
    g=np.asarray(patch.convert("L"))
    ref=cv2.imread(str(ROOT/"up.png"),0)[211:265,102:185]
    scores=[]
    for s in (.8,.9,1,1.1,1.2):
        k=cv2.resize(ref,None,fx=w*W/236*s,fy=h*H/388*s)
        if k.shape[0]<=g.shape[0] and k.shape[1]<=g.shape[1]:
            scores.append(cv2.minMaxLoc(cv2.matchTemplate(g,k,cv2.TM_CCOEFF_NORMED))[1])
    return max(scores,default=0)

def button_word(im,box):
    """Read only the center of the physical purple console."""
    from PIL import ImageOps
    from prompt_ocr import read_regions
    x,y,w,h=box
    W,H=im.size
    patch=im.crop((int((x-.45*w)*W),int((y-.16*h)*H),
                   int((x+.45*w)*W),int((y+.16*h)*H))).convert("L")
    if min(patch.size)<5:return None
    gray=np.asarray(patch)
    ink=Image.fromarray(np.where(gray>np.median(gray)+35,0,255).astype("uint8"))
    ink=ink.resize((110,max(10,int(110*ink.height/ink.width))))
    text=ImageOps.expand(ink,border=16,fill=255).convert("RGB")
    try:
        rows,_=read_regions(text)
    except (OSError,ValueError):
        return None
    if len(rows)==1 and rows[0][2] in ("up","open"):
        return rows[0][2]
    return None

def same_lettering(im,current,box):
    x,y,w,h=box
    bounds=tuple(round(v*n) for v,n in zip((x-.42*w,y-.18*h,x+.42*w,y+.18*h),im.size*2))
    before=np.asarray(im.crop(bounds).convert("L"),dtype=np.float32)
    after=np.asarray(current.crop(bounds).convert("L"),dtype=np.float32)
    return before.std()>=5 and cv2.matchTemplate(after,before,cv2.TM_CCOEFF_NORMED).item()>=.92

def fresh_up(run,stream):
    """After slow OCR, obtain a fresh visually matching console before acting."""
    from compass_leg import paired,Halt
    stamp,im,rect=paired(run,stream)
    box=panel(im)
    score=glyph(im,box) if box else 0
    if box and score>=.74:
        return stamp,im,rect,box
    if not box or button_word(im,box)!="up":
        im.save(run.directory/"unmatched.jpg")
        raise Halt(f"UP button not identified; visual score {score:.2f}")
    stamp,current,r=paired(run,stream)
    b=panel(current)
    if r!=rect or not b or max(abs(v-u) for u,v in zip(box,b))>.004:
        raise Halt("UP console moved before interaction")
    if not same_lettering(im,current,box):
        raise Halt("UP lettering changed before interaction")
    return stamp,current,r,b

def survey(run,stream,eyes,*_):
    from compass_leg import Halt
    from approach_demo import pointer,client_rect
    for i in range(20):
        stamp,im,rect,b=fresh_up(run,stream)
        x,y,w,h=b
        cx,cy,cw,ch=client_rect(run.source.hwnd)
        cur=pointer(rect)
        rx,ry=cur if cur else ((cx+cw/2-rect[0])/rect[2],(cy+ch/2-rect[1])/rect[3])
        dx,dy=x-rx,y-ry
        run.log("AIM",f"UP verified, offset {dx:.3f},{dy:.3f}")
        if abs(dx)<w*.10 and abs(dy)<h*.10:
            im.save(run.directory/"before-click.jpg",quality=92)
            stamp,im,rect,b=fresh_up(run,stream)
            cur=pointer(rect)
            if cur:rx,ry=cur
            if abs(rx-b[0])>b[2]*.32 or abs(ry-b[1])>b[3]*.32:raise Halt("Aim changed")
            chord(run,stream,rect,stamp,(rx,ry))
            run.log("CLICK","Chord completed; watching elevator")
            return b
        run.port.pulse("aim",stamp,round(np.clip(dx*1500,-190,190)),round(np.clip(dy*860,-215,215)))
        run.port.cancel.wait(.25)
    raise Halt("Aim budget reached")
def chord(run,stream,rect,stamp,aim):
    import threading,time
    from inputs import down
    from approach_demo import pointer,client_rect
    from compass_leg import paired,Halt
    port=run.port
    done=threading.Event()
    def watchdog():
        from vision import dpi
        dpi(-4)
        deadline=time.monotonic()+8
        while not done.wait(.01):
            try:
                port.check()
                if time.monotonic()>deadline:raise Halt("Hold budget")
            except Exception as exc:
                port.stop()
                run.log("GUARD",str(exc))
                return
    watcher=threading.Thread(target=watchdog,daemon=True)
    with port.lock:
        port.check()
        if time.monotonic()-stamp>.35 or down(70) or down(1):raise Halt("Expired frame or existing input")
        port.owned.add("F")
    try:
        with port.lock:
            port.check();port.send_event("F",True)
        watcher.start()
        run.log("HOLD","F pressed")
        if port.cancel.wait(.35):raise Halt("Stopped")
        for i in range(4):
            stamp,im,r,target=checked_target(run,stream,rect)
            from ctypes import windll,byref
            from ctypes.wintypes import POINT
            tx,ty=target
            port.check()
            if not windll.user32.SetCursorPos(rect[0]+tx,rect[1]+ty):raise Halt("Pointer could not be placed on lettering")
            point=POINT()
            if not windll.user32.GetCursorPos(byref(point)):raise Halt("Pointer unavailable")
            px,py=point.x-rect[0],point.y-rect[1]
            if max(abs(px-tx),abs(py-ty))>3:raise Halt("Pointer did not reach lettering")
            stamp,im,r,(tx,ty)=checked_target(run,stream,rect)
            if not windll.user32.GetCursorPos(byref(point)):raise Halt("Pointer lost")
            if max(abs(point.x-rect[0]-tx),abs(point.y-rect[1]-ty))>4:continue
            interaction=im
            with port.lock:
                port.check()
                if time.monotonic()-stamp>=.35 or not down(70) or down(1):raise Halt("No fresh held-F target")
                port.owned.add("click");port.send_event("click",True)
            port.cancel.wait(.05)
            with port.lock:
                port.check()
                held=down(70) and down(1)
                port.send_event("click",False);port.owned.discard("click")
            with port.lock:
                port.send_event("F",False);port.owned.discard("F")
            from PIL import ImageDraw
            proof=interaction.crop((tx-125,ty-95,tx+125,ty+95))
            ImageDraw.Draw(proof).ellipse((120,90,130,100),outline="yellow",width=2)
            proof.save(run.directory/"click-location.png")
            interaction.save(run.directory/"interaction.jpg",quality=90)
            run.log("SELECT",f"Left click released, F and mouse down observed together={held}")
            if not held:raise Halt("Left click released; held input was not confirmed")
            return
        raise Halt("Interaction pointer alignment budget")
    finally:
        with port.lock:
            for key in ("click","F"):
                if key in port.owned:
                    port.send_event(key,False);port.owned.discard(key)
        done.set()
        if watcher.is_alive():watcher.join(.3)
        run.log("RELEASE","Controller released F and mouse")
def checked_target(run,stream,rect):
    import time
    from vision import screen_pixels
    from policy import Halt
    selected=cv2.imread(str(ROOT/"held-up.png"),0)[271:340,281:382]
    oblique=cv2.imread(str(ROOT/"held-up-oblique.png"),0)
    frontal=cv2.imread(str(ROOT/"held-up-frontal.png"),0)
    hover=cv2.imread(str(ROOT/"held-up-hover.png"),0)
    cx,cy,cw,ch=rect
    # The paired pre-hold view has already placed the text near the center.
    # While F is down inspect fresh pixels actually visible at that location.
    w,h=round(cw*.18),round(ch*.34)
    left,top=(cw-w)//2,(ch-h)//2
    start=time.monotonic()
    previous=None
    recent=None
    while time.monotonic()-start<2:
        run.port.check()
        stamp=time.monotonic()
        im=screen_pixels((cx+left,cy+top,w,h))
        run.port.check()
        gray=np.asarray(im.convert("L"))
        scale=cw/3840
        small=cv2.resize(gray,None,fx=.5/scale,fy=.5/scale,interpolation=cv2.INTER_AREA)
        best=(-1,0,0)
        for z in (.65,.76,.88,1,1.12,1.26,1.40,1.58):
            k=cv2.resize(selected,None,fx=z*.5,fy=z*.5,interpolation=cv2.INTER_AREA)
            _,q,_,(xx,yy)=cv2.minMaxLoc(cv2.matchTemplate(small,k,cv2.TM_CCOEFF_NORMED))
            if q>best[0]:best=(q,2*xx+round(59*z),2*yy+round(35*z))
        for lettering,anchor_x,anchor_y in ((oblique,46,33),(hover,48,39),(frontal,48,37)):
            for z in (.86,.94,1,1.06,1.15):
                k=cv2.resize(lettering,None,fx=z*.5,fy=z*.5)
                lo,hi,low,high=cv2.minMaxLoc(cv2.matchTemplate(small,k,cv2.TM_CCOEFF_NORMED))
                # Hovering reverses the lettering contrast while F remains down.
                q,(xx,yy)=max((hi,high),(-lo,low))
                if q>best[0]:best=(q,2*xx+round(anchor_x*z),2*yy+round(anchor_y*z))
        q,x,y=best
        x,y=round(x*scale),round(y*scale)
        recent=im
        if q>.80 and previous and max(abs(previous[0]-x),abs(previous[1]-y))<4:
            # Confirm the word sits inside the same purple screen.
            background=np.asarray(im)[y+round(40*scale):y+round(50*scale),
                                       max(0,x-round(20*scale)):x+round(20*scale)]
            if not background.size:
                previous=None
                continue
            r,g,b=np.median(background,axis=(0,1))
            if max(r,g,b)-min(r,g,b)<42 and 45<g<180:
                canvas=Image.new("RGB",rect[2:]);canvas.paste(im,(left,top))
                return stamp,canvas,rect,(left+x,top+y)
        previous=(x,y) if q>.80 else None
        run.port.cancel.wait(.035)
    if recent:recent.save(run.directory/"held-crop.png")
    raise Halt(f"No stable UP text on visible panel; final score {q:.3f}")

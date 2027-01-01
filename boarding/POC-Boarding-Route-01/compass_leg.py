"""Compass estimates use the two ticks bracketing north, independently of a ship label."""
import io,json,re,subprocess,sys,time
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps
sys.path.append(str(Path(__file__).resolve().parents[2] / "scripts"))
from runtime_game_actions import WindowsCapturePort
from prompt_ocr import read_regions
from consensus30 import stationary,scene
from policy import Halt
from vision import client_rect
from inputs import down

def scan(im,rect,scale):
    w,h=im.size
    x,y,r,b=[int(n*v) for n,v in zip(rect,(w,h,w,h))]
    q=im.crop((x,y,r,b))
    if scale!=1:
        q=ImageOps.autocontrast(q.convert("L")).resize((q.width*scale,q.height*scale),Image.Resampling.LANCZOS).convert("RGB")
    return [((x+xx/scale)/w,(y+yy/scale)/h,s) for xx,yy,s in read_regions(q)[0]]

def heading(rows):
    left=[(x,y) for x,y,s in rows if s=="330"]
    right=[(x,y) for x,y,s in rows if s=="30"]
    if len(left)!=1 or len(right)!=1:return None
    (a,y),(b,z)=left[0],right[0]
    if not a<.5<b or not .08<b-a<.2 or abs(y-z)>.02:return None
    return (.5-(a+b)/2-.004)*60/(b-a)

def paired(run,stream,on_mismatch=None):
    for attempt in range(4):
        run.port.check()
        try:
            return stream.read(run.port.cancel)
        except Halt as exc:
            if not str(exc).startswith("No fresh, visually consistent game frame."):raise
            if on_mismatch is not None:on_mismatch()
            if attempt==3:raise
            if attempt==1 and getattr(stream,"ref",None) is not None:
                stream.close()
                stream.ref=None
                run.log("WAIT","Restarting the game window capture after repeated image mismatches")
            else:
                run.log("WAIT","Pair differs; movement released, checking again")
            run.port.cancel.wait(.2)

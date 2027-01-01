"""Coarse bearing from the in-game named ship marker; range is HUD text, not depth."""
import math,re
from policy import Halt

def parse_marker(words,patch,size):
    px,py,pw,ph=patch;w,h=size
    names=[v for v in words if v["word"].upper()=="PERSEUS" and re.fullmatch(r"RSI\s+PERSEUS",v["line"].strip(),re.I)]
    if len(names)!=1:return None
    name=names[0]
    prefix=[v for v in words if v["line"]==name["line"] and v["word"].upper()=="RSI"
            and abs(v["box"][1]-name["box"][1])<12 and 0<=name["box"][0]-v["box"][2]<38]
    if len(prefix)!=1:return None
    left,top,_,_=prefix[0]["box"];_,_,right,bottom=name["box"]
    mid=(left+right)/2;height=bottom-top
    ds=[]
    for v in words:
        m=re.fullmatch(r"(\d{1,3}(?:[.,]\d)?)\s*m",v["line"].strip(),re.I)
        if not m:continue
        a,b,c,d=v["box"]
        if a<=2 or c>=pw-2 or d>=ph-2:continue
        if abs((a+c)/2-mid)<max(28,.4*(right-left)) and 0<=b-bottom<3*height:
            ds.append(float(m[1].replace(",",".")))
    if len(set(ds))!=1:return None
    return ((px+mid)/w,(py+(top+bottom)/2)/h,ds[0])

class ShipApproach:
    def __init__(self):
        self.previous=None;self.stamp=0;self.moves=0;self.aims=0
        self.anchor=None;self.aim_error=None
    def step(self,marker,stamp,now,lift=False):
        if not 0<=now-stamp<.35 or stamp<=self.stamp:raise Halt("Stale ship-marker frame")
        if self.stamp and stamp-self.stamp>.95:raise Halt("Ship-marker continuity lost")
        self.stamp=stamp
        if marker is None:raise Halt("No unambiguous RSI PERSEUS label and adjacent meter reading")
        x,y,r=marker
        if not (.08<x<.92 and .05<y<.92 and 1<=r<=250):raise Halt("Ship marker outside approach envelope")
        prev=self.previous;self.previous=marker
        if prev is None:return ("wait",)
        if abs(r-prev[2])>1.8 or math.hypot(x-prev[0],y-prev[1])>.085:raise Halt("Ship marker or range jumped")
        if lift:return ("handoff",)
        if r<=10:raise Halt("Near named ship; no lift-specific target. No further coarse movement.")
        err=abs(x-.5)
        if err>.09:
            if self.aims>=16 or (self.aim_error is not None and err>=self.aim_error-.0008):raise Halt("No coarse bearing progress")
            self.aims+=1;self.aim_error=err
            return ("aim",max(-32,min(32,round((x-.5)*170))),0)
        self.aim_error=None
        if self.moves>=240:raise Halt("Coarse forward pulse budget reached")
        if self.anchor is not None and r>self.anchor+.4:raise Halt("Moving away from named ship")
        if self.moves%3==0:
            if self.anchor is not None and self.anchor-r<.1:raise Halt("No measured range decrease after three forward pulses")
            self.anchor=r
        self.moves+=1
        return ("W",)

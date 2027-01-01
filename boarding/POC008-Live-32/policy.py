"""Decisions depend only on the present run's fresh, separated observations."""
from dataclasses import dataclass
from math import hypot
@dataclass(frozen=True)
class Frame:
    stamp: float
    platform: tuple|None
    call: tuple|None
    console: tuple|None
    floor: bool
    prompt: bool
    up: tuple|None
    reticle: tuple
    signature: bytes
    ambiguous: bool=False
    pointer: tuple|None=None

class Halt(Exception):pass

def center(b):return ((b[0]+b[2])/2,(b[1]+b[3])/2)
def area(b):return (b[2]-b[0])*(b[3]-b[1])
def inside(pt,b):return b[0]<=pt[0]<=b[2] and b[1]<=pt[1]<=b[3]

class Policy:
    def __init__(self):
        self.phase="APPROACH"
        self.prev=None
        self.count=self.actions=self.moves=0
        self.measure=None
        self.last=0.
        self.called=None
        self.enter_moves=0
        self.aim_error=None
        self.previous_frame=None
    def phase_to(self,phase):
        self.phase=phase;self.prev=None;self.count=self.moves=0;self.measure=self.aim_error=None
    def step(self,f,now):
        if not 0<=now-f.stamp<.35 or f.stamp<=self.last:raise Halt("Stale or repeated capture")
        prior=self.previous_frame;self.previous_frame=f
        if self.last and f.stamp-self.last>.85:raise Halt("Gap between observations")
        self.last=f.stamp
        if f.ambiguous:raise Halt("Competing target boxes")
        if self.actions>=32:raise Halt("Attempt pulse budget reached")
        b={"APPROACH":f.platform,"CALL":f.call,"WAIT FOR PLATFORM":f.platform,"ENTER":f.platform,"SELECT UP":f.console}[self.phase]
        if b is None:raise Halt("No unique "+self.phase.lower()+" target")
        c=center(b);size=area(b)
        if self.prev and (hypot(c[0]-self.prev[0],c[1]-self.prev[1])>.16 or not .46<size/self.prev[2]<2.2):
            raise Halt("Target jumped or scene changed")
        self.prev=(*c,size);self.count+=1
        if self.count<3:return ("wait",)
        if self.phase=="WAIT FOR PLATFORM":
            if now-self.called[0]>6:raise Halt("No corroborated platform response to F")
            change=sum(abs(a-b) for a,b in zip(self.called[1],f.signature))/len(f.signature)
            if change>=5 and f.floor and size>=.035 and (abs(size-self.called[2])>.04*self.called[2] or (f.console and not self.called[3])):
                self.phase_to("ENTER")
            return ("wait",)
        if self.phase=="APPROACH" and size>=.045 and f.call:
            self.phase_to("CALL");return ("wait",)
        if self.phase=="ENTER" and self.enter_moves and f.console and size>=.07:
            self.phase_to("SELECT UP");return ("wait",)
        if self.phase=="SELECT UP":
            if f.up is None:raise Halt("No unique readable UP on the control panel")
            if not inside(center(f.up),b):raise Halt("UP does not belong to the visible control panel")
            if not prior or not prior.up or hypot(*(a-b for a,b in zip(center(f.up),center(prior.up))))>.02:
                return ("wait",)
            target=center(f.up)
            if not inside(f.pointer or f.reticle,f.up):
                self.actions+=1
                if f.pointer:return ("point",target)
                dx=target[0]-f.reticle[0];dy=target[1]-f.reticle[1]
                err=hypot(dx,dy)
                if self.aim_error is not None and err>=self.aim_error-.001:raise Halt("UP alignment did not improve")
                self.aim_error=err
                return ("aim",max(-20,min(20,round(dx*140))),max(-20,min(20,round(dy*140))))
            self.phase="UP CLICK ISSUED";self.actions+=1
            return ("click",center(f.up))
        dx=c[0]-f.reticle[0];dy=c[1]-f.reticle[1]
        need_y=self.phase=="CALL"
        error=hypot(dx,dy if need_y else 0)
        if self.aim_error is not None and error>self.aim_error+.025:raise Halt("Aim moved away from target")
        if abs(dx)>(.035 if need_y else .075) or (need_y and abs(dy)>.045):
            if self.aim_error is not None and self.aim_error-error<.001:raise Halt("No visible aiming progress")
            self.aim_error=error;self.actions+=1
            return ("aim",max(-28,min(28,round(dx*160))),max(-24,min(24,round(dy*140))) if need_y else 0)
        self.aim_error=None
        if self.phase=="CALL":
            if not f.platform or not f.prompt or not prior or not prior.prompt or not inside(f.reticle,b):raise Halt("Call panel lacks a centered F affordance")
            self.called=(now,f.signature,area(f.platform),bool(f.console));self.phase_to("WAIT FOR PLATFORM");self.actions+=1
            return ("F",)
        if not f.floor:raise Halt("No supported foreground floor corridor")
        if self.moves%3==0:
            if self.measure is not None and size<self.measure*1.015:raise Halt("No visible approach progress")
            self.measure=size
        if self.phase=="APPROACH" and size>.14:raise Halt("Platform close; no actionable call panel")
        if self.phase=="ENTER":
            if self.enter_moves>=6:raise Halt("Entry pulse limit; console not corroborated")
            self.enter_moves+=1
        self.moves+=1;self.actions+=1
        return ("W",)

import cv2
import numpy as np
from PIL import Image

def scene(image):
    return np.asarray(image.convert("L").resize((320,150),Image.Resampling.BILINEAR),dtype=np.float32)[38:138,32:288].copy()

def stationary(a,b):
    if np.array_equal(a,b):return True
    if min(a.std(),b.std())<3:return False
    (dx,dy),strength=cv2.phaseCorrelate(a,b)
    if strength<.25 or abs(dx)>1.8 or abs(dy)>2:return False
    aligned=cv2.warpAffine(b,np.float32([[1,0,-dx],[0,1,-dy]]),(a.shape[1],a.shape[0]),borderMode=cv2.BORDER_REPLICATE)
    diff=abs(a-aligned)
    return diff.mean()<3 and np.mean(diff>16)<.045

class Consensus:
    def __init__(self):
        self.anchor=None;self.last=None
    def feed(self,seq,stamp,now,position,value,pixels):
        if self.last and (seq<=self.last[0] or stamp<=self.last[1]):
            self.anchor=None;return None
        if self.last and stamp-self.last[1]>.8:self.anchor=None
        self.last=seq,stamp
        if position is None or not 0<=now-stamp<.35:
            self.anchor=None;return None
        if self.anchor:
            start,loc,first,base=self.anchor
            if stamp-start>2.0 or max(abs(x-y) for x,y in zip(position,loc))>.009 or not stationary(base,pixels):
                self.anchor=None
            elif value is not None:
                if abs(first-value)>.15:
                    self.anchor=None;return None
                return (first+value)/2
        if value is not None:self.anchor=stamp,position,value,pixels
        return None

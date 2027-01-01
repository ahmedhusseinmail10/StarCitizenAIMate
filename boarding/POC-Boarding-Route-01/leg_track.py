"""Short-baseline tracking of the shaft and foot in the cropped game client."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

SIZE=(1700,904)
SIFT=cv2.SIFT_create(contrastThreshold=.012)
# Verified front-leg regions on the previously recognized intermediate view.
BOXES=np.float32([[854,403,938,489],[776,519,1032,559]])
CENTER=np.float32([904,540])

def gray(im):
    return cv2.resize(np.asarray(im.convert("L")),SIZE,interpolation=cv2.INTER_AREA)

def sample(pixels,boxes):
    mask=np.zeros_like(pixels)
    for left,top,right,bottom in boxes.astype(int):
        cv2.rectangle(mask,(left,top),(right,bottom),255,-1)
    keys,desc=SIFT.detectAndCompute(pixels,mask)
    return np.float32([k.pt for k in keys]),desc

@lru_cache(1)
def initial():
    with Image.open(Path(__file__).with_name("AIMate-boarding-hidtl_zk.png")) as im:
        pts,desc=sample(gray(im),BOXES)
    return pts,desc,BOXES,CENTER,1.

@lru_cache(1)
def restart_reference():
    # Oblique approach: the ELEVATOR pin sits to the right of the actual foot.
    boxes=np.float32([[845,451,966,564],[766,574,1064,633]])
    with Image.open(Path(__file__).with_name("front-leg-restart.jpg")) as im:
        pts,desc=sample(gray(im),boxes)
    return pts,desc,boxes,np.float32([912,600]),1.

@lru_cache(1)
def approach_reference():
    # Shaft and striped foot on the actual view that used to trigger the
    # side search early. Both regions exclude the wall and floor markings.
    boxes=np.float32([[704,465,822,600],[653,612,875,676]])
    with Image.open(Path(__file__).with_name("approach-before-call.jpg")) as im:
        pts,desc=sample(gray(im),boxes)
    return pts,desc,boxes,np.float32([763,641]),1.

class LegTrack:
    def __init__(self):
        self.state=initial()
        self.scale_reference=initial.__name__
        self.locked=False
        self.reacquired=False

    def observe(self,im):
        self.reacquired=False
        pixels=gray(im)
        keys,current=SIFT.detectAndCompute(pixels[:,400:1300],None)
        if current is None or len(current)<2:return
        fit=self._match(im,pixels,keys,current,self.state)
        if fit:return fit
        # A turn or a new angle can reveal different details on the same
        # gear. Reacquire against the saved views only with a fresh word
        # above a separately matched shaft and foot.
        had_lock=self.locked
        for reference in (restart_reference,approach_reference,initial):
            state=reference()
            if state is self.state:continue
            fit=self._match(im,pixels,keys,current,state,require_marker=True)
            if fit:
                self.reacquired=had_lock
                self.scale_reference=reference.__name__
                return fit

    def _match(self,im,pixels,keys,current,state,require_marker=False):
        from leg import raster, word_match, references
        pts,desc,boxes,center,total=state
        pairs=cv2.BFMatcher().knnMatch(desc,current,k=2)
        good={a.trainIdx:a for a,b in pairs if a.distance<.73*b.distance}
        if len(good)<12:return
        src=pts[[m.queryIdx for m in good.values()]]
        dst=np.float32([keys[m.trainIdx].pt for m in good.values()])+[400,0]
        mat,mask=cv2.estimateAffinePartial2D(src,dst,method=cv2.RANSAC,ransacReprojThreshold=3)
        if mat is None:return
        supported=src[mask.ravel()>0]
        if len(supported)<max(12,.65*len(src)):return
        for x,y,r,b in boxes:
            group=supported[(supported[:,1]>=y)&(supported[:,1]<=b)]
            if len(group)<4 or np.ptp(group[:,0])<.20*(r-x):return
        scale=np.linalg.norm(mat[:,0])
        if not .77<scale<1.40 or mat[0,0]<=0 or abs(mat[1,0])>.12*scale:return
        def project(p):return np.asarray(p)@mat[:,:2].T+mat[:,2]
        c=project(center)
        newboxes=project(boxes.reshape(-1,2)).reshape(-1,4)
        quality,mx,my,_=word_match(raster(im),references())
        if not .28<c[0]/1700<.72 or newboxes.min()<0 or newboxes[:,3].max()>904:return
        if require_marker or not self.locked or quality>=.75:
            if quality<.68 or abs(mx-c[0]/1700)>.13 or my>=c[1]/904:return
        elif abs(c[0]-center[0])>115 or abs(c[1]-center[1])>145:return
        newpts,newdesc=sample(pixels,newboxes)
        if newdesc is None or len(newpts)<12:return
        self.state=newpts,newdesc,newboxes,c,total*scale
        self.locked=True
        return ("tracked",c[0]/1700,total*scale,len(supported),len(src),c[1]/904)

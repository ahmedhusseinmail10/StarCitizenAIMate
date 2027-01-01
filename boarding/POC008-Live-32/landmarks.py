"""Match distinctive stationary lower-view patches independently in local search windows."""
import cv2
import numpy as np
from PIL import Image

def lower(image):
    small=image.convert("L").resize((800,450),Image.Resampling.BILINEAR)
    return np.asarray(small)[260:415,90:710].copy()

def landmarks(ref,cur):
    offsets=[]
    mask=np.zeros_like(ref)
    mask[38:-38,38:-38]=255
    points=cv2.goodFeaturesToTrack(ref,70,.008,18,mask=mask,blockSize=7)
    if points is None:return 0,None
    for x,y in points.reshape(-1,2).round().astype(int):
        patch=ref[y-10:y+11,x-10:x+11]
        if patch.std()<5:continue
        score=cv2.matchTemplate(cur[y-37:y+38,x-37:x+38],patch,cv2.TM_CCOEFF_NORMED)
        _,best,_,(u,v)=cv2.minMaxLoc(score)
        score[max(0,v-4):v+5,max(0,u-4):u+5]=-1
        if best>=.82 and best-score.max()>.045:
            offsets.append((u-27,v-27))
    if len(offsets)<3:return len(offsets),None
    return len(offsets),float(np.median(np.linalg.norm(offsets,axis=1)))
def progressed(before,after,drift,shift):
    return shift is not None and .5<=before-after<=9 and shift>=drift+1

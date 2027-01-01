from PIL import Image
import numpy as np
from local_step import local_step

def short_step(image,mask):
    ok,detail=local_step(mask)
    if ok or "uncertain nearby" not in detail:return ok,detail
    h,w=mask.shape
    l,r=int(w*.45),int(w*.55);top,bot=int(h*.82),int(h*.93)
    yy,xx=np.where(mask[top:bot,l:r]!=1);yy+=top;xx+=l
    # Core stays entirely classified as floor. Only consider one outer margin.
    if np.all(xx>=r-3):side=1
    elif np.all(xx<l+3):side=-1
    else:return False,"uncertainty inside travel core or on both sides"
    if len(yy)>24 or len(np.unique(yy))!=yy.max()-yy.min()+1:return False,"broad or disconnected margin"
    gray=np.asarray(image.convert("L").resize((w,h),Image.Resampling.BILINEAR),dtype=float)
    prev=None
    for y in range(int(yy.min())-4,int(yy.max())+1):
        row=gray[y] if side==1 else gray[y,::-1]
        edge=r if side==1 else w-l
        floor=np.median(row[edge-18:edge-8])
        if np.ptp(row[edge-18:edge-8])>12:return False,"abrupt edge on supported side"
        indices=np.flatnonzero(row[edge-12:edge+31]>floor+17)+edge-12
        if len(indices)==0 and y==yy.max() and prev is not None and np.ptp(row[edge-12:edge+31])<12:
            start,end=prev
        else:
            if len(indices)<4 or len(indices)>24 or np.any(np.diff(indices)!=1):return False,"no bounded continuous marking"
            start,end=indices[0],indices[-1]
            if start<edge-8 or end>edge+25 or abs(np.median(row[end+2:end+7])-floor)>10:return False,"different surfaces at marking edges"
            if prev and max(abs(start-prev[0]),abs(end-prev[1]))>2:return False,"abrupt marking profile"
        points=xx[yy==y];points=points if side==1 else w-1-points
        if np.any((points<start-2)|(points>end+2)):return False,"unknown outside visible marking"
        prev=start,end
    return True,"supported central path; paint-like outer margin; "+detail

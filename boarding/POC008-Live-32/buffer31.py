import numpy as np
from PIL import Image
from margin29 import short_step

def buffered_step(image,mask,mark,box):
    ok,desc=short_step(image,mask)
    if ok or not desc.startswith("non-floor in path") or not box:return ok,desc,False
    h,w=mask.shape;l,r=int(.46*w),int(.54*w);t,b=int(.68*h),int(.82*h)
    buffer=int(.78*h)
    if not np.all(mask[buffer:int(.93*h),int(.45*w):int(.55*w)]==1):
        return False,"stopping buffer or nearby floor unsupported",False
    ys,xs=np.where(mask[t:b,l:r]==0);ys+=t;xs+=l
    if not 1<=len(xs)<=4 or ys.max()-ys.min()>1 or xs.max()-xs.min()>3 or ys.max()>buffer-7:
        return False,"non-floor outside limited distant patch",False
    iw,ih=image.size;left,top,right,bottom=box;ht=bottom-top
    for x,y in zip(xs,ys):
        cx=(x+.5)*iw/w;cy=(y+.5)*ih/h
        if abs(cx-mark[0]*iw)>(right-left)*.50 or not bottom<=cy<=bottom+2.6*ht:
            return False,"non-floor not associated with current range label",False
        px=image.crop((round(x*iw/w),round(y*ih/h),round((x+1)*iw/w),round((y+1)*ih/h)))
        a=np.asarray(px,dtype=np.int16)
        if ((a[:,:,2]-a[:,:,0]>25)&(a[:,:,1]-a[:,:,0]>15)).mean()<.20:
            return False,"flagged patch lacks HUD coloration",False
    lum=np.asarray(image.convert("L").resize((w,h),Image.Resampling.BILINEAR),float)
    core=lum[buffer:int(.93*h),int(.46*w):int(.54*w)]
    if np.max(np.abs(np.diff(core,axis=0)))>16:return False,"visible edge in stopping buffer",False
    return True,f"{len(xs)} unresolved distant HUD-overlap cells; {b-buffer} rows of supported buffer",True

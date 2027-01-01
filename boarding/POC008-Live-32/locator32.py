from pathlib import Path
import numpy as np,cv2
from PIL import Image,ImageOps

def locate(image,ocr,name_box):
    # Search the full vertical extent of the forward bearing. Colour selects OCR
    # regions only; never identify a target from hue or position.
    w,h=image.size;x0=round(.36*w);x1=round(.64*w)
    arr=np.asarray(image.crop((x0,0,x1,h)).convert("RGB"),dtype=np.int16)
    r,g,b=arr[:,:,0],arr[:,:,1],arr[:,:,2]
    ink=((b-r>42)&(g-r>24)&(g>78)).astype(np.uint8)*255
    merged=cv2.dilate(ink,np.ones((3,12),np.uint8))
    count,_,stats,_=cv2.connectedComponentsWithStats(merged)
    proposals=[]
    for x,y,ww,hh,n in stats[1:]:
        if 88<=ww<=245 and 9<=hh<=41:
            proposals.append((max(0,x-13),max(0,y-7),min(x1-x0,x+ww+13),min(h,y+hh+7)))
    if len(proposals)>18:return None,"too many label regions"
    found=[]
    for l,t,r,b in proposals:
        patch=Image.fromarray(255-ink[t:b,l:r]).resize(((r-l)*3,(b-t)*3),Image.Resampling.BICUBIC)
        words=ocr.words(patch)
        decoded=[dict(row,box=[v/3 for v in row["box"]]) for row in words]
        loc=name_box(decoded)
        if loc:
            found.append(tuple(round(v)+(l+x0 if i%2==0 else t) for i,v in enumerate(loc)))
    return (found[0] if len(found)==1 else None),f"{len(proposals)} colour regions; {len(found)} exact names"

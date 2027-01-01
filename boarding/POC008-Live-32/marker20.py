import re
import cv2
import numpy as np
from PIL import Image,ImageOps

def name_box(words):
    boxes=[]
    for a in words:
        if a["word"].upper()!="RSI":continue
        for b in words:
            if b["word"].upper()!="PERSEUS":continue
            l,t,r,d=a["box"];x,y,z,v=b["box"]
            if abs(t-y)<8 and 0<=x-r<=30:boxes.append((l,min(t,y),z,max(d,v)))
    return boxes[0] if len(boxes)==1 else None

def meters(words,width,height):
    found=[]
    for row in words:
        raw=row["word"].strip()
        if re.fullmatch(r"[0-9]{1,3}([.,][0-9])?",raw):
            x,y,r,b=row["box"]
            units=[s for s in words if s["word"].lower()=="m" and abs(s["box"][1]-y)<10 and 0<=s["box"][0]-r<20]
            if len(units)==1:raw+="m"
        m=re.fullmatch(r"([0-9]{1,3}[.,][0-9])m",raw,re.I)
        if m:
            l,t,r,b=row["box"]
            if l>1 and r<width-1 and b<height-1 and abs((l+r)/2-width/2)<width*.24:
                found.append(float(m[1].replace(",",".")))
    return found[0] if len(found)==1 else None

def match(box,image,templ):
    x,y,r,b=box
    patch=np.asarray(image.crop((x,y,r,b)))
    scores=cv2.matchTemplate(patch,templ,cv2.TM_CCOEFF_NORMED)
    _,peak,_,(u,v)=cv2.minMaxLoc(scores)
    scores[max(0,v-5):v+6,max(0,u-8):u+9]=-1
    if peak<.83 or peak-scores.max()<.06:return None
    h,w=templ.shape
    return x+u,y+v,x+u+w,y+v+h

def allowed(stamp,now):
    return 0<=now-stamp<.35

class Reader:
    def __init__(self):
        self.box=None;self.template=None;self.count=0;self.reason=""
    def read(self,image,ret,ocr):
        self.count+=1
        gray=image.convert("L");w,h=image.size;box=None
        if self.box:
            l,t,r,b=self.box
            search=(max(0,l-145),max(0,t-100),min(w,r+145),min(h,b+100))
            box=match(search,gray,self.template)
        if box is None:
            from locator32 import locate
            box,reason=locate(image,ocr,name_box)
            if box is None:
                self.reason=reason
                return None
            self.template=np.array(gray.crop(box))
            if min(self.template.shape)<5 or self.template.std()<7:
                self.template=None;self.box=None;self.reason="indistinct name template";return None
            method="named OCR"
        else:method="fresh name-template match"
        self.box=box;l,t,r,b=box;cx=(l+r)//2;ht=b-t
        region=(max(0,cx-max(65,(r-l)//2)),max(0,b-1),min(w,cx+max(65,(r-l)//2)),min(h,b+max(46,int(2.4*ht))))
        patch=gray.crop(region).resize(((region[2]-region[0])*3,(region[3]-region[1])*3),Image.Resampling.BICUBIC)
        patch=ImageOps.autocontrast(patch)
        if self.count%2==0:patch=ImageOps.invert(patch)
        words=ocr.words(patch);value=meters(words,*patch.size)
        if value is None:
            from range_filter import destripe
            clean=destripe(patch)
            extra=ocr.words(clean);value=meters(extra,*clean.size);words+=extra
        if value is None:
            retry=gray.crop(region).resize(patch.size,Image.Resampling.BICUBIC)
            retry=ImageOps.invert(retry.point(lambda v:255 if v>=160 else 0))
            second=ocr.words(retry);value=meters(second,*retry.size)
            words=words+second
        self.reason=f"{method}; range tokens "+repr([r['word'] for r in words])[:120]
        if value is None:return None
        return cx/w,(t+b)/(2*h),value

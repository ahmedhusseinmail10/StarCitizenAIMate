"""Register the observed sloped DOWN panel. A clipped match can guide aim only."""
from pathlib import Path
import cv2,numpy as np
from PIL import Image
from hashlib import sha256

def intensity(pic):
    rgb=np.asarray(pic.convert('RGB'))
    return rgb[:,:,2].copy()

class Panel:
    def __init__(self):
        img=Image.open(Path(__file__).with_name('old-panel-full.png'))
        # Rectified inspection reads DOWN. The aim point is on its illuminated face.
        self.bank=[]
        for angle in (-14,0,14):
            for scale in (.84,1.,1.17):
                mat=cv2.getRotationMatrix2D((146,136),angle,scale)
                scene=cv2.warpAffine(intensity(img),mat,(310,265))
                for name,box in [('full',(88,63,241,187)),('lower',(97,137,164,180))]:
                    x,y,r,b=box
                    if name=='lower' and (angle or scale!=1.):continue
                    patch=scene[y:b,x:r]
                    self.bank.append((name,cv2.resize(patch,None,fx=.5,fy=.5),x,y,r,b,scene))
    def locate(self,pic):
        if pic.size!=(3840,1564):return None
        half=intensity(pic.resize((1920,782),Image.Resampling.BILINEAR))
        # Limit search to the center/right upper play view. Excludes the key legend.
        region=half[:470,590:1610]
        # Search only neighborhoods of bright blue/white pixels, once at quarter scale.
        sm=cv2.resize(region,None,fx=.5,fy=.5)
        hits=[]
        for name,patch,x,y,r,b,scene in self.bank:
            tiny=cv2.resize(patch,None,fx=.5,fy=.5)
            scores=cv2.matchTemplate(sm,tiny,cv2.TM_CCOEFF_NORMED)
            for _ in range(2):
                _,v,_,(cx,cy)=cv2.minMaxLoc(scores)
                if v<.68:break
                scores[max(0,cy-9):cy+10,max(0,cx-12):cx+13]=-1
                l=max(0,cx*2-3);t=max(0,cy*2-3)
                fine=region[t:cy*2+patch.shape[0]+5,l:cx*2+patch.shape[1]+5]
                if fine.shape[0]<patch.shape[0] or fine.shape[1]<patch.shape[1]:continue
                _,v,_,(fx,fy)=cv2.minMaxLoc(cv2.matchTemplate(fine,patch,cv2.TM_CCOEFF_NORMED))
                if v<(.77 if name=='full' else .87):continue
                ox=2*(590+l+fx)-x;oy=2*(t+fy)-y
                if name=='lower' and oy+63>=0:continue
                if name=='full':
                    # Confirm the word region separately from the bright face.
                    qx,qy=(ox+196)//2,(oy+62)//2
                    word=half[qy:qy+29,qx:qx+24]
                    tpl=cv2.resize(scene[62:120,196:244],(24,29))
                    if word.shape!=tpl.shape or cv2.matchTemplate(word,tpl,cv2.TM_CCOEFF_NORMED).item()<.57:continue
                hits.append((name,v,ox+146,oy+136))
        if not hits:return None
        best=max(hits,key=lambda h:(h[0]=='full',h[1]))
        if any(np.hypot(h[2]-best[2],h[3]-best[3])>24 for h in hits):return None
        return best

def alignment(hit,ret):
    if not hit:return 'halt',0,0
    mode,quality,x,y=hit
    dx,dy=x-ret[0],y-ret[1]
    # Central disk lies inside the blue bezel, including in the oblique view.
    if mode=='full' and np.hypot(dx,dy)<=16:return 'F',0,0
    return 'aim',int(np.clip(round(dx*.19),-55,55)),int(np.clip(round(dy*.19),-40,40))

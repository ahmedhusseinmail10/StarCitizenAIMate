"""Narrow exception for a transverse paint-like band in otherwise supported floor."""
import numpy as np
from PIL import Image
from approach import corridor

def classify(image,mask):
    normal,fractions=corridor(mask);h,w=mask.shape
    a,b=int(h*.68),int(h*.87);l,r=int(w*.46),int(w*.54)
    lane=mask[a:b,l:r]
    if (lane==0).any():return False,fractions,"explicit non-floor"
    if normal:return True,fractions,"ordinary corridor"
    rows=np.flatnonzero((lane!=1).any(axis=1))+a
    if len(rows)==0 or rows[-1]-rows[0]>5:return False,fractions,"broad or separated unknown"
    mid=int(np.median(rows))
    # Require floor on both sides across a wider area, including the near side.
    wider=mask[:,l-5:r+5]
    if min((wider[mid-9:mid-4]==1).mean(),(wider[mid+5:mid+10]==1).mean())<.95:
        return False,fractions,"unsupported sides"
    im=np.asarray(image.convert("L").resize((w,h),Image.Resampling.BILINEAR),dtype=float)
    field=im[:,int(w*.22):int(w*.78)]
    top=np.median(field[mid-9:mid-4],axis=0);bottom=np.median(field[mid+5:mid+10],axis=0)
    if np.quantile(abs(top-bottom),.9)>15:return False,fractions,"different surfaces across band"
    band=field[mid-4:mid+5]-np.maximum(top,bottom)
    peak=band.argmax(axis=0)
    if (band.max(axis=0)>24).mean()<.95 or np.quantile(peak,.95)-np.quantile(peak,.05)>2:
        return False,fractions,"no continuous narrow transverse stripe"
    thickness=(band>20).sum(axis=0)
    if np.quantile(thickness,.95)>5 or np.quantile(thickness,.05)<1:return False,fractions,"stripe thickness inconsistent"
    return True,fractions,"paint-like stripe with supported sides"

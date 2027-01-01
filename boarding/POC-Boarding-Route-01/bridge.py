import cv2
import numpy as np
from pathlib import Path
from functools import lru_cache

@lru_cache(1)
def model():
    sift=cv2.SIFT_create(contrastThreshold=.018)
    im=cv2.imread(str(Path(__file__).with_name("middle.png")),0)
    im=cv2.resize(im,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
    mask=np.zeros_like(im)
    mask[65:225,160:279]=255
    mask[236:313,120:335]=255
    kp,desc=sift.detectAndCompute(im,mask)
    return sift,np.float32([k.pt for k in kp]),desc

def bridge(im,x,y):
    sift,points,desc=model()
    w,h=im.size
    region=(int(max(0,x-.23)*w),int(max(0,y-.03)*h),int(min(1,x+.23)*w),h)
    target=cv2.resize(np.asarray(im.crop(region).convert("L")),None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
    keys,d=sift.detectAndCompute(target,None)
    if d is None or len(d)<2:return
    matches=cv2.BFMatcher().knnMatch(desc,d,k=2)
    good={a.trainIdx:a for a,b in matches if a.distance<.73*b.distance}
    if len(good)<12:return
    a=points[[v.queryIdx for v in good.values()]]
    b=np.float32([keys[v.trainIdx].pt for v in good.values()])
    mat,mask=cv2.estimateAffinePartial2D(a,b,method=cv2.RANSAC,ransacReprojThreshold=4)
    if mat is None:return
    accepted=a[mask.ravel()>0]
    if len(accepted)<12 or len(accepted)<len(a)*.62 or sum(accepted[:,1]<218)<3 or sum(accepted[:,1]>236)<4:return
    scale=np.linalg.norm(mat[:,0])*3840/w
    if abs(mat[1,0])>.16*scale or not .65<scale<2.6:return
    foot=mat@np.array([224,284,1])
    fx=(2*foot[0]+region[0])/w
    fy=(2*foot[1]+region[1])/h
    if abs(fx-x)>.11 or fy<y+.09:return
    return ('near' if scale>=1.64 else 'middle',fx,float(scale),len(accepted),len(a),round(fy,3))

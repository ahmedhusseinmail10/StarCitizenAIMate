import cv2
import numpy as np
from PIL import Image
from floor23 import classify

def lane(mask):
    h,w=mask.shape
    return (int(w*.46),int(h*.68),int(w*.54),int(h*.87))

def surveyable(image,mask,marker):
    l,t,r,b=lane(mask);h,w=mask.shape;zone=mask[t:b,l:r]
    if (zone==0).any() or not (zone==255).any() or (zone[round(len(zone)*.42):]!=1).any():return False
    _,labels=cv2.connectedComponents((mask==255).astype("uint8"))
    ids=np.unique(labels[t:b,l:r][zone==255])
    x,y=round(marker[0]*w),round(marker[1]*h)
    if len(ids)!=1 or not (0<=y<t and 0<=x<w and labels[y,x]==ids[0]):return False
    # A distinct raised-looking edge or brightness step within the lane vetoes the survey.
    a=np.asarray(image.convert("L").resize((w,h),Image.Resampling.BILINEAR)).astype(float)
    band=a[t:b,l:r]
    return np.ptp(band)<28 and np.max(np.abs(np.diff(band,axis=0)))<12

def thumbnail(image):
    return np.array(image.convert("L").resize((960,400),Image.Resampling.BILINEAR))

def projected_support(old,new,mask):
    # Distributed correspondences on the lower scene around the *original* corridor.
    roi=np.zeros_like(old);roi[208:385,120:840]=255
    pts=cv2.goodFeaturesToTrack(old,320,.004,8,mask=roi)
    if pts is None or len(pts)<18:return False
    nxt,ok,_=cv2.calcOpticalFlowPyrLK(old,new,pts,None)
    if nxt is None:return False
    back,k,_=cv2.calcOpticalFlowPyrLK(new,old,nxt,None)
    if back is None:return False
    good=ok.ravel().astype(bool)&k.ravel().astype(bool)&(np.linalg.norm(back-pts,axis=2).ravel()<.8)
    p=pts.reshape(-1,2)[good];q=nxt.reshape(-1,2)[good]
    if len(p)<18:return False
    H,inliers=cv2.findHomography(p,q,cv2.RANSAC,1.25)
    if H is None:return False
    p=p[inliers.ravel().astype(bool)]
    corners=np.float32([[441,272],[519,272],[519,348],[441,348]])
    if len(p)<18 or any(cv2.pointPolygonTest(cv2.convexHull(p),tuple(map(float,c)),False)<0 for c in corners):return False
    actual=cv2.perspectiveTransform(corners[None],H)[0]
    if not np.isfinite(actual).all() or np.max(abs(actual-corners))>70:return False
    h,w=mask.shape;poly=np.round(actual*[w/960,h/400]).astype(np.int32)
    region=np.zeros_like(mask);cv2.fillConvexPoly(region,poly,1)
    region=cv2.dilate(region,np.ones((3,3),np.uint8))
    return bool((mask[region!=0]==1).all())

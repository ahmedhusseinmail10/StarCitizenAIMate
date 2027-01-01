import cv2
import numpy as np

def corridor(mask):
    h,w=mask.shape
    lane=mask[int(h*.68):int(h*.87),int(w*.46):int(w*.54)]
    fractions=[float((stripe==1).mean()) for stripe in np.array_split(lane,3)]
    return min(fractions)>=.65,fractions

def decrease(before,after):
    return .45<=before-after<=4.

def displacement(a,b):
    orb=cv2.ORB_create(nfeatures=350,edgeThreshold=10,fastThreshold=9)
    x,d=orb.detectAndCompute(a,None);y,e=orb.detectAndCompute(b,None)
    if d is None or e is None or len(e)<2:return 0,None
    pairs=cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(d,e,k=2)
    good=[m for m,n in pairs if m.distance<.72*n.distance]
    if len(good)<5:return len(good),None
    p=np.float32([x[m.queryIdx].pt for m in good]);q=np.float32([y[m.trainIdx].pt for m in good])
    _,mask=cv2.estimateAffinePartial2D(p,q,method=cv2.RANSAC,ransacReprojThreshold=2.)
    if mask is None:return 0,None
    keep=mask.ravel().astype(bool);n=int(keep.sum())
    return n,float(np.median(np.linalg.norm((p-q)[keep],axis=1))) if n>=5 else None

def expansion(a,b):
    orb=cv2.ORB_create(nfeatures=650,edgeThreshold=9,fastThreshold=8)
    x,d=orb.detectAndCompute(a,None);y,e=orb.detectAndCompute(b,None)
    if d is None or e is None or len(e)<2:return False
    pairs=cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(d,e,k=2)
    good=[m for pair in pairs if len(pair)==2 for m,n in [pair] if m.distance<.68*n.distance]
    if len(good)<16:return False
    p=np.float32([x[m.queryIdx].pt for m in good]);q=np.float32([y[m.trainIdx].pt for m in good])
    model,mask=cv2.estimateAffinePartial2D(p,q,method=cv2.RANSAC,ransacReprojThreshold=1.8)
    if model is None:return False
    keep=mask.ravel().astype(bool);p=p[keep];q=q[keep]
    if len(p)<16 or len(p)<.7*len(good) or np.ptp(p[:,0])<a.shape[1]*.42:return False
    # Forward-motion signature across both sides of the lower image, excluding pans.
    delta=q-p;left=p[:,0]<a.shape[1]*.45;right=p[:,0]>a.shape[1]*.55
    return (left.sum()>=4 and right.sum()>=4 and 1.014<model[0,0]<1.22 and abs(model[1,0])<.016
            and np.median(delta[left,0])<-.8 and np.median(delta[right,0])>.8 and np.median(delta[:,1])>1)

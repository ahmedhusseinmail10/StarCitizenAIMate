"""Identify the striped foot and the upper leg together when the HUD word leaves view."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


@lru_cache(1)
def leg_model():
    image = cv2.imread(str(Path(__file__).with_name("high-marker.png")), 0)
    image = cv2.resize(image, (1920, 1020), interpolation=cv2.INTER_AREA)
    mask = np.zeros_like(image)
    # Native 116-pixel top crop, normalized to 1920 wide. Exclude background and HUD.
    mask[90:294, 816:934] = 255
    mask[330:402, 752:1008] = 255
    detector = cv2.SIFT_create(contrastThreshold=.014)
    keys, descriptors = detector.detectAndCompute(image, mask)
    return detector, np.float32([k.pt for k in keys]), descriptors


def structure(im):
    detector, points, descriptors = leg_model()
    pixels = cv2.resize(np.asarray(im.convert("L")), (1920, 1020), interpolation=cv2.INTER_AREA)
    crop = pixels[:, 490:1430]
    keys, current = detector.detectAndCompute(crop, None)
    if current is None or len(current) < 2:
        return None
    pairs = cv2.BFMatcher().knnMatch(descriptors, current, k=2)
    matches = {a.trainIdx: a for a,b in pairs if a.distance < .72*b.distance}
    if len(matches) < 16:
        return None
    src = points[[m.queryIdx for m in matches.values()]]
    dst = np.float32([keys[m.trainIdx].pt for m in matches.values()])
    mat, mask = cv2.estimateAffinePartial2D(src, dst, ransacReprojThreshold=2.5)
    if mat is None:
        return None
    support = src[mask.ravel().astype(bool)]
    if (len(support) < max(16,.68*len(matches)) or sum(support[:,1]<294)<4
            or sum(support[:,1]>=330)<6 or np.ptp(support[:,0])<76):
        return None
    scale = np.linalg.norm(mat[:,0])
    x,y = mat @ [878,380,1]
    center = (x+490)/1920
    if not (.75<scale<2.45 and abs(mat[1,0])<.12*scale and mat[0,0]>0
            and .34<center<.66 and .12<y/1020<.96):
        return None
    # Use the existing middle-leg reference's scale units.
    ratio = scale*1.075
    return ("near" if ratio>=1.64 else "middle",center,ratio,len(support),len(matches),y/1020)


def reacquire(im):
    # Independently stored middle-leg and later close-leg views cover different scales.
    from bridge import bridge
    fit = bridge(im, .5, 0)
    if fit and fit[3] >= 18 and fit[3] >= .75 * fit[4]:
        return fit
    return structure(im)

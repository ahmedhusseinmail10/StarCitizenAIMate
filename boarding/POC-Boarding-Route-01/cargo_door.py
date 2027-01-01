"""Locate the cargo-room exit from the ladder, PERSEUS wall lettering and jambs."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from turret_checkpoints import Landmark, features


@lru_cache(2)
def disconnect_patches(error_code="30028"):
    with Image.open(Path(__file__).with_name(f"network-error-{error_code}.png")) as ref:
        rgb = np.asarray(ref.convert("RGB"))
    red = cv2.subtract(rgb[:, :, 0], rgb[:, :, 1])
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    samples = []
    for scale in (1., .9, 1.1):
        # The close icon animates separately from the stable NETWORK ERROR title.
        title = cv2.resize(red[:19, 25:], None, fx=scale, fy=scale)
        code = cv2.resize(red[2:17, 149:187], None, fx=scale, fy=scale)
        profiles = []
        # The captured dialog collapses its white body vertically while the title stays fixed.
        for vertical in (1., .8, .6):
            patches = [(round(124 * scale), round(2 * scale), code, True)]
            lines = ((26,175),(46,195)) if error_code == "30028" else ((26,170),(37,128))
            for y, right in lines:
                line = cv2.resize(gray[y:y + 11, 28:right], None, fx=scale, fy=vertical * scale)
                top = (26 + (y - 26) * vertical) * scale
                patches.append((round(3 * scale), round(top), line, False))
            profiles.append(patches)
        samples.append((title, profiles))
    return samples


def network_error_code(image, codes=("30028","30013")):
    """Read the specific centered network dialog even over a recognizable room."""
    if image.width < 320 or image.height < 160:
        return None
    bounds = (round(image.width * 310 / 960), round(image.height * 157 / 512),
              round(image.width * 650 / 960), round(image.height * 296 / 512))
    view = np.asarray(image.crop(bounds).convert("RGB").resize((340, 139), Image.Resampling.BILINEAR))
    red = cv2.subtract(view[:, :, 0], view[:, :, 1])
    if np.count_nonzero(red > 40) < 80:
        return None
    gray = cv2.cvtColor(view, cv2.COLOR_RGB2GRAY)
    for code in codes:
        if matches_disconnect(red, gray, disconnect_patches(code)):
            return code
    return None


def matches_disconnect(red, gray, samples):
    for title, profiles in samples:
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(red, title, cv2.TM_CCOEFF_NORMED))
        if score < .79:
            continue
        for profile in profiles:
            for left, top, ink, red_only in profile:
                height, width = ink.shape
                l, t = x + left, y + top
                channel = red if red_only else gray
                window = channel[max(0, t - 2):t + height + 2, max(0, l - 2):l + width + 2]
                if window.shape[0] < height or window.shape[1] < width:
                    break
                if cv2.matchTemplate(window, ink, cv2.TM_CCOEFF_NORMED).max() < .72:
                    break
            else:
                return True
    return False


def inactivity_disconnect(image):
    return network_error_code(image, ("30028",)) is not None


def gray_view(image):
    return np.asarray(image.convert("L").resize((960,512),Image.Resampling.BILINEAR))


# The three permanent features flank the moving door leaves, so they identify
# the doorway with the leaves either open or closed. Coordinates are in the
# 960-pixel reference view, clear of all HUD overlays.
LADDER = (216,101,272,271)
LETTERING = (632,230,724,259)
JAMBS = (371,148,559,277)


@lru_cache(1)
def reference():
    with Image.open(Path(__file__).with_name("room-inside.jpg")) as image:
        gray=gray_view(image)
    points,descriptors=features(gray,3500)
    x,y=points.T
    labels=np.zeros(len(points),dtype=np.uint8)
    for index,(l,t,r,b) in enumerate((LADDER,LETTERING,JAMBS),1):
        selected=(l<x)&(x<r)&(t<y)&(y<b)
        if index==3:
            selected &= (x<409)|(x>520)|(y<162)|(y>265)
        labels[selected]=index
    keep=labels>0
    return gray,points[keep],descriptors[keep],labels[keep]


def cargo_door(image):
    if image.width<320 or image.height<160:return None
    gray=gray_view(image)
    points,descriptors=features(gray,3500)
    if descriptors is None or len(descriptors)<2:return None
    ref,anchors,base,labels=reference()
    pairs={a.trainIdx:a for a,b in cv2.BFMatcher().knnMatch(base,descriptors,k=2)
           if a.distance<.77*b.distance}
    if len(pairs)<16:return None
    indices=[pair.queryIdx for pair in pairs.values()]
    dst=points[list(pairs)]
    mat,mask=cv2.findHomography(anchors[indices],dst,cv2.RANSAC,3.0)
    if mat is None:return None
    support=labels[indices][mask.ravel()!=0]
    if min(np.sum(support==i) for i in (1,2,3))<3 or len(support)<max(14,.36*len(pairs)):return None

    marks=np.float32([[[467,214],[381,213],[551,213],[467,155],[467,271]]])
    aim,left,right,top,bottom=cv2.perspectiveTransform(marks,mat)[0]
    dx,dy=right-left,bottom-top
    scale=dx[0]/170
    if (not .50<scale<2.6 or abs(dx[1])>dx[0]*.22 or
            not .66*scale<dy[1]/116<1.5*scale or abs(dy[0])>.27*dy[1] or
            not 0<aim[0]<960 or not 0<aim[1]<512):
        return None

    aligned=cv2.warpPerspective(gray,mat,(960,512),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP)
    for l,t,r,b in (LADDER,LETTERING):
        original=ref[t:b,l:r]
        window=aligned[t-7:b+7,l-7:r+7]
        if cv2.matchTemplate(window,original,cv2.TM_CCOEFF_NORMED).max()<.58:return None
    return Landmark("cargo-room-door",float(aim[0]/960),float(aim[1]/512),float(scale),"cargo-room-door")

"""Perseus rear landing gear, measured in the saved XL hangar approach."""
from functools import lru_cache
import cv2
from PIL import Image
from leg import ROOT, best, patch, raster

SCALES=(.7,.8,.9,1.,1.1,1.2,1.3,1.4,1.55,1.7,1.9)

def half_size(image):
    return cv2.resize(image,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)

@lru_cache(1)
def foot_templates():
    with Image.open(ROOT/"far-overlap-handoff.jpg") as im:
        g=raster(im)
    # Metal shoes and the lower ends of the struts, below the docking labels.
    far=(patch(g,(.362,.572,.430,.623)),patch(g,(.732,.568,.795,.621)),.367)
    with Image.open(ROOT/"fb0036fb-6827-49dd-9f52-cb7e379c92ea.png") as im:
        g=raster(im)
    wide=(patch(g,(.157,.452,.29,.536)),patch(g,(.831,.452,.959,.531)),.671)
    with Image.open(ROOT/"rear-gear-head-on.jpg") as im:
        g=raster(im)
    centered=(patch(g,(.284,.343,.363,.458)),patch(g,(.635,.343,.714,.458)),.351)
    # Both flared struts and shoes at the change of perspective between
    # the first head-on view and the wide view under the hull.
    with Image.open(ROOT/"rear-struts-advancing.jpg") as im:
        g=raster(im)
    approaching=(g[248:306,266:391],g[249:305,895:1054],.538)
    return [(left,right,half_size(left),half_size(right),gap)
            for left,right,gap in (far,wide,centered,approaching)]

def confirm_foot(pixels,template,candidate):
    _,x,y,scale=candidate
    h,w=pixels.shape
    th,tw=template.shape
    dx=.018+tw*(scale+.14)/(2*w)
    dy=.027+th*(scale+.14)/(2*h)
    area=(max(0,x-dx),max(0,y-dy),min(1,x+dx),min(1,y+dy))
    return best(pixels,template,(scale-.12,scale-.06,scale,scale+.06,scale+.12),area)

@lru_cache(1)
def inner_shoes():
    # Inner heel and adjoining lower strut remain visible on each side as
    # the toes leave the view. Reference centers use the original whole shoes.
    views=(
        ("rear-56m.jpg",((457,268,494,301),(805,273,843,301)),(.378,.702),
         (1.85,2.,2.2,2.4,2.6,2.8,3.,3.2)),
        ("fb0036fb-6827-49dd-9f52-cb7e379c92ea.png",
         ((299,301,372,359),(971,297,1044,354)),(.224,.895),
         (.95,1.08,1.20,1.35,1.50,1.65)),
    )
    result=[]
    for name,boxes,centers,scales in views:
        with Image.open(ROOT/name) as im:
            g=raster(im)
        patches=[g[t:b,l:r] for l,t,r,b in boxes]
        anchors=[((l+r)/(2*g.shape[1]),(t+b)/(2*g.shape[0])) for l,t,r,b in boxes]
        result.append((patches,[half_size(p) for p in patches],anchors,centers,scales))
    return result

def pair_at_edges(g,small):
    for pieces,previews,anchors,centers,scales in inner_shoes():
        left=best(small,previews[0],scales,(0,.14,.29,.88))
        if left[0]<.73:continue
        right=best(small,previews[1],scales,(.71,.14,1,.88))
        if right[0]<.73 or abs(left[2]-right[2])>.05:continue
        a=confirm_foot(g,pieces[0],left)
        b=confirm_foot(g,pieces[1],right)
        if min(a[0],b[0])<.76 or max(a[0],b[0])<.84:continue
        scale=(a[3]+b[3])/2
        expected_width=(anchors[1][0]-anchors[0][0])*scale
        expected_rise=(anchors[1][1]-anchors[0][1])*scale
        if (abs(a[3]-b[3])>.16*scale or abs(b[2]-a[2]-expected_rise)>.025
                or abs((b[1]-a[1])/expected_width-1)>.13):
            continue
        # Report the same physical bearing and separation used by the
        # whole-shoe tracker, even if a shoe center moves outside the frame.
        left_center=a[1]+(centers[0]-anchors[0][0])*a[3]
        right_center=b[1]+(centers[1]-anchors[1][0])*b[3]
        return (left_center+right_center)/2,right_center-left_center

def rear_pair(im):
    g=raster(im)
    small=half_size(g)
    for left,right,small_left,small_right,reference_gap in foot_templates():
        a=best(small,small_left,SCALES,(0,.18,.59,.93))
        if a[0]<.59:continue
        b=best(small,small_right,SCALES,(.40,.18,1,.93))
        if b[0]<.59 or abs(a[2]-b[2])>.055:continue
        a=confirm_foot(g,left,a)
        b=confirm_foot(g,right,b)
        gap=b[1]-a[1]
        scale=(a[3]+b[3])/2
        if not (.24<gap<.96 and scale>0):continue
        gap_ratio=gap/(reference_gap*scale)
        # Two moderately strong shoes also identify the pair when their
        # baselines, apparent scales and separation all agree tightly.
        ordinary=(min(a[0],b[0])>=.63 and max(a[0],b[0])>=.79)
        balanced=(min(a[0],b[0])>=.74 and abs(a[2]-b[2])<.018
                  and abs(a[3]-b[3])<=.15*scale and .88<gap_ratio<1.14)
        if ((ordinary or balanced) and abs(a[2]-b[2])<.035
                and abs(a[3]-b[3])<=.22*scale and .77<gap_ratio<1.26):
            return (a[1]+b[1])/2,gap
    return pair_at_edges(g,small)

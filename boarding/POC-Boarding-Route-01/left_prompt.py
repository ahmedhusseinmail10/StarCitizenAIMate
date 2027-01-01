"""Match the illuminated F and adjacent DOWN lettering jointly in native pixels."""
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np

@lru_cache(1)
def source():
    ref=cv2.imread(str(Path(__file__).with_name("left-down-f.png")),0)
    sift=cv2.SIFT_create(contrastThreshold=.014)
    keys,desc=sift.detectAndCompute(ref,None)
    return sift,np.float32([k.pt for k in keys]),desc

def prompt(im):
    # Search around illuminated blue controls. Work in the reference scale so
    # Windows display size does not determine whether a call can be recognized.
    if im.width < 640 or im.height < 240:
        return None
    scale = 3840 / im.width
    small = np.asarray(im.convert("RGB").resize((960, round(im.height*scale/4))))
    red, green, blue = small.astype(np.int16).transpose(2, 0, 1)
    illuminated = ((blue-green > 6) & (blue-red > 20) &
                   (blue > 110) & (green > 65)).astype(np.uint8)
    height, width = illuminated.shape
    def clear_hud(a):
        h,w = a.shape
        a[:int(.32*h),:int(.19*w)] = 0
        a[:int(.13*h),int(.87*w):] = 0
        a[int(.76*h):,int(.79*w):] = 0
        a[int(.78*h):,:int(.10*w)] = 0
    clear_hud(illuminated)
    mask = cv2.dilate(illuminated, np.ones((5,5), np.uint8))
    contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    candidates = []
    for c in contours:
        x,y,w,h = cv2.boundingRect(c)
        if 7 <= w <= 100 and 6 <= h <= 90 and cv2.contourArea(c) >= 30:
            candidates.append((x+w/2, y+h/2))
    if not candidates:
        return None
    gray = np.asarray(im.convert("L")).copy()
    clear_hud(gray)
    for cx,cy in sorted(candidates, key=lambda xy: abs(xy[0]-width/2)):
        x0,y0 = max(0, int((cx-67)*4/scale)), max(0, int((cy-52)*4/scale))
        x1,y1 = min(im.width,int((cx+67)*4/scale)), min(im.height,int((cy+52)*4/scale))
        patch = gray[y0:y1, x0:x1]
        if scale != 1:
            patch = cv2.resize(patch, None, fx=scale, fy=scale)
        hit = grazing_prompt(patch) or match_panel(patch)
        if hit is not None:
            return x0+hit[0]/scale, y0+hit[1]/scale
    return None

def match_panel(crop):
    sift,points,ref=source()
    keys,desc=sift.detectAndCompute(crop,None)
    if desc is None or len(desc)<2:return None
    matches=[a for a,b in cv2.BFMatcher().knnMatch(ref,desc,k=2) if a.distance<.73*b.distance]
    if len(matches)<10:return None
    a=points[[m.queryIdx for m in matches]]
    b=np.float32([keys[m.trainIdx].pt for m in matches])
    mat,mask=cv2.estimateAffine2D(a,b,ransacReprojThreshold=2.5)
    if mat is None:return None
    selected=a[mask.ravel()>0]
    if len(selected)<max(10,.7*len(a)) or sum(selected[:,0]<56)<3 or sum(selected[:,0]>69)<4:return None
    scales=np.linalg.svd(mat[:,:2],compute_uv=False)
    if np.linalg.det(mat[:,:2])<=0 or min(scales)<.60 or max(scales)>1.65:return None
    x,y=mat@[104,65,1]
    return x,y

@lru_cache(1)
def grazing_templates():
    # Project the confirmed DOWN + F artwork as seen under the lift lip.
    ref=cv2.imread(str(Path(__file__).with_name("left-down-f.png")),0)
    source_corners=np.float32([[53,28],[132,59],[150,100],[75,70]])
    bezel=np.float32([[32,10],[83,20],[145,58],[93,46]])
    bank=[]
    for angle in (-9,0,9):
        for scale in (.82,1,1.22):
            warp=cv2.getRotationMatrix2D((75,31),angle,scale*.5)
            target=cv2.transform(bezel[None,:,:],warp)[0]+[-26,0]
            mat=cv2.getPerspectiveTransform(source_corners,target.astype(np.float32))
            tpl=cv2.warpPerspective(ref,mat,(104,68))
            def point(x,y):
                u,v=cv2.perspectiveTransform(np.float32([[[x,y]]]),mat)[0,0]
                return round(float(u)),round(float(v))
            bank.append((tpl,point(31,34),point(104,65)))
    right=cv2.imread(str(Path(__file__).with_name("right-down-f.png")),0)
    for angle in (0,-12,12):
        for scale in (1,.82,1.22):
            transform=cv2.getRotationMatrix2D((94,62),angle,scale*.5)
            transform[:,2]-=[39,20]
            tpl=cv2.warpAffine(right,transform,(116,84))
            word,letter=cv2.transform(np.float32([[[138,40],[76,65]]]),transform)[0]
            bank.append((tpl,tuple(np.rint(word).astype(int)),tuple(np.rint(letter).astype(int))))
    # The opposite control also has a more upright view. Its boxed F and
    # separately illuminated DOWN label both have to match.
    path=Path(__file__).resolve().parent.parent/"POC008-Live-83"/"old-panel-full.png"
    upright=cv2.imread(str(path),0)[40:210,65:260]
    for angle in (-10,0,10):
        for scale in (.82,1,1.2):
            transform=cv2.getRotationMatrix2D((98,85),angle,scale*.5)
            transform[:,2]-=[43,35]
            tpl=cv2.warpAffine(upright,transform,(112,100))
            word,letter=cv2.transform(np.float32([[[155,48],[82,94]]]),transform)[0]
            bank.append((tpl,tuple(np.rint(word).astype(int)),tuple(np.rint(letter).astype(int))))
    return bank

def grazing_prompt(gray):
    reduced=cv2.resize(gray,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
    for tpl,(wx,wy),(fx,fy) in grazing_templates():
        if any(t>r for t,r in zip(tpl.shape,reduced.shape)):continue
        scores=cv2.matchTemplate(reduced,tpl,cv2.TM_CCOEFF_NORMED)
        _,q,_,(x,y)=cv2.minMaxLoc(scores)
        if q<.80:continue
        candidate=reduced[y:y+tpl.shape[0],x:x+tpl.shape[1]]
        def part(cx,cy,rx,ry):
            rows=slice(max(0,cy-ry),cy+ry+1)
            cols=slice(max(0,cx-rx),cx+rx+1)
            return cv2.matchTemplate(candidate[rows,cols],tpl[rows,cols],cv2.TM_CCOEFF_NORMED).item()
        if part(wx,wy,10,7)>.77 and part(fx,fy,12,6)>.77:
            return 2*(x+fx),2*(y+fy)
    return edge_on_prompt(gray, reduced)


@lru_cache(1)
def edge_on_templates():
    # Corresponding bezel corners in the readable artwork and the two grazing
    # camera views. Project the labelled originals, including their lettering.
    faces = (
        ("left-down-f.png", [(54,28),(132,59),(150,100),(75,70)],
         [(117,81),(200,120),(225,152),(145,117)], slice(49,89)),
        ("left-down-f.png", [(54,28),(132,59),(150,100),(75,70)],
         [(109,49),(185,81),(207,108),(134,80)], slice(49,89)),
        ("left-down-f.png", [(54,28),(132,59),(150,100),(75,70)],
         [(151,69),(237,80),(283,101),(196,89)], slice(49,89)),
        ("left-down-f.png", [(54,28),(132,59),(150,100),(75,70)],
         [(141,65),(208,92),(242,121),(176,94)], slice(49,89)),
        ("right-down-f.png", [(13,112),(79,82),(141,24),(76,51)],
         [(71,136),(152,100),(205,62),(121,100)], slice(188,232)),
        ("right-down-f.png", [(13,112),(79,82),(141,24),(76,51)],
         [(64,109),(125,86),(169,57),(106,80)], slice(188,232)),
        # From the front leg the right panel first appears almost horizontal,
        # then tilts as the player approaches. The same DOWN artwork is visible.
        ("right-down-f.png", [(13,112),(79,82),(141,24),(76,51)],
         [(127.4,97.1),(96,86),(181.9,83.3),(222.9,94.4)], slice(188,232)),
        ("right-down-f.png", [(13,112),(79,82),(141,24),(76,51)],
         [(139.1,205.6),(215.4,168.6),(245.5,138.5),(166.5,175.8)], slice(188,232)),
    )
    canonical = np.float32([(100,50),(180,50),(180,130),(100,130)])
    bank = []
    for filename, original, observed, word_columns in faces:
        ref = cv2.imread(str(Path(__file__).with_name(filename)), cv2.IMREAD_GRAYSCALE)
        original, observed = np.float32(original), np.float32(observed)
        for angle in (-4, 0, 4):
            for scale in (.84, 1., 1.14):
                rotation = cv2.getRotationMatrix2D(tuple(observed.mean(axis=0).tolist()), angle, scale)
                corners = cv2.transform(observed[None], rotation)[0]
                warp = cv2.getPerspectiveTransform(original, corners)
                lettering = cv2.findNonZero(np.uint8(ref > 140)).astype(np.float32)
                extent = cv2.perspectiveTransform(lettering.reshape(-1,1,2), warp)[:,0]
                origin = np.floor(extent.min(axis=0)).astype(int) - 6
                size = np.ceil(extent.max(axis=0)).astype(int) - origin + 7
                corners -= origin
                warp = cv2.getPerspectiveTransform(original, corners)
                projected = cv2.warpPerspective(ref, warp, tuple(size.tolist()))
                # Compare the F strokes inside the bezel and the word outside
                # it separately, after undoing the skew of the observation.
                straighten = cv2.getPerspectiveTransform(corners, canonical)
                rectified = cv2.warpPerspective(projected, straighten, (244,152))
                reduced = cv2.resize(projected, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
                bank.append((reduced, straighten, rectified, word_columns, corners.mean(axis=0)))
    return bank


def edge_on_prompt(gray, reduced):
    for template, straighten, reference, word_columns, glyph in edge_on_templates():
        if any(t > r for t, r in zip(template.shape, reduced.shape)):
            continue
        scores = cv2.matchTemplate(reduced, template, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (x, y) = cv2.minMaxLoc(scores)
        if peak < .75:
            continue
        # A native-pixel change along the narrow dimension of a skewed panel
        # can cross an entire stroke. Refine the half-size template's location
        # with one common translation for the F and the word DOWN.
        for dx,dy in ((0,0),(1,1),(-1,-1),(1,2),(-1,-2),(2,1),(-2,-1),(0,1),(0,-1)):
            left,top=2*x+dx,2*y+dy
            if left<0 or top<0:continue
            seen=cv2.warpPerspective(gray[top:,left:],straighten,(244,152))
            for rows, cols in ((slice(66,116), slice(114,167)), (slice(48,133), word_columns)):
                sample, expected = seen[rows,cols], reference[rows,cols]
                if sample.max() < 90 or cv2.matchTemplate(sample, expected, cv2.TM_CCOEFF_NORMED).item() < .65:
                    break
            else:
                return left+glyph[0],top+glyph[1]
    return None

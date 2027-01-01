from pathlib import Path
from functools import lru_cache
import cv2
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parent
FILES=["fb0036fb-6827-49dd-9f52-cb7e379c92ea","a1e8ff69-3a85-4ee4-96ed-3738a57bb080"]
def raster(im):
    return cv2.resize(np.asarray(im.convert("L")),(1200,round(1200*im.height/im.width)),interpolation=cv2.INTER_AREA)

@lru_cache(1)
def upper_strut():
    with Image.open(ROOT/"approach-before-call.jpg") as image:
        return patch(raster(image),(.392,.46,.492,.556))

@lru_cache(1)
def close_strut_parts():
    with Image.open(ROOT/(FILES[1]+".png")) as image:
        close = raster(image)
    return tuple(patch(close, box) for box in (
        (.406, .515, .530, .586),  # band around the base of the upper strut
        (.083, .415, .170, .490),  # left vented plate
        (.748, .405, .828, .494),  # right vented plate
    ))

def close_strut_under_marker(g, x, y):
    band, left, right = close_strut_parts()
    scales = (.75, .80, .85, .90, .95, 1., 1.05, 1.10, 1.15, 1.20)
    q, bx, by, bs = best(g, band, scales,
                        (max(0,x-.16), y+.22, min(1,x+.13), min(1,y+.45)))
    if q < .75 or abs(bx-x) > .085 or not .27 < by-y < .42:
        return False
    for side, plate in ((1, right), (-1, left)):
        lo, hi = sorted((bx+side*.16, bx+side*.47))
        pq, px, py, ps = best(g, plate, scales,
                             (max(0,lo), max(y,by-.24), min(1,hi), by+.025))
        if (pq >= .78 and .22 < (px-bx)*side < .42 and .04 < by-py < .20
                and .64 < ps/bs < 1.37):
            return True
    return False

def recover_leg_view(image):
    """Camera adjustment for a verified retry looking up past the front foot."""
    g=raster(image)
    score,x,y,_=best(g,references()[0],(.96,1,1.04),(.16,.10,.85,.94))
    if score < .75:
        return None
    strut,sx,sy,_=best(g,upper_strut(),(.88,1.,1.12),
                        (x-.16,y,x+.12,min(.999,y+.22)))
    aligned = ((abs(x-.5)>=.065 or y>=.55) and score >= .78
               and strut >= .83 and abs(sx-x) <= .065
               and .09 < sy-y < .19)
    target_y = .38
    if not aligned:
        # In the close reference the word sits near 18% of the height. At
        # 39% the foot is still clipped even when the marker is centered.
        if (abs(x-.5)<.04 and y<=.23) or not close_strut_under_marker(g,x,y):
            return None
        target_y = .18
    return (round(np.clip((x-.5)*1500,-155,155)),round(np.clip((y-target_y)*900,-45,150)))
def patch(g,box):
    h,w=g.shape
    l,t,r,b=box
    return g[round(t*h):round(b*h),round(l*w):round(r*w)]
@lru_cache(1)
def references():
    ims=[]
    for name in FILES:
        with Image.open(ROOT/(name+".png")) as im:ims.append(raster(im))
    far,close=ims
    return (patch(close,(.482,.173,.513,.185)),patch(far,(.498,.408,.531,.420)),
            patch(close,(.346,.768,.600,.927)),patch(close,(.42,.544,.52,.68)),
            patch(far,(.485,.422,.521,.474)),patch(far,(.536,.236,.595,.354)),
            patch(far,(.50,.423,.519,.448)),patch(far,(.485,.453,.504,.472)))
def best(g,t,scales,region):
    h,w=g.shape
    l,u,r,b=region
    x0,y0=int(l*w),int(u*h)
    roi=g[y0:int(b*h),x0:int(r*w)]
    win=(-1,0,0,0)
    for s in scales:
        a=cv2.resize(t,None,fx=s,fy=s)
        ah,aw=a.shape
        if min(ah,aw)<4 or aw>roi.shape[1] or ah>roi.shape[0]:continue
        _,q,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(roi,a,cv2.TM_CCOEFF_NORMED))
        if q>win[0]:win=(q,(x0+x+aw/2)/w,(y0+y+ah/2)/h,s)
    return win
def word_match(g,refs):
    return max(best(g,t,(.96,1,1.04),(.28,0,.72,.82)) for t in refs[:2])

def locate(im,refs):
    return locate_leg(im,refs) or collar_approach(im)

def matched_front_foot(g,m,refs):
    x=m[1]
    scales=(.25,.32,.40,.5,.64,.78,.90,1,1.12,1.25)
    foot=best(g,refs[2],scales,(max(.03,x-.33),m[2],min(.97,x+.33),1.0))
    shaft=best(g,refs[3],scales,(max(.05,x-.20),m[2],min(.95,x+.20),.92))
    if (foot[0]>.64 and shaft[0]>.65 and abs(foot[1]-x)<.09 and abs(shaft[1]-foot[1])<.06
            and shaft[2]<foot[2] and .65<shaft[3]/foot[3]<1.45):
        if foot[3]>=.78 and foot[2]-m[2]>.40:
            # In the failed approach the overhead pin was 6% right of the
            # leg. The shaft and foot still agreed on the physical bearing.
            bearing=(foot[1]+shaft[1])/2
            return ('near' if foot[3]>=.90 else 'front-foot',bearing,foot[3],m[0],foot[0],shaft[0])
        return ('approach',x,foot[3],m[0],foot[0],shaft[0])

def near_approach(im):
    """Bearing and scale of a verified front foot still short of the call pose."""
    g=raster(im)
    refs=references()
    m=word_match(g,refs)
    if m[0]>=.64:
        hit=matched_front_foot(g,m,refs)
        if hit and hit[0]=='front-foot':return hit[1],hit[2]

# In both views the collar with triangular cutouts is attached to the two
# upper pivots. All patch coordinates refer to ship parts, clear of the HUD.
CALL_STRUT_VIEWS=(
    ("front-strut-call-size.png", .516,
     ((.446,.481,.563,.545),(.330,.211,.399,.321),(.619,.199,.695,.310))),
    ("front-strut-overhead.png", .525,
     ((.405,.558,.523,.646),(.270,.174,.355,.348),(.681,.145,.775,.300))),
)

@lru_cache(1)
def call_strut_parts():
    views=[]
    for name,axis,boxes in CALL_STRUT_VIEWS:
        with Image.open(ROOT/name) as source:
            ref=np.asarray(source)
            views.append((axis,boxes,[patch(ref,box).copy() for box in boxes]))
    return views

def matched_call_strut(im,previous_bearing,views):
    if im.width<320 or im.height<160:return None
    g=raster(im)
    anchor=.5 if previous_bearing is None else previous_bearing
    for axis,(collar,*pivots),(band,*parts) in views:
        cx=(collar[0]+collar[2])/2
        cy=(collar[1]+collar[3])/2
        q,x,y,scale=best(g,band,(.90,.95,1.,1.05,1.12,1.20,1.32),
                         (max(.04,anchor-.31),.12,min(.96,anchor+.31),.98))
        bearing=x+(axis-cx)*scale
        if q<.80 or (previous_bearing is not None and abs(bearing-anchor)>.12):
            continue
        for (l,t,r,b),part in zip(pivots,parts):
            px=x+((l+r)/2-cx)*scale
            py=y+((t+b)/2-cy)*scale
            dw,dh=(r-l)*scale/2+.036,(b-t)*scale/2+.055
            region=(max(0,px-dw),max(0,py-dh),min(1,px+dw),min(1,py+dh))
            if region[0]>=region[2] or region[1]>=region[3]:continue
            score,sx,sy,_=best(g,part,(.9*scale,scale,1.1*scale),region)
            if score>=.76 and abs(sx-px)<.026 and abs(sy-py)<.040:
                return bearing

def close_panel_approach(im,previous_bearing=None):
    """Horizontal position of the close front leg suitable for a side survey."""
    return matched_call_strut(im,previous_bearing,call_strut_parts())

def overshot_panel_approach(im,previous_bearing=None):
    """Match just the enlarged strut at the last, overhead camera position."""
    return matched_call_strut(im,previous_bearing,call_strut_parts()[1:])

def locate_leg(im,refs):
    g=raster(im)
    if g.std()<4:return None
    m=word_match(g,refs)
    if m[0]<.64:return overlapping_handoff(g)
    foot=matched_front_foot(g,m,refs)
    if foot:return foot
    x=m[1]
    from bridge import bridge
    mid=bridge(im,x,m[2])
    if mid:return mid
    leg=best(g,refs[4],(.75,.90,1,1.12,1.25,1.40,1.55,1.75,2,2.25,2.5,2.85,3.2),(x-.09,m[2],x+.09,min(.95,m[2]+.24)))
    hull=best(g,refs[5],(.75,.90,1,1.12,1.25,1.40,1.55,1.75,2,2.25,2.5,2.85,3.2),(x+.012,max(.02,m[2]-.43),min(.99,x+.35),m[2]))
    if leg[0]>.70 and hull[0]>.65 and abs(leg[1]-x)<.045 and hull[1]>x:
        return ('approach',x,leg[3],m[0],leg[0],hull[0])
    # The hangar label can cover the middle of the foot while its left edge stays visible.
    # The housing sits at a different depth and has its own scale search.
    y=m[2]
    scales=(.65,.70,.75,.80,.85,.90,.95,1,1.05,1.10)
    shaft=best(g,refs[6],scales,(x-.05,y,x+.04,min(.99,y+.065)))
    edge=best(g,refs[7],scales,(x-.065,y,x+.025,min(.99,y+.10)))
    housing=best(g,refs[5],(.45,.50,.55,.60,.65,.70,.75,.80,.85,.90,1),
                 (x+.008,max(0,y-.27),min(.99,x+.20),y))
    if (shaft[0]>.83 and edge[0]>.87 and housing[0]>.85
            and abs(shaft[1]-x)<.025 and 0<shaft[1]-edge[1]<.035
            and .012<edge[2]-shaft[2]<.065 and abs(edge[3]-shaft[3])<=.21
            and .015<housing[1]-shaft[1]<.13 and .035<y-housing[2]<.23):
        return ("far-leg",shaft[1],shaft[3],m[0],edge[0],housing[0])
    return intermediate_leg(g,m) or overlapping_handoff(g)

@lru_cache(1)
def intermediate_templates():
    with Image.open(ROOT/"approach-11m.png") as im:
        reference=raster(im)
    return (patch(reference,(.443,.212,.497,.290)),
            patch(reference,(.413,.301,.531,.347)))

def intermediate_leg(g,marker):
    quality,x,y,_=marker
    region=(x-.15,y,x+.12,min(1,y+.39))
    scales=np.arange(.45,1.81,.05)
    shaft,foot=(best(g,t,scales,region) for t in intermediate_templates())
    scale=(shaft[3]+foot[3])/2
    if (quality>=.75 and shaft[0]>.85 and foot[0]>.85 and abs(shaft[3]-foot[3])<=.15
            and abs(shaft[1]-foot[1])<.016*scale and abs(shaft[1]-x)<.04*scale
            and .045*scale<foot[2]-shaft[2]<.105*scale
            and .045*scale<shaft[2]-y<.14*scale):
        return ("mid-leg",foot[1],scale,quality,shaft[0],foot[0])
    exposed = exposed_toe_leg(g,marker,shaft)
    if exposed:
        return exposed
    # Cross-check the projected leg against the opposite-distance reference.
    # Use the shaft, lower assembly and outboard housing to constrain one pose.
    if shaft[0]<.86 or foot[0]<.80 or abs(shaft[3]-foot[3])>.16:
        return None
    scale=shaft[3]
    sx,sy=shaft[1:3]
    if abs(x-sx)>.055*scale or abs(foot[1]-sx)>.014*scale or not .05*scale<foot[2]-sy<.10*scale:
        return None
    matches=[]
    for template,dx,dy in closer_landmarks():
        px,py=sx+dx*scale,sy+dy*scale
        area=(max(0,px-.11*scale),max(0,py-.09*scale),
              min(1,px+.11*scale),min(1,py+.09*scale))
        match=best(g,template,scale*np.arange(.48,.76,.035),area)
        if match[0]<.78 or abs(match[1]-px)>.035*scale or abs(match[2]-py)>.035*scale:
            return None
        matches.append(match)
    if max(v[3] for v in matches)-min(v[3] for v in matches)>.16*scale:
        return None
    return ("mid-leg",foot[1],scale,quality,shaft[0],foot[0])


@lru_cache(1)
def exposed_toe_template():
    # Native crop of the visible outer toe and its angled support. The hangar
    # label covers the center of the foot and is excluded from the crop.
    with Image.open(ROOT/"front-toe-exposed.png") as im:
        return cv2.resize(np.asarray(im.convert("L")),None,fx=1200/3840,fy=1200/3840,
                          interpolation=cv2.INTER_AREA)


def exposed_toe_leg(g, marker, shaft):
    quality,x,y,_ = marker
    confidence,sx,sy,scale = shaft
    if (quality < .76 or confidence < .81 or not .45 <= scale <= 1.3
            or abs(sx-x) > .039*scale or not .044*scale < sy-y < .104*scale):
        return None
    # Use the old 11 m shaft reference to predict the separate toe's location
    # and size. A horizontal floor edge alone cannot place this landmark.
    px,py = sx-.039*scale,sy+.073*scale
    area = (max(0,px-.065*scale),max(0,py-.060*scale),
            min(1,px+.065*scale),min(1,py+.060*scale))
    toe,tx,ty,_ = best(g,exposed_toe_template(),
                       scale/.58*np.array([.87,.93,1.,1.07,1.13]),area)
    if toe < .84 or abs(tx-px) > .012*scale or abs(ty-py) > .014*scale:
        return None
    # The two independent HUD pins sit over this physical assembly as the
    # camera travels between the rear feet. Neither pin authorizes a step alone.
    cargo,cx,cy,_ = best(g,cargo_label(),(.96,1.,1.04),
                         (max(0,x-.09),max(0,y-.12),min(1,x+.09),y))
    if cargo >= .73 and abs(x-cx) < .05 and .008 < y-cy < .10:
        return ("mid-leg",sx,scale,quality,confidence,toe)

@lru_cache(1)
def closer_landmarks():
    with Image.open(ROOT/"high-marker.png") as im:
        ref=raster(im)
    return ((patch(ref,(.420,.19,.493,.291)),0,0),
            (patch(ref,(.39,.30,.52,.405)),0,.068),
            (patch(ref,(.54,.088,.674,.16)),.092,-.07))



@lru_cache(1)
def overlap_landmarks():
    # Native positions in the retained 3840 x 2044 handoff frame.
    with Image.open(ROOT/"far-overlap-handoff.jpg") as im:
        ref=raster(im)
    boxes=((2064,1113,2212,1141),(2082,1143,2141,1170),
           (2033,1192,2089,1224),(2144,988,2264,1094))
    return tuple(patch(ref,(l/3840,t/2044,r/3840,b/2044)) for l,t,r,b in boxes)

def overlapping_handoff(g):
    # The two HUD labels overlap at this distance. Require their combined shape
    # plus the exposed shaft, left foot edge and illuminated housing in one pose.
    label,*parts=overlap_landmarks()
    score,x,y,_=best(g,label,(.96,1,1.04),(.26,.19,.75,.83))
    if score<.74:return None
    for scale in (1.,.8,1.2,.65,1.45):
        scores=[]
        for template,dx,dy in zip(parts,(-26,-77,66),(29,81,-86)):
            px=x+dx*scale/3840
            py=y+dy*scale/2044
            area=(px-.034,py-.049,px+.034,py+.049)
            q,mx,my,_=best(g,template,(scale,),area)
            if q<.80 or abs(mx-px)>.009 or abs(my-py)>.012:break
            scores.append(q)
        if len(scores)==3:return ("far-leg",x,scale,score,min(scores[:2]),scores[2])
    return None

@lru_cache(1)
def collar_label():
    with Image.open(ROOT/"rear-gear-head-on.jpg") as im:
        return patch(raster(im),(.316,.307,.365,.326))

def collar_approach(im):
    # Fixed-size world labels remain readable as the landing gear changes scale.
    # Use the two red housings between them to identify the ship centerline.
    g=raster(im)
    scales=(.96,1,1.04)
    a=best(g,collar_label(),scales,(.01,.08,.49,.85))
    b=best(g,collar_label(),scales,(.51,.08,.99,.85))
    gap=b[1]-a[1]
    if min(a[0],b[0])<.70 or max(a[0],b[0])<.79 or not .18<gap<.94 or abs(a[2]-b[2])>.05:return None
    rgb=np.asarray(im.convert("RGB").resize((900,480)),dtype=np.int16)
    r,g,b_channel=rgb.transpose(2,0,1)
    mask=((r>145)&(r>g+60)&(g>b_channel+4)).astype("uint8")
    stats=cv2.connectedComponentsWithStats(mask)[2][1:]
    mid=(a[1]+b[1])/2
    y=(a[2]+b[2])/2
    lights=[((x+w/2)/900,(t+h/2)/480,n) for x,t,w,h,n in stats
            if n>=12 and abs((x+w/2)/900-mid)<gap*.48
            and y-.04<(t+h/2)/480<y+.23]
    centers=[]
    for x,t,n in lights:
        for u,v,k in lights:
            if not (.10*gap<u-x<.80*gap and abs(t-v)<.025 and .4<n/k<2.5):
                continue
            light_center=(x+u)/2
            offset=abs(light_center-mid)/gap
            # On an oblique approach the rear feet project between the collar
            # midpoint and the lamps farther forward under the hull. Require
            # the two matching lamps below both labels to use that view.
            oblique=(offset<.28 and min(a[0],b[0])>=.76 and .14*gap<u-x<.32*gap
                     and 0<min(t,v)-max(a[2],b[2])<.20*gap
                     and abs(t-v)<.032*gap and .65<n/k<1.55)
            if offset<.075 or oblique:
                centers.append((mid+light_center)/2)
    if len(centers)==1:return ("collars",centers[0],gap,a[0],b[0],0)

@lru_cache(1)
def cargo_label():
    with Image.open(ROOT/"cargo-world-word.png") as im:
        return cv2.resize(np.asarray(im.convert("L")),(44,8),interpolation=cv2.INTER_AREA)

def named_elevator(im,previous=None):
    g=raster(im)
    score,x,y,_=word_match(g,references())
    if score<.78:return None
    # Only the isolated ELEVATOR template qualifies (overlaid cargo lettering
    # can also score well against the second, overlapping reference).
    q,x,y,_=best(g,references()[0],(.96,1,1.04),(max(.10,x-.05),max(0,y-.04),min(.90,x+.05),min(.94,y+.04)))
    if q<.77:return None
    cargo=best(g,cargo_label(),(.95,1,1.05),(max(.05,x-.17),max(0,y-.28),min(.95,x+.17),min(.97,y+.08)))
    if previous is None or abs(x-previous)>.09:
        if cargo[0]<.72:return None
    return ("elevator-word",x,1,q,cargo[0],y)

@lru_cache(1)
def near_geometry_templates():
    with Image.open(ROOT/"near.jpg") as im:g=raster(im)
    return tuple(patch(g,box) for box in ((.432,.515,.515,.705),(.358,.739,.590,.877),(.785,.326,.888,.459)))

def near_geometry(im):
    g=raster(im)
    scales=(.85,.95,1,1.1,1.15,1.2,1.3,1.4)
    shaft,foot,wing=[best(g,t,scales,area) for t,area in zip(near_geometry_templates(),
        ((.22,.2,.77,1),(.22,.2,.77,1),(.63,.12,1,.7)))]
    return (shaft[0]>.83 and foot[0]>.57 and wing[0]>.78 and
            abs(shaft[1]-foot[1])<.03 and .15<foot[2]-shaft[2]<.30 and
            .30<wing[1]-shaft[1]<.51 and .13<shaft[2]-wing[2]<.39 and
            max(shaft[3],foot[3],wing[3])-min(shaft[3],foot[3],wing[3])<.21)

"""Recognize fixed landmarks in the Perseus cargo-hold to dorsal-turret route."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "Perseus-Lower-Turret-Training"))
import turret_checkpoints as shared

Landmark = shared.Landmark


@dataclass(frozen=True)
class View:
    tag: str
    source: str
    crop: tuple
    aim: tuple
    details: tuple


START_LADDER = "start-ladder-beside-lower-deck"
START_VIEW = View("ladder-base", "hangar-reset", (96,18,271,75), (118,43),
                  ((108,38,129,57),(212,32,232,38),(249,60,263,70)))


# Annotations use a 480 x 270 diagram of the recorded 3840 x 2160 picture.
# PNGs are cut from the original at half native resolution. Details identify
# separate physical features after registration, e.g. both rails AND rungs.
VIEWS = {
    "ladder-room": View("ladder-base","5269",(66,133,158,223),(128,174),
        ((88,161,102,180),(119,143,135,166),(119,176,134,207))),
    "ladder-left-of-door": View("ladder-base","g12",(33,34,132,180),(91,103),
        ((42,90,72,106),(75,46,101,83),(86,119,111,154))),
    "ladder-at-distance": View("ladder-base","g18",(78,42,162,154),(135,95),
        ((93,84,113,102),(121,58,142,87),(125,106,151,135))),
    "ladder-oblique": View("ladder-base","g21",(213,70,314,198),(284,131),
        ((230,117,261,144),(270,78,292,110),(277,138,300,179))),
    "ladder-front": View("ladder-base","5508",(144,7,310,234),(250,126),
        ((175,103,209,135),(233,35,272,65),(235,138,278,193))),
    "ladder-near": View("ladder-base","5568",(88,34,312,245),(246,132),
        ((104,109,158,157),(202,80,291,109),(207,150,292,180))),
    "ladder-at-rungs": View("ladder-base","g23",(60,23,357,242),(208,127),
        ((106,32,163,72),(225,115,322,151),(89,186,171,223))),
    "ladder-oblique-in-reach": View("ladder-base","live-near-rungs",(106,39,333,250),(216,130),
        ((119,93,167,145),(217,114,278,146),(288,162,316,214))),
    "climbing": View("ladder-climb","5628",(70,63,379,253),(233,101),
        ((139,97,196,161),(230,117,281,154),(277,151,332,211))),
    "climbing-near-top": View("ladder-climb","g25",(44,16,433,249),(238,55),
        ((149,43,194,102),(181,106,302,146),(317,112,367,181))),
    "ladder-top-wall": View("ladder-top","g31",(54,32,427,261),(237,169),
        ((68,45,120,128),(220,194,253,238),(363,134,416,186))),
    "walkway-landing": View("upper-landing","5867",(36,60,235,225),(136,142),
        ((88,109,118,157),(154,112,191,156),(101,165,171,205))),
    "walkway-center": View("upper-landing","g35",(128,76,310,230),(215,146),
        ((174,115,199,165),(235,111,273,158),(182,168,249,214))),
    # Register the distant wall and posts together as the near grating moves past.
    "walkway-far-posts": View("upper-landing","g35",(153,81,254,148),(215,131),
        ((161,102,179,121),(190,96,227,116),(228,117,251,142))),
    "catwalk-panel-and-posts": View("upper-landing","live-catwalk",(178,88,294,161),(243,145),
        ((181,110,205,138),(208,99,263,128),(258,122,289,154))),
    "walkway-mid": View("upper-landing","7963",(125,76,310,244),(236,142),
        ((142,128,206,175),(252,116,300,168),(184,177,259,226))),
    "walkway-end-wall": View("catwalk-end","8082",(106,27,386,237),(246,125),
        ((236,42,303,57),(127,92,175,152),(193,146,284,181))),
    "walkway-end-frontal": View("catwalk-end","g41",(82,56,335,207),(206,141),
        ((177,73,218,85),(106,98,140,145),(151,139,216,162))),
    "torpedo-bay-oblique": View("torpedo-bay","8142",(222,69,297,205),(269,139),
        ((236,82,279,105),(248,124,267,155),(271,131,292,149))),
    "torpedo-bay-door": View("torpedo-bay","8202",(305,69,470,217),(371,134),
        ((313,75,353,112),(346,113,375,152),(391,125,455,150))),
    "torpedo-bay-close": View("torpedo-bay","8322",(124,42,477,211),(225,129),
        ((145,96,181,126),(202,73,248,174),(346,124,454,157))),
    "torpedo-corridor": View("turret-corridor","8382",(107,57,369,236),(246,131),
        ((111,77,161,141),(288,88,333,140),(169,178,293,212))),
    "torpedo-corridor-inner": View("turret-corridor","8442",(100,53,373,241),(232,131),
        ((114,93,159,146),(289,81,341,141),(192,156,276,198))),
    "station-upper-doorway": View("turret-corridor","8561",(173,65,291,176),(234,119),
        ((187,84,202,109),(210,89,235,104),(204,146,255,161))),
    "station-upper-placard": View("upper-turret","8681",(60,28,305,250),(194,134),
        ((75,35,116,77),(143,42,197,59),(156,218,251,245))),
    "chair-in-upper-cabin": View("turret-seat","8801",(178,68,299,242),(238,146),
        ((220,81,250,104),(216,110,254,155),(236,174,274,216))),
    "chair-at-upper-console": View("turret-seat","8921",(149,90,299,248),(229,160),
        ((199,113,254,145),(200,169,253,201),(160,181,192,226))),
    "dorsal-hull-and-guns": View("upper-seated","9819",(72,118,411,245),(241,172),
        ((115,128,177,158),(189,177,287,212),(292,128,350,155))),
    "dorsal-hull-offset": View("upper-seated","10058",(15,78,357,236),(186,151),
        ((84,145,165,181),(183,86,253,118),(265,150,338,196))),
    "main-deck-letters": View("wrong-door","6167",(100,68,354,238),(257,154),
        ((113,96,165,162),(231,143,275,171),(277,135,324,164))),
    "engineering-letters": View("wrong-door","6945",(15,63,284,212),(114,152),
        ((23,139,80,161),(82,139,148,164),(217,105,256,171))),
    "main-deck-oblique": View("wrong-door","6107",(31,75,181,198),(119,137),
        ((48,103,74,137),(108,128,138,149),(136,121,156,143))),
    "main-deck-frontal": View("wrong-door","6197",(143,61,414,222),(252,141),
        ((181,87,233,147),(306,132,354,159),(354,127,395,154))),
    "upper-grating-midway": View("upper-landing","7933",(150,98,342,241),(258,160),
        ((179,135,230,184),(285,132,328,167),(219,178,296,211))),
    "upward-rungs": View("ladder-climb","g24",(87,81,375,250),(237,105),
        ((128,130,179,190),(193,126,275,156),(273,154,324,205))),
    "crest-ledge": View("ladder-climb","g26",(51,36,476,223),(221,113),
        ((83,43,125,71),(185,142,249,170),(419,121,469,163))),
    "crest-with-handrail": View("ladder-top","g30",(21,78,252,254),(168,146),
        ((130,93,171,131),(102,178,161,224),(147,199,201,239))),
    "crest-bronze-panel": View("ladder-top","g27",(66,44,336,237),(225,165),
        ((70,65,142,184),(209,185,242,230),(278,65,311,131))),
    "crest-bronze-panel-side": View("ladder-top","g28",(74,33,398,246),(168,150),
        ((100,40,163,138),(147,120,195,204),(266,75,294,196))),
    "crest-panel-low-angle": View("ladder-top","live-crest",(89,65,418,221),(230,144),
        ((96,89,151,136),(211,169,244,219),(379,146,414,193))),
    "walkway-off-left": View("upper-landing","g32",(24,63,202,227),(46,146),
        ((67,100,99,145),(109,106,133,154),(40,157,104,197))),
    "walkway-ahead": View("upper-landing","g40",(112,66,295,246),(211,154),
        ((127,110,153,139),(226,131,266,159),(165,182,237,218))),
    "catwalk-wall-corner": View("catwalk-end","g44",(53,36,431,242),(206,135),
        ((208,72,285,107),(299,162,336,203),(168,194,224,228))),
    "catwalk-panel-at-corner": View("catwalk-end","live-at-corner",(145,59,441,224),(239,143),
        ((288,102,353,145),(353,75,426,113),(304,143,391,168))),
    "catwalk-wall-before-corner": View("catwalk-end","live-before-corner",(83,51,390,235),(234,135),
        ((124,53,219,79),(259,102,358,158),(218,174,312,214))),
    "catwalk-wall-straight": View("catwalk-end","g42",(53,33,415,243),(210,133),
        ((243,74,324,112),(350,159,396,221),(207,179,287,221))),
    "catwalk-wall-service": View("catwalk-end","g45",(56,60,460,240),(240,139),
        ((67,88,108,135),(124,99,171,132),(390,177,445,216))),
    "side-walkway-rail": View("side-walkway","g43",(61,68,267,248),(133,169),
        ((106,78,161,114),(116,143,169,187),(93,188,155,231))),
    "side-walkway-forward": View("side-walkway","g46",(83,73,235,245),(150,165),
        ((117,119,146,163),(138,175,191,200),(174,146,209,174))),
    "side-door-turn": View("torpedo-turn","g47",(232,45,349,224),(299,133),
        ((258,59,303,95),(265,144,283,190),(298,123,333,146))),
    "side-door-jamb": View("torpedo-turn","g48",(138,45,391,239),(323,135),
        ((154,76,193,132),(209,88,247,121),(324,100,375,168))),
    "side-door-open-jamb": View("torpedo-turn","live-open-jamb",(277,53,480,208),(454,134),
        ((347,102,379,146),(399,72,436,122),(442,98,478,143),(430,151,467,203))),
    "opposite-hold-before-corner": View("short-corner","live-corner",(102,91,463,230),(351,151),
        ((137,130,172,160),(257,105,287,151),(337,151,381,215),(409,111,448,161))),
    "side-door-signed": View("torpedo-bay","g47",(244,62,347,208),(301,132),
        ((254,80,281,118),(279,113,298,143),(303,125,332,143))),
    "side-door-signed-close": View("torpedo-bay","g49",(117,59,476,215),(202,132),
        ((141,116,168,137),(180,86,222,162),(300,139,449,177))),
    "upper-signed-closed-door": View("upper-turret","g55",(58,37,244,140),(202,131),
        ((60,49,101,90),(135,55,199,76),(200,85,234,109))),
    "station-open": View("upper-turret","g57",(29,24,291,220),(227,151),
        ((35,33,83,75),(110,44,128,104),(207,128,251,170))),
    "seat-through-door": View("turret-seat","g56",(165,110,271,207),(228,148),
        ((212,125,237,143),(206,142,243,170),(187,173,260,193))),
    "seat-on-approach": View("turret-seat","g58",(179,100,288,239),(234,155),
        ((218,130,247,149),(211,150,246,189),(201,193,241,220))),
    "seat-in-range": View("turret-seat","g59",(148,83,302,250),(224,145),
        ((214,101,247,122),(200,156,243,183),(164,179,192,212))),
    "upper-cockpit-dorsal": View("upper-seated","g79",(98,139,376,245),(240,177),
        ((111,146,175,171),(168,197,284,232),(299,146,355,169))),
}

SHARED_VIEWS = ("upper-turret", "lower-turret", "lower-open-door",
                "lower-door-cropped-header", "chair-at-threshold", "chair-high-back")


@lru_cache(maxsize=None)
def reference(name):
    if name in VIEWS or name == START_LADDER:
        view = START_VIEW if name == START_LADDER else VIEWS[name]
        with Image.open(HERE / "checkpoint-references" / (name + ".png")) as image:
            gray = np.array(image.convert("L"))
        points, descriptors = shared.features(gray, 900)
        x, y = view.crop[:2]
        aim = (4*(view.aim[0]-x), 4*(view.aim[1]-y))
        threshold = .64 if view.tag in ("upper-turret", "wrong-door", "torpedo-bay") else .53
        boxes = [(4*(a-x), 4*(b-y), 4*(c-x), 4*(d-y), threshold)
                 for a,b,c,d in view.details]
        return view.tag, gray, points, descriptors, aim, boxes
    gray, points, descriptors = shared.reference(name)
    aim, details = shared.CHECKPOINTS[name]
    boxes = [(2*a,2*b,2*c,2*d,limit) for a,b,c,d,limit in details]
    return shared.TAGS.get(name, name), gray, points, descriptors, tuple(2*v for v in aim), boxes


def corner_scale(name):
    if name == "power-plant-grooves":
        return 52 / 54.5
    if name in ("power-plant-panel","walkway-end-frontal"):
        return 2.20
    if name == "catwalk-wall-before-corner":
        return 1.12
    if name in VIEWS and VIEWS[name].tag == "catwalk-end":
        return .95
    return None


def match_view(name, gray, scene_points, matcher):
    tag, ref, points, desc, aim, boxes = reference(name)
    if desc is None or len(desc) < 8:
        return None
    pairs = matcher.knnMatch(desc, k=2)
    unique = {a.trainIdx: a for pair in pairs if len(pair) == 2
              for a,b in [pair] if a.distance < .73 * b.distance}
    if len(unique) < 9:
        return None
    src = points[[match.queryIdx for match in unique.values()]]
    dst = scene_points[list(unique)]
    transform, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3)
    if transform is None:
        return None
    support = src[mask.ravel() != 0]
    scale = np.linalg.norm(transform[:,0])
    if (len(support) < max(9, .34*len(src)) or not .16 < scale < 4.2
            or transform[0,0] <= 0 or abs(transform[1,0]) > .28*scale
            or np.any(np.ptp(support,axis=0) < [.17*ref.shape[1],.14*ref.shape[0]])):
        return None
    apparent = float(scale*1920/gray.shape[1])
    # The player can see this wall well before the turn. At the last straight
    # stretch (guided view 41), its panel is only about half its turning size
    # (view 42). The other end-wall references were recorded at the corner.
    if tag == "catwalk-end":
        if apparent < corner_scale(name):
            tag = "upper-landing"
    aligned = cv2.warpAffine(gray, transform, (ref.shape[1],ref.shape[0]),
                             flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    scores = []
    for x1,y1,x2,y2,limit in boxes:
        patch = ref[y1:y2,x1:x2]
        local = aligned[max(0,y1-10):y2+10,max(0,x1-10):x2+10]
        quality = float(cv2.matchTemplate(local, patch, cv2.TM_CCOEFF_NORMED).max())
        if quality < limit:
            return None
        scores.append(quality)
    x,y = transform @ (*aim,1)
    if not 0 <= x < gray.shape[1] or not 0 <= y < gray.shape[0]:
        return None
    return min(scores), Landmark(tag,float(x/gray.shape[1]),float(y/gray.shape[0]),apparent,name)


def crest_panel_seams(gray):
    """The top wall has two converging panel seams inside two steeper beveled edges."""
    height,width = gray.shape
    contrast = cv2.createCLAHE(3.,(8,8)).apply(gray)
    segments = cv2.createLineSegmentDetector().detect(contrast)[0]
    if segments is None:
        return None
    inner_left, inner_right, outer_left, outer_right = [], [], [], []
    for x1,y1,x2,y2 in segments.reshape(-1,4):
        if abs(y2-y1) < .26*height:
            continue
        slope = (x2-x1)/(y2-y1)
        x = (x1 + slope*(.62*height-y1))/width
        if max(y1,y2) < .72*height:
            continue
        if min(y1,y2) <= .21*height:
            if .01 < slope < .18 and .20 < x < .58:
                inner_left.append(x)
            if -.25 < slope < -.045 and .45 < x < .85:
                inner_right.append(x)
        if .30 < slope < .58:
            outer_left.append(x)
        if -.70 < slope < -.33:
            outer_right.append(x)
    for left in inner_left:
        for right in inner_right:
            if (.13 < right-left < .38
                    and any(.18 < left-x < .47 for x in outer_left)
                    and any(.17 < x-right < .43 for x in outer_right)):
                return Landmark("ladder-top",float((left+right)/2),.55,1.,"crest-panel-seams")
    return None


def bronze_crest(image):
    # The thin seams of this bronze panel give very few reliable keypoints.
    # Register its bevel and two differently sloped joints as a whole. This
    # orientation-only cue is used between climbing and facing the catwalk.
    size = (480, round(480*image.height/image.width))
    rgb = np.asarray(image.convert("RGB").resize(size, Image.Resampling.BILINEAR))
    h,w = rgb.shape[:2]
    center = rgb[h//4:3*h//4,w//4:3*w//4].astype(np.int16)
    if np.mean((center[:,:,0] > center[:,:,1]*1.20) & (center[:,:,1] > center[:,:,2]*1.18)) < .69:
        return None
    gray = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    for name in ("crest-bronze-panel","crest-bronze-panel-side","crest-panel-low-angle","ladder-top-wall"):
        _, ref, _, _, aim, _ = reference(name)
        for scale in (1., .92, 1.08):
            sample = cv2.resize(ref, None, fx=scale/4, fy=scale/4, interpolation=cv2.INTER_AREA)
            if any(a<b for a,b in zip(gray.shape,sample.shape)):
                continue
            _,score,_,(x,y) = cv2.minMaxLoc(cv2.matchTemplate(gray,sample,cv2.TM_CCOEFF_NORMED))
            if score < .94:
                continue
            scene = gray[y:y+sample.shape[0],x:x+sample.shape[1]]
            if np.mean(cv2.absdiff(scene,sample)) > 8:
                continue
            return Landmark("ladder-top",(x+aim[0]*scale/4)/w,(y+aim[1]*scale/4)/h,scale,name)
    return crest_panel_seams(gray)


@lru_cache(maxsize=1)
def power_plant_panel_samples():
    # This panel is on the far wall. Its recessed grooves keep the same layout
    # while the foreground rails move independently as the player walks.
    with Image.open(HERE / "checkpoint-references" / "walkway-end-frontal.png") as image:
        left,top,_,_ = VIEWS["walkway-end-frontal"].crop
        panel = image.crop(((150-left)*4,(75-top)*4,(284-left)*4,(158-top)*4))
        gray = np.asarray(panel.convert("L").resize((134,83),Image.Resampling.BILINEAR))
    return [(scale,cv2.resize(gray,None,fx=scale,fy=scale,
             interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC))
            for scale in (.33,.38,.43,.49,.56,.64,.73,.83,.94,1.07,1.23,1.40,1.60,1.80,2.00,2.20)]


def catwalk_toward_panel(rgb, wall_x, wall_y, wall_width):
    """Find the grating between two blue rails leading back to the identified wall."""
    height,width = rgb.shape[:2]
    gray = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    segments = cv2.createLineSegmentDetector().detect(gray)[0]
    if segments is None:
        return None
    rails,cross = [],[]
    for x1,y1,x2,y2 in segments.reshape(-1,4):
        if y1 > y2:
            x1,y1,x2,y2 = x2,y2,x1,y1
        dx,dy = x2-x1,y2-y1
        if y2 < wall_y+.13*height or y1 < wall_y-.06*height:
            continue
        if .045*width < abs(dx) < .44*width and dy < .19*abs(dx):
            cross.append(((x1+x2)/2,(y1+y2)/2,abs(dx)))
            continue
        if dy < .055*height or abs(dx) > 2.3*dy:
            continue
        slope = dx/dy
        origin = x1+slope*(wall_y-y1)
        if abs(origin-wall_x) > 1.12*wall_width:
            continue
        points = np.linspace(.15,.85,7)
        colors = rgb[(y1+dy*points).astype(int),(x1+dx*points).astype(int)].astype(float)
        if np.sum((colors[:,2] > 1.06*colors[:,0]) & (colors[:,2] > .97*colors[:,1])) >= 4:
            rails.append((slope,origin,y1,y2))
    if not cross:
        return None
    x,y,length = np.asarray(cross).T
    best = None
    for ls,lo,lt,lb in rails:
        for rs,ro,rt,rb in rails:
            if not .40 < rs-ls < 3.15 or abs(ro-lo) > .76*wall_width:
                continue
            left,right = lo+ls*(y-wall_y),ro+rs*(y-wall_y)
            span = right-left
            valid = ((span>.065*width) & (span<.48*width) & (abs(x-(right+left)/2)<.23*span)
                     & (length>.44*span) & (length<1.06*span)
                     & (y>max(lt,rt)-.15*height) & (y<min(lb,rb)+.15*height))
            rows = y[valid]
            if len(rows) < 2 or np.ptp(rows) < .05*height:
                continue
            quality = np.ptp(rows)+3*len(rows)
            if best is None or quality > best[0]:
                # Aim along the floor inside the two edges, slightly ahead of
                # the nearest recognized transverse sections of grating.
                ahead = max(wall_y+.12*height, min(rows)-.06*height)
                target = (lo+ro+(ls+rs)*(ahead-wall_y))/2
                best = quality,(float(target/width),float(ahead/height))
    return best[1] if best else None


def power_plant_panel(image):
    width = 480
    rgb = np.asarray(image.convert("RGB").resize(
        (width, round(width*image.height/image.width)),Image.Resampling.BILINEAR))
    height = rgb.shape[0]
    gray = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    left,top = round(.08*width),round(.04*height)
    search = gray[top:round(.88*height),left:round(.92*width)]
    best = None
    for scale,panel in power_plant_panel_samples():
        ph,pw = panel.shape
        if ph > search.shape[0] or pw > search.shape[1]:
            continue
        _,score,_,(x,y) = cv2.minMaxLoc(cv2.matchTemplate(search,panel,cv2.TM_CCOEFF_NORMED))
        oblique = score < .925
        if score < .87 or (oblique and scale > .73) or (best and score <= best[0]):
            continue
        x,y = x+left,y+top
        red,green,blue = np.moveaxis(rgb[y:y+ph,x:x+pw],-1,0).astype(float)
        if np.mean((blue > 1.2*red) & (green > 1.13*red)) < .89:
            continue
        # Confirm the lit upper recess, the angled groove on the right and the
        # straight lower groove individually to exclude other blue bulkheads.
        details = []
        for x1,y1,x2,y2 in ((.05,.06,.70,.44),(.44,.35,.96,.78),(.03,.54,.61,.96)):
            region = np.s_[round(y1*ph):round(y2*ph), round(x1*pw):round(x2*pw)]
            details.append(cv2.matchTemplate(gray[y:y+ph,x:x+pw][region],panel[region],
                                             cv2.TM_CCOEFF_NORMED).item())
        if not oblique and min(details) >= .7:
            tag = "catwalk-end" if scale >= corner_scale("power-plant-panel") else "upper-landing"
            best = score,Landmark(tag,(x+.52*pw)/width,(y+.8*ph)/height,scale,"power-plant-panel")
        elif scale <= .73 and min(details) > .40 and max(details) > .8:
            target = catwalk_toward_panel(rgb,x+.5*pw,y+.6*ph,pw)
            if target:
                best = score,Landmark("upper-landing",*target,scale,"catwalk-rails-to-panel")
    return best[1] if best else None


@lru_cache(maxsize=1)
def panel_bend_templates():
    # Both bends come from the same POWER PLANT wall in guided frame 42.
    view = VIEWS["catwalk-wall-straight"]
    left,top = view.crop[:2]
    with Image.open(HERE / "checkpoint-references" / "catwalk-wall-straight.png") as image:
        def bend(x1,y1,x2,y2):
            box = ((x1-left)*4,(y1-top)*4,(x2-left)*4,(y2-top)*4)
            return np.asarray(image.crop(box).resize((x2-x1,y2-y1),Image.Resampling.BILINEAR).convert("L"))
        upper = bend(250,75,309,119)
        lower = bend(249,135,295,168)
    return tuple((factor,cv2.resize(upper,None,fx=factor,fy=factor),
                  cv2.resize(lower,None,fx=factor,fy=factor))
                 for factor in (.55,.65,.75,.85,.95,1.05,1.15,1.30,1.45,1.65,1.85,2.10,2.35,2.60,2.9))


def power_plant_grooves(image):
    """The two grooves bend in opposite directions near the right of this blue wall."""
    width = 480
    rgb = np.asarray(image.convert("RGB").resize(
        (width,round(width*image.height/image.width)),Image.Resampling.BILINEAR))
    gray = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    height = gray.shape[0]
    best = None
    for factor,upper,lower in panel_bend_templates():
        if upper.shape[0]+lower.shape[0] > height:
            continue
        matches = cv2.matchTemplate(gray,upper,cv2.TM_CCOEFF_NORMED)
        for attempt in range(2):
            _,score,_,(x,y) = cv2.minMaxLoc(matches)
            if score < .79:
                break
            matches[max(0,y-7):y+8,max(0,x-7):x+8] = 0
            patch = rgb[y:y+upper.shape[0],x:x+upper.shape[1]].astype(float)
            if np.mean((patch[:,:,2] > 1.15*patch[:,:,0]) & (patch[:,:,1] > 1.08*patch[:,:,0])) < .89:
                continue
            # The lower bend has a fixed offset from the upper bend. Small
            # perspective changes shift it a few pixels relative to its partner.
            lx,ly = x-round(factor),y+round(60*factor)
            margin = round(15*factor)
            left,top = max(0,lx-margin),max(0,ly-margin)
            search = gray[top:ly+margin+lower.shape[0]+1, left:lx+margin+lower.shape[1]+1]
            if any(a < b for a,b in zip(search.shape,lower.shape)):
                continue
            _,lower_score,_,(_,row) = cv2.minMaxLoc(cv2.matchTemplate(search,lower,cv2.TM_CCOEFF_NORMED))
            quality = min(score,lower_score)
            if quality < .78 or (best and quality <= best[0]):
                continue
            separation = top+row+lower.shape[0]/2 - (y+upper.shape[0]/2)
            # 49.5px just before the demonstrated turn, 54.5px at the turn.
            apparent = separation/54.5
            tag = "catwalk-end" if apparent >= corner_scale("power-plant-grooves") else "upper-landing"
            aim_x,aim_y = (x-40*factor)/width,(y+58*factor)/height
            if 0 < aim_x < 1 and 0 < aim_y < 1:
                best = quality,Landmark(tag,aim_x,aim_y,apparent,"power-plant-grooves")
    return best[1] if best else None


def climbing_ladder(rails, bars, width, height):
    """After the ladder grabs, its rails converge above progressively shorter rungs."""
    best = None
    for left_slope,left_origin,left_top,left_bottom in rails:
        if left_slope > 0:
            continue
        for right_slope,right_origin,right_top,right_bottom in rails:
            if right_slope < 0:
                continue
            top,bottom = max(left_top,right_top),min(left_bottom,right_bottom)
            if bottom-top < .17*height or bottom < .55*height:
                continue
            y = bars[:,1]
            left,right = left_origin+left_slope*y,right_origin+right_slope*y
            span,center = right-left,(right+left)/2
            mask = ((y >= top-20) & (y <= bottom+20)
                    & (abs(bars[:,0]-center) < .14*span)
                    & (bars[:,2] > .48*span) & (bars[:,2] < 1.03*span))
            rows = []
            for row in sorted(y[mask]):
                gap = right_origin-left_origin + (right_slope-left_slope)*row
                if not rows or row-rows[-1] > .055*gap:
                    rows.append(row)
            if len(rows) < 4 or rows[-1]-rows[0] < .18*height:
                continue
            widths = right_origin-left_origin + (right_slope-left_slope)*np.asarray(rows)
            if widths[0] < .055*width or widths[-1] < 1.25*widths[0]:
                continue
            if best is None or len(rows) > best[0]:
                y = rows[len(rows)//2]
                x = (left_origin+right_origin+(left_slope+right_slope)*y)/2
                hit = Landmark("ladder-climb",float(x/width),float(y/height),
                               float(widths[-1]/width),"converging-bronze-rungs")
                best = len(rows),hit
    return best[1] if best else None


def hud_edges(image):
    blue = np.asarray(image.getchannel("B"))
    return cv2.subtract(blue, cv2.GaussianBlur(blue, (0, 0), 1.8))


@lru_cache(maxsize=1)
def ladder_control_templates():
    # Three labels and their boxed keys, cropped from a recorded climb at 1920px.
    with Image.open(HERE / "checkpoint-references" / "ladder-climb-controls.png") as image:
        reference = hud_edges(image)
    return tuple((factor, cv2.resize(reference, None, fx=factor, fy=factor))
                 for factor in (1., .94, 1.06))


def ladder_climb_controls(image):
    """The game shows UP/W, DOWN/S and SLIDE/L-Shift together while attached."""
    w, h = image.size
    if w < 640 or h < 320:
        return None
    left, top = round(.8*w), round(.75*h)
    region = image.crop((left, top, w, h)).convert("RGB").resize(
        (round((w-left)*1920/w), round((h-top)*1920/w)), Image.Resampling.BILINEAR)
    edges = hud_edges(region)
    for factor, template in ladder_control_templates():
        if any(a < b for a,b in zip(edges.shape,template.shape)):
            continue
        _, score, _, (x,y) = cv2.minMaxLoc(cv2.matchTemplate(edges,template,cv2.TM_CCOEFF_NORMED))
        if score < .60:
            continue
        # Boxed keys are common across HUD modes. Verify each word to the left
        # of its own key, allowing for the slight motion of the helmet display.
        for rect in ((64,8,91,33), (39,38,92,67), (2,70,52,96)):
            l,t,r,b = (round(value*factor) for value in rect)
            word = template[t:b,l:r]
            search = edges[max(0,y+t-3):y+b+3, max(0,x+l-3):x+r+3]
            if cv2.matchTemplate(search,word,cv2.TM_CCOEFF_NORMED).max() < .55:
                break
        else:
            # Mounted movement uses W alone. Never aim the camera at the HUD.
            return Landmark("ladder-climb", .5, .5, 1., "ladder-climb-controls")
    return None


def projected_ladder(rails, rungs, width, height):
    """Fit repeated bronze bars between the rails of a close, angled ladder."""
    if len(rungs) < 4:
        return None
    bars = np.asarray(rungs)
    bar_x, bar_y, bar_width, bar_slope = bars.T
    best = None
    for index, (left, lt, lb, ls) in enumerate(rails):
        for right, rt, rb, rs in rails[index+1:]:
            top, bottom = max(lt,rt), min(lb,rb)
            if (bottom-top < .24*height or max(lb-lt,rb-rt) < .50*height
                    or abs(ls-rs) > .30):
                continue
            left_x = left + ls*(bar_y-(lt+lb)/2)
            right_x = right + rs*(bar_y-(rt+rb)/2)
            span = right_x-left_x
            center = (right_x+left_x)/2
            valid = ((span > .14*width) & (span < .58*width)
                     & (abs(bar_x-center) < .14*span)
                     & (bar_width > .46*span) & (bar_width < 1.05*span)
                     & (bar_y > top-.16*height) & (bar_y < bottom+.16*height))
            if np.count_nonzero(valid) < 4:
                continue
            # Compare rung heights at the middle of the ladder. The visible
            # glints and edges end at different x positions on an angled bar.
            heights = (bar_y + bar_slope*(center-bar_x))[valid]
            widths, slopes = span[valid], bar_slope[valid]
            groups = []
            for j in heights.argsort():
                if not groups or heights[j]-heights[groups[-1][0]] > .14*widths[j]:
                    groups.append([])
                groups[-1].append(j)
            rows = np.array([np.median(heights[g]) for g in groups])
            tilts = np.array([np.median(slopes[g]) for g in groups])
            spans = np.array([np.median(widths[g]) for g in groups])
            for n in range(len(rows)-3):
                y = rows[n:n+4]
                tilt = tilts[n:n+4]
                gaps = np.diff(y)
                spacing = gaps/spans[n:n+3]
                if (y[-1]-y[0] < .24*height or min(spacing) < .22 or max(spacing) > .65
                        or np.any(abs(np.diff(gaps)) > .23*np.maximum(gaps[:-1],gaps[1:]))):
                    continue
                # The bars share a vanishing point. Through a fixed x, their
                # slopes vary linearly with height; flat vent slats fail here.
                change = tilt[-1]-tilt[0]
                expected = tilt[0]+(y-y[0])*change/(y[-1]-y[0])
                deviation = max(abs(tilt-expected))
                if abs(change) < .07 or deviation > .067:
                    continue
                quality = .02*sum(len(g) for g in groups[n:n+4]) + (bottom-top)/height - deviation
                if best is None or quality > best[0]:
                    middle = float(np.clip(height/2, y[0], y[-1]))
                    lx = left + ls*(middle-(lt+lb)/2)
                    rx = right + rs*(middle-(rt+rb)/2)
                    best = quality, Landmark("ladder-base",float((lx+rx)/(2*width)),middle/height,
                                             float((rx-lx)/(.071*width)), "projected-bronze-rungs")
    return best[1] if best else None


def ladder_geometry(image):
    """Locate the bronze cargo ladder by its side rails and repeating rungs."""
    width = min(960,image.width)
    rgb = np.asarray(image.convert("RGB").resize(
        (width, round(width*image.height/image.width)), Image.Resampling.BILINEAR))
    height = rgb.shape[0]
    hsv = cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)
    bronze = (hsv[:,:,0] >= 5) & (hsv[:,:,0] <= 28) & (hsv[:,:,1] >= 60) & (hsv[:,:,2] >= 35)
    gray = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    segments = cv2.createLineSegmentDetector().detect(gray)[0]
    if segments is None:
        return None
    rails, sloping_rails, rungs = [], [], []
    near_rails, tilted_rungs = [], []
    for x1,y1,x2,y2 in segments.reshape(-1,4):
        dx,dy = x2-x1,y2-y1
        upright = abs(dy) >= 36 and abs(dx) < .17*abs(dy)
        sloping = abs(dy) > 50 and .24*abs(dy) < abs(dx) < 1.5*abs(dy)
        horizontal = 13 <= abs(dx) <= .8*width and abs(dy) < .22*abs(dx)
        close_rail = abs(dy) >= .14*height and abs(dx) < .24*abs(dy)
        tilted = .065*width <= abs(dx) <= .60*width and abs(dy) < .50*abs(dx)
        if not (upright or sloping or horizontal or close_rail or tilted):
            continue
        sample = np.linspace(.12,.88,7)
        x = np.clip((x1+sample*dx).astype(int),1,width-2)
        y = np.clip((y1+sample*dy).astype(int),1,height-2)
        # A rung's glint can be neutral white, so sample the metal immediately
        # above and below the edge as well as the edge itself.
        warm = bronze[y,x] | (bronze[y,x-1] | bronze[y,x+1] if upright or sloping or close_rail
                              else bronze[y-1,x] | bronze[y+1,x])
        if np.count_nonzero(warm) < 4:
            continue
        if close_rail:
            near_rails.append(((x1+x2)/2,min(y1,y2),max(y1,y2),dx/dy))
        if tilted:
            tilted_rungs.append(((x1+x2)/2,(y1+y2)/2,abs(dx),dy/dx))
        if upright:
            rails.append(((x1+x2)/2,min(y1,y2),max(y1,y2),dx/dy))
        elif sloping:
            sloping_rails.append((dx/dy,x1-dx/dy*y1,min(y1,y2),max(y1,y2)))
        elif horizontal:
            rungs.append(((x1+x2)/2,(y1+y2)/2,abs(dx)))
    near = projected_ladder(sorted(near_rails), tilted_rungs, width, height)
    if near:
        return near
    if len(rungs) < 4:
        return None
    bars = np.array(rungs)
    climbing = climbing_ladder(sloping_rails,bars,width,height)
    if climbing:
        return climbing
    rails.sort()
    best = None
    for index,(left,t1,b1,s1) in enumerate(rails):
        for right,t2,b2,s2 in rails[index+1:]:
            top,bottom = max(t1,t2),min(b1,b2)
            middle = (top+bottom)/2
            lx = left+s1*(middle-(t1+b1)/2)
            rx = right+s2*(middle-(t2+b2)/2)
            span = rx-lx
            if not 18 <= span <= .45*width or bottom-top < 1.28*span or abs(s1-s2) > .12:
                continue
            center = (lx+rx)/2
            predicted_x = center+(s1+s2)/2*(bars[:,1]-middle)
            mask = ((bars[:,1] >= top-.10*span) & (bars[:,1] <= bottom+.10*span)
                    & (abs(bars[:,0]-predicted_x) < .15*span)
                    & (bars[:,2] >= .53*span) & (bars[:,2] <= 1.16*span))
            heights = sorted(bars[mask,1])
            rows = []
            for y in heights:
                if not rows or y-rows[-1] > .15*span:
                    rows.append(y)
            if len(rows) < 4:
                continue
            gaps = np.diff(rows)
            spacing = np.median(gaps)
            # Each neighboring pair of rungs has the same spacing apart from
            # foreshortening. Four separate bars must agree on at least 3 gaps.
            consistent = np.count_nonzero(abs(gaps-spacing) <= .23*spacing)
            if not .23*span <= spacing <= .75*span or consistent < max(3,.65*len(gaps)):
                continue
            quality = consistent + .25*len(rows)
            if best is None or quality > best[0]:
                best = quality,Landmark("ladder-base",float(center/width),float(middle/height),
                                        float(span/(.071*width)), "bronze-rails-and-rungs")
    return best[1] if best else None


UPPER_ENTRY = {
    "upper-entry-far": ((0,0,112,18), (31,25,79,68)),
    "upper-entry-middle": ((0,0,114,21), (35,21,85,71)),
    "upper-entry-near": ((0,0,113,21), (32,27,82,75)),
}


@lru_cache(maxsize=24)
def entry_templates(width, factor):
    def scaled(name, rect=None):
        with Image.open(HERE / "checkpoint-references" / (name + ".png")) as image:
            if rect is not None:
                image = image.crop(rect)
            glyphs = cv2.subtract(np.asarray(image.convert("L")),185)
        scale = width/1920*factor
        return cv2.resize(glyphs, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)

    words = tuple(scaled(name,word) for name,(word,key) in UPPER_ENTRY.items())
    keys = tuple(scaled(name,key) for name,(word,key) in UPPER_ENTRY.items())
    return words, (*keys, scaled("upper-entry-flash"))


@lru_cache(maxsize=1)
def chair_padding_templates():
    # One previously demonstrated chair, from original frame 8801. Only the
    # two upholstered sections are compared, so walking changes to the cabin,
    # the door surround and the upright posts do not invalidate the chair.
    with Image.open(HERE / "checkpoint-references" / "upper-chair-padding.png") as image:
        reference = np.array(image.convert("L"))
    templates = []
    for scale in np.geomspace(.29, 2.20, 21):
        ratio = scale * 560 / 960
        def resize(patch):
            return cv2.resize(patch, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
        templates.append((float(scale), resize(reference[39:157, :]), resize(reference[:35, 24:87])))
    return templates


def upper_chair_backrest(image):
    """Track the padded chair, independently of its numbered station or input prompt."""
    if image.width < 320 or image.height < 160:
        return None
    width, height = 560, round(560 * image.height / image.width)
    rgb = np.asarray(image.convert("RGB").resize((width, height), Image.Resampling.BILINEAR))
    left, top = round(.15 * width), round(.08 * height)
    scene = cv2.cvtColor(rgb[top:, left:width-left], cv2.COLOR_RGB2GRAY)
    best, hit = .63, None
    for scale, padding, headrest in chair_padding_templates():
        ratio = scale * width / 960
        ph, pw = padding.shape
        if ph >= scene.shape[0]:
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(scene, padding, cv2.TM_CCOEFF_NORMED))
        if score <= best:
            continue
        # The red trapezoidal headrest is centered a fixed distance above
        # the white double-chevron backrest, even as the player looks down.
        hx, hy = x + round(24*ratio), y - round(39*ratio)
        slack = max(3, round(8*ratio))
        x0, y0 = max(0, hx-slack), max(0, hy-slack)
        hh, hw = headrest.shape
        x1 = min(scene.shape[1], hx+hw+slack+1)
        y1 = min(scene.shape[0], hy+hh+slack+1)
        if y1-y0 < hh or x1-x0 < hw:
            continue
        area = scene[y0:y1,x0:x1]
        _, score2, _, (mx,my) = cv2.minMaxLoc(cv2.matchTemplate(area, headrest, cv2.TM_CCOEFF_NORMED))
        quality = min(score, score2)
        if quality <= best:
            continue
        px, py = left + x + pw//2, top + y + ph//2
        head_x, head_y = left+x0+mx+hw//2, top+y0+my+hh//2
        radius = max(1, round(5*ratio))
        def fabric(cx, cy):
            return np.median(rgb[cy-radius:cy+radius+1,cx-radius:cx+radius+1],axis=(0,1))
        red, green, blue = fabric(px, py)
        head_red, head_green, _ = fabric(head_x, head_y)
        if (green < 65 or abs(green-blue) > 28 or not green < red < 1.75*green
                or head_red < 1.35*head_green or green-head_green < 22):
            continue
        best = quality
        hit = Landmark("turret-seat", px/width, (top+y+.68*ph)/height, scale,
                       "upper-chair-padding-and-headrest")
    return hit


def upper_seat_prompt(image):
    """Locate the world-space ENTER TURRET text and its outlined or pulsing key."""
    if image.width < 640 or image.height < 320:
        return None
    width = min(1920, image.width)
    height = round(image.height*width/image.width)
    left, top = round(.18*width), round(.10*height)
    gray = image.convert("L").resize((width,height), Image.Resampling.BILINEAR)
    light = cv2.subtract(np.asarray(gray.crop((left,top,width-left,round(.96*height)))),185)
    for factor in (1., .95, 1.05):
        words, keys = entry_templates(width,factor)
        scale = width/1920*factor
        for word in words:
            _, score, _, (x,y) = cv2.minMaxLoc(cv2.matchTemplate(light, word, cv2.TM_CCOEFF_NORMED))
            if score < .68:
                continue
            # The separate boxed key sits directly under the action text. In
            # alternating game frames its whole face lights up and hides F.
            center = x + word.shape[1]/2
            x0, y0 = max(0,round(center-36*scale)), y+round(11*scale)
            area = light[y0:y0+round(74*scale), x0:x0+round(72*scale)]
            for key in keys:
                if any(a < b for a,b in zip(area.shape,key.shape)):
                    continue
                _, score, _, (kx,ky) = cv2.minMaxLoc(cv2.matchTemplate(area,key,cv2.TM_CCOEFF_NORMED))
                key_center = x0+kx+key.shape[1]/2
                if score >= .71 and abs(key_center-center) <= 6*scale:
                    return Landmark("enter-turret", (left+key_center)/width,
                                    (top+y0+ky+key.shape[0]/2)/height, factor,
                                    "upper-entry-word-and-key")
    return None


def start_ladder(image):
    """Localize the rails beside the LOWER DECK sign when the camera points at the floor."""
    if image.width < 640 or image.height < 320:
        return None
    width = min(1440,image.width)
    gray = np.asarray(image.convert("L").resize(
        (width, round(width*image.height/image.width)), Image.Resampling.BILINEAR))
    points, descriptors = shared.features(gray, 3500)
    if descriptors is None or len(descriptors) < 9:
        return None
    matcher = cv2.FlannBasedMatcher(dict(algorithm=1,trees=4),dict(checks=40))
    matcher.add([descriptors])
    matcher.train()
    match = match_view(START_LADDER, gray, points, matcher)
    return match[1] if match else None


def observe(image):
    """Locate demonstrated route landmarks. All centers refer to the supplied game image."""
    if image.width < 320 or image.height < 160:
        return ()
    attached = ladder_climb_controls(image)
    if attached is not None:
        # The wall at the landing enters view before the character dismounts.
        return (attached,)
    width = min(1440,image.width)
    gray = np.asarray(image.convert("L").resize(
        (width, round(width*image.height/image.width)), Image.Resampling.BILINEAR))
    points, desc = shared.features(gray, 3500)
    if desc is None or len(desc) < 9:
        return ()
    matcher = cv2.FlannBasedMatcher(dict(algorithm=1,trees=4),dict(checks=40))
    matcher.add([desc])
    matcher.train()
    hits = {}
    for name in (*VIEWS,*SHARED_VIEWS):
        match = match_view(name,gray,points,matcher)
        if match is not None:
            score, hit = match
            if hit.name not in hits or score > hits[hit.name][0]:
                hits[hit.name] = (score,hit)
    result = [pair[1] for pair in hits.values()]
    if not hits or set(hits) <= {"upper-landing","catwalk-end"}:
        panel = power_plant_grooves(image)
        if panel:
            # Where the grooves agree, their separation adjudicates an
            # approach view and end-wall reference appearing in the same frame.
            same = hits.get(panel.name)
            # A single confident physical end-wall registration can also be
            # oblique. It retains its calibrated scale in that view.
            if panel.name == "catwalk-end" or not hits or len(hits) > 1 or same:
                result = [same[1] if same else panel]
    if not result:
        geometry = bronze_crest(image) or ladder_geometry(image) or power_plant_panel(image)
        if geometry:
            result.append(geometry)
    if not result or set(hits) == {"upper-turret"}:
        chair = upper_chair_backrest(image)
        if chair:
            result.append(chair)
            prompt = upper_seat_prompt(image)
            if prompt:
                result.append(prompt)
    if "turret-seat" in hits:
        prompt = (upper_seat_prompt(image) or shared.seat_prompt(gray,hits["turret-seat"][1])
                  or shared.nearby_seat_prompt(image))
        if prompt:
            result.append(prompt)
    controls = shared.seated_hud(image)
    if controls:
        result.append(Landmark("turret-controls",controls.x,controls.y,controls.apparent_scale,controls.reference))
    return tuple(result)

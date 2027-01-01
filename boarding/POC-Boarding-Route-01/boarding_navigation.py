"""Perseus upper landing cues from the heading tape and the rotating minimap."""
import math
import time
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from compass_leg import scan
from visible_crop import Covered, client_rect, screen_pixels, unobstructed


class LadderRelease:
    """Release W as the landing wall replaces the rungs, before the HUD catches up."""
    def __init__(self, run, finishing=False):
        self.run = run
        self.finishing = finishing
        self.next_check = 0.

    def is_set(self):
        from exit_turret_route import on_foot
        from upper_turret_route import upper_checkpoints
        now = time.monotonic()
        if now < self.next_check:
            return False
        self.next_check = now + .075
        rect = self.run.rect
        hwnd = self.run.source.hwnd
        self.run.port.check()
        try:
            unobstructed(hwnd, rect, False)
            frame = screen_pixels(rect)
            self.run.port.check()
            unobstructed(hwnd, rect, False)
            if on_foot(frame):
                return True
            if self.finishing:
                return upper_checkpoints.ladder_climb_controls(frame) is None
            preview = frame.reduce(max(1, frame.width // 960))
            return upper_checkpoints.bronze_crest(preview) is not None
        except (Covered, OSError):
            return True


def signed_angle(degrees):
    return (degrees + 180) % 360 - 180


def compass_angle(rows):
    ticks = []
    for x, y, word in rows:
        if not word.isdecimal() or not 0.1 < y < 0.87:
            continue
        value = int(word)
        if value < 360 and value % 30 == 0:
            # Windows OCR gives the left edge of the first word.
            ticks.append((x + 0.0048 * len(word), y, value))
    estimates = []
    for i, (x, y, value) in enumerate(ticks):
        for x2, y2, value2 in ticks[i + 1:]:
            delta = (value2 - value) % 360
            if delta not in (30, 60, 90) or abs(y2-y) > .12:
                continue
            spacing = (x2-x) * 30 / delta
            if .14 < spacing < .24 and x-.06 < .5 < x2+.06:
                estimates.append((value + (.5-x)*30/spacing) % 360)
    if not estimates or any(abs(signed_angle(x-estimates[0])) > 4 for x in estimates):
        return None
    return (estimates[0] + np.mean([signed_angle(x-estimates[0]) for x in estimates])) % 360


def read_compass(strip):
    rows = scan(strip, (0,.21,1,.8), 1)
    bearing = compass_angle(rows)
    if bearing is not None:
        return bearing
    r, g, b = np.asarray(strip.convert("RGB"),dtype=np.int16).transpose(2,0,1)
    lit = ((b > 120) & (g > 100) & (b-r > 10)).astype(np.uint8)
    lit = cv2.dilate(lit, np.ones((2,2),np.uint8))
    lettering = Image.fromarray(255*(1-lit)).convert("RGB")
    return compass_angle(scan(lettering,(0,.24,1,.78),2))


def read_navigation_heading(run):
    # The normal paired play view excludes the compass along with the Stop HUD.
    # Read only an unobstructed center strip from the eligible game client.
    run.port.check()
    hwnd = run.source.hwnd
    x, y, width, height = client_rect(hwnd)
    rect = (x+width//3, y, width//3, round(height*.054))
    try:
        unobstructed(hwnd, rect, False)
        strip = screen_pixels(rect)
        run.port.check()
        unobstructed(hwnd, rect, False)
        bearing = read_compass(strip)
    except (Covered, OSError):
        bearing = None
    run.port.check()
    return bearing


def map_corner(im):
    box = (0, 0, round(im.width*185/960), round(im.width*155/960))
    return cv2.resize(np.asarray(im.crop(box).convert("RGB")), (370,310),
                      interpolation=cv2.INTER_AREA)


def arrow_ink(rgb):
    red, green, blue = rgb.astype(np.int16).transpose(2,0,1)
    return ((green-red).clip(0,255)*((green-blue+55).clip(0,55)/55)).astype(np.uint8)


@lru_cache(1)
def arrow_templates():
    with Image.open(Path(__file__).with_name("upper-front.jpg")) as upper:
        arrow = arrow_ink(map_corner(upper))[149:171,178:200].copy()
    return [cv2.resize(arrow,None,fx=z,fy=z) for z in (.8,.9,1.,1.1,1.22,1.34,1.48)]


def player_arrow(corner):
    # Both the rectangular and circular map project the same green chevron.
    # The circular map shifts its center as the player looks at the console.
    ink = arrow_ink(corner)
    scores = np.full(ink.shape, -1, dtype=np.float32)
    for ref in arrow_templates():
        h,w = ref.shape
        match = cv2.matchTemplate(ink,ref,cv2.TM_CCOEFF_NORMED)
        area = scores[h//2:h//2+match.shape[0], w//2:w//2+match.shape[1]]
        np.maximum(area,match,out=area)
    _,best,_,(x,y) = cv2.minMaxLoc(scores)
    scores[max(0,y-15):y+16,max(0,x-15):x+16] = -1
    if best < .70 or best-float(scores.max()) < .085:
        return None
    return np.array([x,y])/2


def labelled_bay_direction(corner, player, bay, bay_height, stats, centers):
    # At the end of the turn only the tip of the opposite docking bay may
    # remain above the crop. Verify its axis against the printed CARGO BAY
    # label before using either side of that axis as a direction.
    fits = []
    for (left,top,width,height,area),center in zip(stats,centers):
        if top!=0 or not (4<=width<=18 and 1<=height<=5 and 6<=area<=60):
            continue
        tip = np.array([center[0], height-bay_height/2])
        axis = bay-tip
        if not 68<np.linalg.norm(axis*[1.,1.23])<93:
            continue
        axis /= np.linalg.norm(axis)
        offset=(tip+bay)/2-player
        normal=np.array([axis[1],-axis[0]])
        distance=np.dot(normal,offset)
        if abs(np.dot(offset,axis))<12 and 10<abs(distance)<38:
            fits.append((axis, normal*np.sign(distance)))
    if len(fits)!=1:
        return None
    axis, direction = fits[0]
    angle=(math.degrees(math.atan2(axis[1],axis[0]))+90)%180-90
    x,y = np.rint(2*player).astype(int)
    rotation = cv2.getRotationMatrix2D((float(x),float(y)),angle,1.)
    horizontal = cv2.warpAffine(corner,rotation,(corner.shape[1],corner.shape[0]))
    above = np.dot(rotation[1,:2],direction)<0
    top,bottom = (y-66,y-3) if above else (y+3,y+66)
    patch=horizontal[max(0,top):min(bottom,corner.shape[0]),max(0,x-88):x+88]
    if not patch.size:
        return None
    try:
        rows = scan(Image.fromarray(patch),(0,0,1,1),3)
    except OSError:
        return None
    if sum(word.strip().casefold()=="cargo bay" for _,_,word in rows)!=1:
        return None
    return signed_angle(math.degrees(math.atan2(direction[0],-direction[1]))-4)


def map_bearing(im):
    """Angle toward the interior from the paired blue bays around the player arrow."""
    corner = map_corner(im)
    small = cv2.resize(corner,(185,155),interpolation=cv2.INTER_AREA)
    hue, sat, value = cv2.split(cv2.cvtColor(small, cv2.COLOR_RGB2HSV))
    mask = ((hue > 83) & (hue < 112) & (sat > 65) & (value > 180)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3,3), np.uint8))
    _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    bay_indices = [i for i,(_,_,w,h,area) in enumerate(stats[1:],start=1)
                   if 14 <= w <= 38 and 11 <= h <= 34 and 175 <= area <= 500]
    bays = centers[bay_indices]
    # The tilted map projects the same two docking bays 82 pixels apart
    # horizontally but only about 63 vertically during the half-turn.
    pairs = [(a, b) for i, a in enumerate(bays) for b in bays[i+1:]
             if 68 < np.linalg.norm((a-b)*[1.,1.23]) < 93]
    clipped = False
    if not pairs and len(bays)==1:
        # The upper edge of the paired game capture cuts through the far
        # docking bay on a displaced circular HUD. Require its visible cyan
        # footprint, a complete opposite bay and the same player geometry.
        top_parts = [center for (_,y,w,h,area),center in zip(stats[1:],centers[1:])
                     if y==0 and 13<=w<=33 and 8<=h<=23 and 75<=area<175]
        pairs = [(bays[0],part) for part in top_parts if bays[0][1]-part[1]>40
                 and 68<np.linalg.norm((bays[0]-part)*[1.,1.23])<93]
        clipped = True
    if len(pairs)>1 or not bay_indices:
        return None
    player = player_arrow(corner)
    if player is None:
        return None
    if not pairs:
        if len(bays)!=1:
            return None
        height = stats[bay_indices[0],3]
        return labelled_bay_direction(corner,player,bays[0],height,stats[1:],centers[1:])
    a, b = pairs[0]
    # Choose the line normal on the bay side of the player. Using the axis
    # rather than just the midpoint keeps the heading stable as we walk.
    offset = (a+b)/2 - player
    if abs(np.dot(offset,a-b))/np.linalg.norm(a-b) > 18:
        return None
    direction = np.array([a[1]-b[1], b[0]-a[0]])
    dot = np.dot(direction,offset)/np.linalg.norm(direction)
    if abs(dot) < 4:
        return None
    if clipped and not 10<abs(dot)<38:
        return None
    direction *= np.sign(dot)
    return signed_angle(math.degrees(math.atan2(direction[0],-direction[1]))-4)

"""Read-only visual checkpoints for the RSI Perseus lower-turret training route."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Landmark:
    name: str
    x: float
    y: float
    apparent_scale: float
    reference: str


# Boxes and aim points use half of the reference crop's native pixel size.
# Verify separate details after matching the overall geometry. Shared cabin
# fixtures alone cannot identify which turret the player is facing.
CHECKPOINTS = {
    "lower-deck": (
        (207,115),
        ((111,94,182,112,.64), (208,74,242,127,.50), (115,225,310,242,.68)),
    ),  # LOWER DECK door lettering, physical center keypad, closed bottom stripe
    "open-passage": (
        (265,196),
        ((31,78,173,216,.60), (408,89,578,233,.60), (209,112,326,205,.70)),
    ),  # left and right inner bulkheads and the red stair treads in the opening
    "lower-turret": (
        (87,78),
        ((18,30,27,40,.74), (9,38,28,46,.73), (51,29,82,38,.71), (44,134,133,151,.66)),
    ),  # fixed 02 LOWER placard, LOWER TURRET on door, closed threshold
    "upper-turret": (
        (142,104),
        ((31,31,44,47,.74), (17,46,46,55,.73), (76,28,125,38,.71), (64,194,199,212,.66)),
    ),  # fixed 01 UPPER placard, UPPER TURRET on door, closed threshold
    "open-corridor": (
        (264,200),
        ((29,70,154,237,.58), (397,54,575,202,.58), (209,156,327,245,.70)),
    ),
    "turret-seat": (
        (155,156),
        ((112,36,182,90,.63), (104,190,207,250,.56), (27,241,71,345,.57)),
    ),  # headrest, lower back, chair arm. Requires earlier proof of station 02.
    "lower-seated": (
        (300,111),
        ((66,48,165,94,.64), (416,53,508,104,.65), (257,73,340,128,.72)),
    ),  # both sides of the ventral enclosure and the grounded ship leg beyond
    "deck-close": (
        (307,112), ((127,99,236,121,.72), (291,63,323,145,.64), (124,295,429,331,.68)),
    ),
    "passage-middle": (
        (260,141), ((173,57,209,209,.52), (221,103,303,207,.70), (303,77,337,208,.56)),
    ),
    # The near walls shift independently with viewpoint. Register just the
    # stairs, then verify the two handrails and illuminated striped threshold.
    "corridor-stairs": (
        (78,111), ((17,76,40,111,.62), (117,75,139,112,.62), (45,97,114,135,.71)),
    ),
    "corridor-stairs-near": (
        (116,195), ((21,145,52,193,.62), (180,135,209,191,.60), (68,173,169,221,.71)),
    ),
    # When looking down on the climb the header and handrails can leave the
    # view. Register three successive treads, using their distinct corners and
    # the recessed risers between them. This gives a bearing, not a station ID.
    "corridor-stair-treads": (
        (88,39), ((24,14,70,37,.63), (100,40,153,64,.62), (21,67,90,100,.64)),
    ),
    "corridor-stair-treads-near": (
        (155,49), ((48,34,105,74,.65), (202,88,278,133,.64), (38,155,118,205,.65)),
    ),
    "station-threshold": (
        (236,33), ((136,88,343,117,.85), (149,155,343,201,.46), (369,43,425,140,.46)),
    ),  # Stair/rail approach is usable after confirming station identity.
    "lower-threshold-close": (
        (241,173), ((155,407,212,421,.77), (216,404,269,419,.73),
                    (427,16,475,93,.60), (65,311,360,352,.70)),
    ),  # LOWER TURRET on the step, illuminated panel and closed striped sill.
    "lower-open-door": (
        (201,219), ((28,66,55,82,.78), (24,82,57,92,.76),
                    (71,27,96,98,.59), (178,191,221,234,.55)),
    ),  # The 02 and LOWER markings, jamb, and exposed seat identify the open station.
    "lower-door-cropped-header": (
        (187,115), ((47,1,73,11,.75), (43,13,77,22,.77), (124,0,177,8,.77),
                    (122,207,263,228,.66)),
    ),  # Part of the 02, its LOWER placard, LOWER TURRET on the door and its striped sill.
    "seat-far": (
        (108,107), ((85,43,139,77,.64), (79,77,141,141,.67), (57,144,159,193,.63)),
    ),
    "chair-near-frontal": (
        (84,58), ((66,5,102,31,.64), (58,38,110,110,.59),
                  (34,33,62,86,.68), (104,16,119,30,.65), (116,36,128,57,.67)),
    ),  # Headrest, backrest, left rail, and two details on the right rail clear of the rear wall.
    "chair-high-back": (
        (92,179), ((64,14,124,50,.62), (62,57,123,97,.60),
                   (8,102,60,144,.60), (132,103,170,148,.62)),
    ),  # Branded, perforated headrest and the two visible shoulder contours at arm's length.
    "chair-at-threshold": (
        (55,46), ((45,14,66,33,.70), (36,37,73,66,.70), (36,70,74,87,.66)),
    ),  # Headrest, backrest and seat cushion, seen through the open station door.
    "seated-stable": (
        (207,44), ((27,20,88,68,.62), (329,20,407,63,.62), (169,25,244,84,.70)),
    ),
}

TAGS = {
    "chair-high-back":"turret-seat",
    "chair-near-frontal":"turret-seat",
    "open-corridor":"open-passage", "passage-middle":"open-passage",
    "corridor-stairs":"open-passage", "corridor-stairs-near":"open-passage",
    "corridor-stair-treads":"open-passage", "corridor-stair-treads-near":"open-passage",
    "deck-close":"lower-deck", "seat-far":"turret-seat", "seated-stable":"lower-seated",
    "lower-threshold-close":"lower-turret",
    "chair-at-threshold":"turret-seat",
    "lower-open-door":"lower-turret",
    "lower-door-cropped-header":"lower-turret",
}


def features(gray, max_points):
    detector = cv2.SIFT_create(nfeatures=max_points, contrastThreshold=.018)
    keys, desc = detector.detectAndCompute(gray, None)
    return np.float32([k.pt for k in keys]), desc


@lru_cache(maxsize=len(CHECKPOINTS))
def reference(name):
    path = Path(__file__).with_name("checkpoint-references") / f"{name}.png"
    with Image.open(path) as image:
        gray = np.asarray(image.convert("L"))
    return gray, *features(gray, 1200)


def locate(name, gray, points, descriptors):
    ref, ref_points, ref_desc = reference(name)
    pairs = cv2.BFMatcher().knnMatch(ref_desc, descriptors, k=2)
    unique = {a.trainIdx: a for a, b in pairs if a.distance < .73 * b.distance}
    if len(unique) < 12:
        return None
    src = ref_points[[m.queryIdx for m in unique.values()]]
    dst = points[list(unique)]
    fit, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3)
    if fit is None:
        return None
    support = src[mask.ravel() != 0]
    scale = np.linalg.norm(fit[:, 0])
    # Foreshortened chair and stair surfaces have greater perspective variation.
    # Their appearance checks below still require details across the structure.
    support_ratio = .30 if name in ("turret-seat", "station-threshold") else .37
    min_span = [.17 * ref.shape[1], .14 * ref.shape[0]]
    if (len(support) < max(12, support_ratio * len(src)) or not .15 < scale < 3.8
            or fit[0, 0] <= 0 or abs(fit[1, 0]) > .20 * scale
            or np.any(np.ptp(support, axis=0) < min_span)):
        return None
    aligned = cv2.warpAffine(gray, fit, (ref.shape[1], ref.shape[0]),
                             flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    aim, boxes = CHECKPOINTS[name]
    # Registration error under perspective or normal head sway can vary by
    # several pixels across the door. Keep each semantic check local.
    for x1, y1, x2, y2, minimum in boxes:
        left, top, right, bottom = (2*x1, 2*y1, 2*x2, 2*y2)
        patch = ref[top:bottom, left:right]
        observed = aligned[max(0, top-8):bottom+8, max(0, left-8):right+8]
        if cv2.matchTemplate(observed, patch, cv2.TM_CCOEFF_NORMED).max() < minimum:
            return None
    x, y = fit @ [2*aim[0], 2*aim[1], 1]
    tag = TAGS.get(name, name)
    return Landmark(tag, float(x / gray.shape[1]), float(y / gray.shape[0]),
                    float(scale * 1920 / gray.shape[1]), name)


@lru_cache(maxsize=6)
def prompt_template(name):
    path = Path(__file__).with_name("checkpoint-references") / f"{name}.png"
    with Image.open(path) as im:
        return np.asarray(im)


def seat_prompt(gray, seat):
    # HUD lettering is almost constant in screen pixels. Compare the words
    # and boxed F separately, only over the localized chair's upper back.
    height, width = gray.shape
    cx, cy = int(seat.x * width), int(seat.y * height)
    dx, dy = round(.075 * width), round(.14 * height)
    x0, y0 = max(0, cx-dx), max(0, cy-dy)
    region = gray[y0:cy+dy, x0:cx+dx]
    for fraction in (.85, 1., 1.15):
        scale = width / 1920 * fraction
        word, key = (cv2.resize(prompt_template(name), None, fx=scale, fy=scale,
                                interpolation=cv2.INTER_AREA)
                     for name in ("enter-word", "enter-key"))
        if any(a < b for a, b in zip(region.shape, word.shape)):
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(region, word, cv2.TM_CCOEFF_NORMED))
        if score < .76:
            continue
        center = x + word.shape[1] / 2
        left = max(0, round(center - key.shape[1] / 2) - 6)
        top = max(0, round(y + word.shape[0] * .76) - 4)
        expected = region[top:top+key.shape[0]+12, left:left+key.shape[1]+12]
        if any(a < b for a, b in zip(expected.shape, key.shape)):
            continue
        _, score, _, (kx, ky) = cv2.minMaxLoc(cv2.matchTemplate(expected, key, cv2.TM_CCOEFF_NORMED))
        if score > .82:
            return Landmark("enter-turret", (x0+left+kx+key.shape[1]/2)/width,
                            (y0+top+ky+key.shape[0]/2)/height, seat.apparent_scale, seat.reference)
    return None


def nearby_seat_prompt(image):
    """Locate ENTER TURRET and its boxed F anywhere in the central game view."""
    if image.width < 640 or image.height < 320:
        return None
    width = min(1920, image.width)
    height = round(image.height * width / image.width)
    gray = np.asarray(image.convert("L").resize((width,height), Image.Resampling.BILINEAR))
    left, top = round(.15*width), round(.04*height)
    region = gray[top:,left:width-left]
    # Extract light lettering against the perforated backrest as well as the dark seat.
    light = cv2.subtract(region, cv2.GaussianBlur(region, (0,0), 4*width/1920))
    # Bright lettering sometimes falls across the backrest's dark chevrons,
    # which skew a high-pass template. Isolate the bright glyphs in that view.
    bright = np.minimum(light, cv2.subtract(region, 185))
    for layer, prefix, key_offset in ((bright, "bright-enter", 22), (light, "light-enter", 21)):
        hit = match_prompt_layer(layer, prefix, key_offset, width, height, left, top)
        if hit is not None:
            return hit
    return None


def match_prompt_layer(light, prefix, key_offset, width, height, left, top):
    for factor in (1., 1.05, .95, 1.10, .90, 1.15, .85):
        scale = width/1920 * factor
        word, key = (cv2.resize(prompt_template(name), None, fx=scale, fy=scale,
                                interpolation=cv2.INTER_LINEAR)
                     for name in (prefix + "-word", prefix + "-key"))
        _, quality, _, (x,y) = cv2.minMaxLoc(cv2.matchTemplate(light, word, cv2.TM_CCOEFF_NORMED))
        if quality < .65:
            continue
        # The center of the key lines up with the text. Verify its outlined
        # box and the F glyph before returning the exact key center.
        margin = max(3, round(7*scale))
        x0 = max(0, x + (word.shape[1]-key.shape[1])//2 - margin)
        y0 = max(0, y + round(key_offset*scale) - margin)
        nearby = light[y0:y0+key.shape[0]+2*margin, x0:x0+key.shape[1]+2*margin]
        if any(a < b for a,b in zip(nearby.shape,key.shape)):
            continue
        _, quality, _, (kx,ky) = cv2.minMaxLoc(cv2.matchTemplate(nearby, key, cv2.TM_CCOEFF_NORMED))
        if quality < .70:
            continue
        box = nearby[ky:ky+key.shape[0], kx:kx+key.shape[1]]
        glyph = np.s_[round(.28*box.shape[0]):round(.79*box.shape[0]),
                      round(.32*box.shape[1]):round(.71*box.shape[1])]
        if cv2.matchTemplate(box[glyph], key[glyph], cv2.TM_CCOEFF_NORMED).item() < .66:
            continue
        return Landmark("enter-turret", (left+x0+kx+key.shape[1]/2)/width,
                        (top+y0+ky+key.shape[0]/2)/height, factor, prefix + "-word")
    return None


def seated_hud(image):
    """Recognize the turret control legend and EXIT SEAT in the live game HUD."""
    if image.width < 640 or image.height < 320:
        return None
    # The two strings are drawn in the same HUD block even while the view
    # through the turret or the cockpit's multifunction displays change.
    w, h = image.size
    x0, y0 = round(.72*w), round(.74*h)
    width = min(w, 1920)
    scale = width/w
    region = image.crop((x0, y0, w, h)).resize(
        (round((w-x0)*scale), round((h-y0)*scale)), Image.Resampling.BILINEAR)
    gray = np.asarray(region.convert("L"))
    bright = cv2.subtract(gray, cv2.GaussianBlur(gray, (0, 0), 3*width/1920))
    for factor in (1., .90, 1.10):
        size = width/1920 * factor
        word, mode = (cv2.resize(prompt_template(tag), None, fx=size, fy=size,
                                 interpolation=cv2.INTER_LINEAR)
                      for tag in ("exit-seat-word", "turret-gyro-mode"))
        if any(a < b for a, b in zip(bright.shape, word.shape)):
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(bright, word, cv2.TM_CCOEFF_NORMED))
        if score < .66:
            continue
        margin = max(3, round(11*size))
        left = max(0, x-round(24*size)-margin)
        top = max(0, y-round(70*size)-margin)
        search = bright[top:top+mode.shape[0]+2*margin, left:left+mode.shape[1]+2*margin]
        if any(a < b for a,b in zip(search.shape, mode.shape)):
            continue
        if cv2.matchTemplate(search, mode, cv2.TM_CCOEFF_NORMED).max() >= .67:
            return Landmark("lower-seated", .5, .5, factor, "turret-controls-and-exit-seat")
    return None


def observe(image):
    """Return visible landmarks and their normalized centers without sending input."""
    if image.width < 320 or image.height < 160:
        return ()
    width = min(1600, image.width)
    gray = np.asarray(image.convert("L").resize(
        (width, round(width * image.height / image.width)), Image.Resampling.BILINEAR))
    points, descriptors = features(gray, 3500)
    if descriptors is None or len(descriptors) < 2:
        return ()
    result = [hit for name in CHECKPOINTS
              if (hit := locate(name, gray, points, descriptors)) is not None]
    if {"upper-turret", "lower-turret"}.issubset(hit.name for hit in result):
        result = [hit for hit in result if hit.name not in ("upper-turret", "lower-turret")]
    by_name = {hit.name: hit for hit in result}
    if "turret-seat" in by_name:
        prompt = seat_prompt(gray, by_name["turret-seat"])
        if prompt:
            by_name[prompt.name] = prompt
    return tuple(by_name.values())

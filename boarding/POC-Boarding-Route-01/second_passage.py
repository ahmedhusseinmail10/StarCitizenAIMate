"""Find the path beside TORPEDO BAY using independent features on both sides."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from upper_checkpoints import Landmark


ASSETS = Path(__file__).with_name("second-passage")
WIDTH = 840
SIDE = frozenset(("turn at end", "side walkway", "turn right"))
CORRIDOR = frozenset(("turn right", "torpedo bay", "corridor"))


@dataclass(frozen=True)
class PassageView:
    name: str
    left: tuple
    right: tuple
    aim: tuple
    stages: frozenset[str] = SIDE


# The walkway views pair stationary details on either side of the path. The
# closed-door view pairs two inscriptions on its panel instead.
VIEWS = (
    # Standing on the left of the turn: the lower-level hatch beyond the rail
    # and the fixed jamb/outer rib on the right bracket the grated path.
    PassageView("corner-right-of-rail", (16, 112, 267, 344), (375, 28, 635, 297), (433, 240)),
    PassageView("corner-grating", (7, 128, 279, 341), (384, 70, 704, 344), (326, 214)),
    PassageView("side-grating", (2, 142, 202, 339), (242, 24, 407, 328), (187, 242)),
    PassageView("beside-hatch", (2, 43, 292, 328), (324, 12, 578, 326), (211, 258)),
    PassageView("red-passage", (30, 60, 215, 315), (256, 45, 465, 324), (232, 220), CORRIDOR),
    # The pod beside the inside jamb and the opposite end of the red corridor
    # are visible together through the open automatic door.
    PassageView("open-torpedo-threshold", (13, 45, 187, 271), (241, 63, 543, 227),
                (385, 242), frozenset(("turn right", "torpedo bay", "corridor"))),
    # The shut panel has both TORPEDO BAY and a separate emergency-use stencil.
    # Steer between the jambs, slightly left of the TORPEDO BAY lettering.
    PassageView("closed-torpedo-bay", (183, 156, 430, 222), (294, 5, 505, 86),
                (244, 176), frozenset(("turn right", "torpedo bay"))),
)


@lru_cache(maxsize=1)
def sift():
    return cv2.SIFT_create(1600)


@lru_cache(maxsize=None)
def reference(view):
    try:
        with Image.open(ASSETS / (view.name + ".jpg")) as photo:
            gray = np.asarray(photo.convert("L"))
    except OSError:
        return None
    points, descriptors = sift().detectAndCompute(gray, None)
    return gray, np.array([point.pt for point in points]), descriptors


def texture_score(photo, aligned):
    h, w = photo.shape
    scores = []
    for top, bottom in ((0, h // 2), (h // 2, h)):
        for left, right in ((0, w // 2), (w // 2, w)):
            ref = photo[top:bottom, left:right]
            scene = aligned[top:bottom, left:right]
            if ref.std() > 3 and scene.std() > 3 and np.mean(scene == 0) < .06:
                scores.append(float(cv2.matchTemplate(scene, ref, cv2.TM_CCOEFF_NORMED)[0, 0]))
    return np.mean(sorted(scores)[-2:]) if len(scores) >= 2 else 0.


def match_region(box, original, gray, src, dst):
    left, top, right, bottom = box
    inside = ((src[:, 0] >= left) & (src[:, 0] < right) &
              (src[:, 1] >= top) & (src[:, 1] < bottom))
    a, b = src[inside], dst[inside]
    if len(a) < 5:
        return None
    transform, mask = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=3)
    if transform is None:
        return None
    support = a[mask.ravel() != 0]
    scale = np.linalg.norm(transform[:, 0])
    apparent_size = scale * 960 / WIDTH
    if (len(support) < max(5, .35 * len(a)) or not .42 < apparent_size < 2.4 or
            transform[0, 0] <= 0 or abs(transform[1, 0]) > .30 * scale or
            np.any(np.ptp(support, axis=0) < (10, 12))):
        return None
    local = transform.copy()
    local[:, 2] = transform @ (left, top, 1.)
    aligned = cv2.warpAffine(gray, local, (right - left, bottom - top),
                             flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    score = texture_score(original[top:bottom, left:right], aligned)
    if score >= .54:
        return transform, apparent_size, score
    return None


def closed_panel_transform(view, original, gray, src, dst, second_region, min_scale):
    # Both inscriptions are on the same flat moving door. During the turn their
    # perspective changes unequally, particularly near the edge of the screen.
    groups = []
    for left, top, right, bottom in (view.left, second_region):
        groups.append((src[:, 0] >= left) & (src[:, 0] < right) &
                      (src[:, 1] >= top) & (src[:, 1] < bottom))
    if min(np.count_nonzero(group) for group in groups) < 6:
        return None
    use = groups[0] | groups[1]
    transform, mask = cv2.findHomography(src[use], dst[use], cv2.RANSAC, 2.5)
    if transform is None or mask is None:
        return None
    support = mask.ravel().astype(bool)
    aligned = cv2.warpPerspective(gray, transform, original.shape[::-1],
                                  flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    scores = []
    for box, group in zip((view.left, second_region), groups):
        points = src[use][support & group[use]]
        if len(points) < max(6, .4 * np.count_nonzero(group)) or np.any(np.ptp(points, axis=0) < (15, 8)):
            return None
        left, top, right, bottom = box
        scores.append(texture_score(original[top:bottom, left:right], aligned[top:bottom, left:right]))
    if min(scores) < .65:
        return None
    markers = np.float32([view.aim, (view.aim[0]+25, view.aim[1]), (view.aim[0], view.aim[1]+25)])
    target, right, down = cv2.perspectiveTransform(markers[None], transform)[0]
    dx, dy = right-target, down-target
    scale = float(dx[0] / 25 * 960 / WIDTH)
    if (not min_scale < scale < 3.4 or not .5 < dy[1] / max(1.,dx[0]) < 2.
            or abs(dx[1]) > .32*dx[0] or abs(dy[0]) > .40*dy[1]):
        return None
    x, y = target / (WIDTH, gray.shape[0])
    if .07 < x < .93 and .20 < y < .82:
        return (min(scores), float(x), float(y), scale), transform
    return None


def matched_points(view, points, descriptors):
    sample = reference(view)
    if sample is None:
        return None
    original, ref_points, ref_descriptors = sample
    pairs = cv2.BFMatcher().knnMatch(ref_descriptors, descriptors, k=2)
    good = {m.trainIdx: m for m, n in pairs if m.distance < .73 * n.distance}
    if len(good) < 12:
        return None
    src = ref_points[[m.queryIdx for m in good.values()]]
    dst = points[list(good)]
    return original, src, dst


def closed_panel(view, gray, matches):
    original, src, dst = matches
    found = closed_panel_transform(view, original, gray, src, dst, view.right, .44)
    if found is None:
        # At triggering distance the emergency stencil can be clipped by the
        # screen edge. The upright override handle and TORPEDO BAY still agree.
        found = closed_panel_transform(view, original, gray, src, dst, (34, 82, 110, 179), 1.35)
    return found


def locate(view, gray, points, descriptors):
    matches = matched_points(view, points, descriptors)
    if matches is None:
        return None
    if view.name == "closed-torpedo-bay":
        panel = closed_panel(view, gray, matches)
        return panel[0] if panel else None
    original, src, dst = matches
    rail = match_region(view.left, original, gray, src, dst)
    jamb = match_region(view.right, original, gray, src, dst)
    if not rail or not jamb or not .60 < rail[1] / jamb[1] < 1.65:
        return None
    # The near doorframe grows faster than the far railing. Allow that depth
    # difference but require both transforms to predict the same stretch of path.
    x, y = rail[0] @ (*view.aim, 1)
    jx, jy = jamb[0] @ (*view.aim, 1)
    if abs(x - jx) > .13 * WIDTH or abs(y - jy) > .20 * gray.shape[0]:
        return None
    x, y = float(x / WIDTH), float(y / gray.shape[0])
    if .10 < x < .90 and .18 < y < .87:
        return min(rail[2], jamb[2]), x, y, float(jamb[1])
    return None


def scene_features(frame):
    size = WIDTH, round(WIDTH * frame.height / frame.width)
    gray = np.asarray(frame.convert("L").resize(size, Image.Resampling.BILINEAR))
    points, descriptors = sift().detectAndCompute(gray, None)
    if descriptors is None or len(points) < 15:
        return None
    return gray, np.array([point.pt for point in points]), descriptors


def torpedo_door_sidestep(frame, hit):
    """Distinguish a lateral offset from a sideways look at the shut entrance."""
    if (hit is None or hit.reference != "closed-torpedo-bay" or not .08 <= abs(hit.x - .5) <= .32
            or not .65 <= hit.apparent_scale <= 1.8):
        return None
    view = next(v for v in VIEWS if v.name == "closed-torpedo-bay")
    features = scene_features(frame)
    if not features:
        return None
    gray, points, descriptors = features
    matches = matched_points(view, points, descriptors)
    panel = closed_panel(view, gray, matches) if matches else None
    if not panel:
        return None
    (_, x, y, scale), transform = panel
    if abs(hit.x - x) > .03 or abs(hit.y - y) > .05 or not .92 <= scale / hit.apparent_scale <= 1.08:
        return None
    # The fitted panel is planar. A yaw changes the horizontal scale across
    # the width of the two inscriptions, while a lateral shift preserves it.
    denominator = transform[2] @ (*view.aim, 1.)
    if abs(denominator) < 1e-6 or abs(transform[2, 0] * 400 / denominator) > .10:
        return None
    return "A" if x < .5 else "D"


def second_passage_landmark(stage, frame):
    if stage not in SIDE | CORRIDOR or frame.width < 320 or frame.height < 160:
        return None
    features = scene_features(frame)
    if not features:
        return None
    gray, coords, descriptors = features
    matches = []
    for view in VIEWS:
        if stage not in view.stages:
            continue
        candidate = locate(view, gray, coords, descriptors)
        if candidate is None:
            continue
        score, x, y, scale = candidate
        if view.name == "closed-torpedo-bay":
            name = "torpedo-bay"
        elif view.name in ("red-passage", "open-torpedo-threshold"):
            name = "turret-corridor"
        elif view.name == "beside-hatch" and .91 <= scale <= 1.60:
            name = "torpedo-turn"
        elif stage != "turn right":
            name = "side-walkway"
        else:
            continue
        matches.append((score, Landmark(name, x, y, scale, view.name)))
    return max(matches, key=lambda item: item[0])[1] if matches else None

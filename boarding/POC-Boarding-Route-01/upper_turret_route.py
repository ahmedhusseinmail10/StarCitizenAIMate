"""Follow the Perseus cargo ladder and upper catwalk to TURRET 01 UPPER."""
import sys
import time
from shutil import copyfile
from dataclasses import replace
from functools import cached_property
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from compass_leg import Halt, scene, stationary
from lower_turret_route import prompt_unchanged, same_station_after_stop, save_view, verify_arrival
from exit_turret_route import on_foot
from cargo_door import cargo_door, network_error_code
from route import SceneChanged, live, refreshed, walk

TRAINING = Path(__file__).resolve().parent.parent / "Perseus-Upper-Turret-Training"
sys.path.insert(0, str(TRAINING))
from upper_checkpoints import Landmark, corner_scale, ladder_climb_controls, observe, upper_seat_prompt
import upper_checkpoints
import second_passage
from second_passage import second_passage_landmark


# The crest wall and the wall at the far end of the catwalk are turn cues.
# A generic chair or ENTER TURRET prompt cannot identify an upper turret.
TARGETS = {
    "start": ("upper-turret", "turret-corridor", "short-corner", "torpedo-turn", "side-walkway",
              "torpedo-bay", "catwalk-end", "upper-landing", "ladder-top",
              "ladder-climb", "ladder-base", "cargo-room-door"),
    "face ladder": ("ladder-base",),
    "approach ladder": ("ladder-top", "ladder-climb", "ladder-base", "cargo-room-door"),
    "climb": ("ladder-top", "upper-landing", "ladder-climb"),
    "turn left": ("upper-landing",),
    "catwalk": ("catwalk-end", "upper-landing", "ladder-top"),
    "turn at end": ("side-walkway", "torpedo-bay", "short-corner"),
    "face end wall": ("catwalk-end", "upper-landing"),
    "side walkway": ("torpedo-turn", "side-walkway", "torpedo-bay"),
    "turn right": ("torpedo-bay", "torpedo-turn", "turret-corridor"),
    "torpedo bay": ("upper-turret", "turret-corridor", "torpedo-bay", "torpedo-turn"),
    "corridor": ("upper-turret", "turret-corridor"),
    "upper station": ("enter-turret", "turret-seat", "upper-turret", "turret-corridor"),
}

STAGE_FOR = {
    "cargo-room-door": ("face ladder", "Turn left toward the cargo room ladder"),
    "ladder-base": ("approach ladder", "Walk forward to grab the ladder"),
    "ladder-climb": ("climb", "Climb the ladder toward the upper catwalk"),
    "ladder-top": ("turn left", "Turn 90 degrees left at the landing to face the blue catwalk"),
    "upper-landing": ("catwalk", "Walk along the blue catwalk to the far end"),
    "catwalk-end": ("turn at end", "At the end of the catwalk, turn 90 degrees left toward the middle doorway"),
    "short-corner": ("face end wall", "Still beside the cargo railing. Face the POWER PLANT wall and finish the catwalk"),
    "side-walkway": ("side walkway", "Walk along the grating toward the middle doorway"),
    "torpedo-turn": ("turn right", "Beside the TORPEDO BAY doorway. Turn 90 degrees right to face it"),
    "torpedo-bay": ("torpedo bay", "Walk through the TORPEDO BAY doorway"),
    "turret-corridor": ("corridor", "Follow the corridor to its automatic turret door"),
    "upper-turret": ("upper station", "TURRET 01 UPPER confirmed. Approach its automatic door and chair"),
}

TURN_DIRECTION = {"face ladder": -1, "turn left": -1, "turn at end": -1, "turn right": 1}
WALK_SECONDS = {
    "ladder-base": .38, "ladder-climb": 1., "upper-landing": .48,
    "side-walkway": .30, "torpedo-bay": .34, "torpedo-turn": .24, "turret-corridor": .45,
    "upper-turret": .26, "turret-seat": .19,
}


def connected(image):
    code = network_error_code(image)
    if code:
        raise Halt(f"Star Citizen network error {code}. Reconnect before boarding the upper turret")
    return True


def select(stage, landmarks):
    hits = {item.name: item for item in landmarks}
    if "lower-turret" in hits:
        raise Halt("TURRET 02 LOWER identified during upper turret boarding")
    if "wrong-door" in hits:
        # At the top of the ladder a wrong door can be ahead while turning.
        # Continue the camera sweep, holding position until the path is visible.
        return None
    if stage in ("start", "turn at end", "side walkway", "turn right"):
        door = hits.get("torpedo-bay")
        if door and door.reference in ("torpedo-bay-close", "side-door-signed-close"):
            if abs(door.x - .5) <= .12:
                return door
        elif door:
            # From the far end the lettering is already visible along the wall.
            hits.pop("torpedo-bay")
            passage_offset = {"torpedo-bay-oblique": .17, "torpedo-bay-door": .30,
                              "side-door-signed": .16}.get(door.reference)
            if passage_offset is not None and stage != "turn right":
                hits.setdefault("side-walkway", replace(door, name="side-walkway",
                                x=max(.05, door.x - passage_offset*door.apparent_scale)))
        jamb = hits.get("torpedo-turn")
        if jamb and jamb.reference == "side-door-turn" and jamb.apparent_scale < 1.32:
            # The path center lies left of the distant side jamb. Walk until
            # the jamb reaches the near perspective shown in the demonstration.
            hits.pop("torpedo-turn")
            hits.setdefault("side-walkway", replace(jamb, name="side-walkway",
                            x=max(.05, jamb.x - .15*jamb.apparent_scale)))
    return next((hits[name] for name in TARGETS[stage] if name in hits), None)


def walkway_image(frame):
    return np.asarray(frame.convert("L").resize((640, 352), Image.Resampling.BILINEAR))


def passage_sidestep(frame, passage):
    """Center on the grating when coming out of either left turn."""
    if passage.reference == "corner-right-of-rail" and passage.name == "side-walkway" and passage.x >= .58:
        return "D"
    if passage.reference != "catwalk-rails-to-panel" or abs(passage.x - .5) < .065:
        return None
    rgb = np.asarray(frame.convert("RGB").resize((200, 112), Image.Resampling.BILINEAR),
                     dtype=np.float32)
    red, green, blue = rgb[18:68].transpose(2, 0, 1)
    bronze = (red > 1.4*blue + 5) & (red > 1.18*green) & (green > 1.05*blue) & (green > 14)
    left = bronze[:, 22:60].mean()
    right = bronze[:, 134:178].mean()
    red, green, blue = rgb[65:95].transpose(2, 0, 1)
    grating = (blue > 1.12*red + 4) & (blue > green) & (blue > 32)
    if passage.x < .5 and right >= .65 and left < .18 and grating[:, 24:78].mean() > .2:
        return "A"
    if passage.x > .5 and left >= .65 and right < .18 and grating[:, 122:176].mean() > .2:
        return "D"
    return None


class LadderAnchor:
    """Register both sides of the last confirmed ladder across a close forward step."""
    size = (1280, 684)

    def __init__(self, frame, hit):
        self.image = self.gray(frame)
        self.hit = hit
        # The geometry detector reports rail spacing in units of .071 screen widths.
        spacing = (.071 * hit.apparent_scale
                   if hit.reference in ("bronze-rails-and-rungs", "projected-bronze-rungs") else .16)
        if hit.reference == "projected-bronze-rungs":
            # Broad projected rung estimates need the neighboring rail joints.
            spacing = max(.16, spacing)
        self.span = self.size[0] * np.clip(spacing, .07, .35)

    @classmethod
    def gray(cls, frame):
        return np.asarray(frame.convert("L").resize(cls.size, Image.Resampling.BILINEAR))

    @staticmethod
    def features(gray):
        points, descriptors = cv2.SIFT_create(5000, contrastThreshold=.018).detectAndCompute(gray, None)
        return np.array([point.pt for point in points]), descriptors

    @cached_property
    def rail_features(self):
        points, desc = self.features(self.image)
        if desc is None:
            return points, desc
        w, h = self.size
        keep = ((abs(points[:,0] - self.hit.x*w) < .95*self.span) &
                (points[:,1] > .06*h) & (points[:,1] < .90*h))
        return points[keep], desc[keep]

    def track(self, frame):
        src, ref = self.rail_features
        if ref is None or len(src) < 10:
            return None
        dst, desc = self.features(self.gray(frame))
        if desc is None or len(dst) < 10:
            return None
        matcher = cv2.BFMatcher()
        reverse = matcher.match(desc, ref)
        pairs = [a for a,b in matcher.knnMatch(ref, desc, k=2)
                 if a.distance < .81*b.distance and reverse[a.trainIdx].trainIdx == a.queryIdx]
        if len(pairs) < 10:
            return None
        src = src[[p.queryIdx for p in pairs]]
        dst = dst[[p.trainIdx for p in pairs]]
        matrix, mask = cv2.estimateAffine2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=5)
        if matrix is None:
            return None
        support = src[mask.ravel() != 0]
        w, h = self.size
        x, y = self.hit.x*w, self.hit.y*h
        sx, sy = matrix[0,0], matrix[1,1]
        if (len(support) < max(8,.12*len(pairs)) or
                not (1.045 < sx < 2.65 and 1.0 < sy < 2.75 and .65 < sy/sx < 1.5)
                or abs(matrix[1,0]) > .21*sx or abs(matrix[0,1]) > .23*sy
                or np.ptp(support[:,0]) < .43*self.span or np.ptp(support[:,1]) < .11*h
                or min((support[:,0] < x-4).sum(), (support[:,0] > x+4).sum()) < 2):
            return None
        tx, ty = matrix @ (x,y,1.)
        if abs(tx-x) > .18*w or not (.2*w < tx < .80*w and .10*h < ty < .85*h):
            return None
        return replace(self.hit, x=tx/w, y=ty/h, apparent_scale=sx*self.hit.apparent_scale,
                       reference="tracked-ladder")


def track_walkway(previous, frame):
    """Locate the last confirmed passage center using features on both sides of it."""
    prior, hit = previous
    current = walkway_image(frame)
    h, w = current.shape
    x, y = hit.x * w, hit.y * h
    mask = np.zeros_like(prior)
    left, right = max(int(x-.22*w), int(.19*w)), min(int(x+.22*w), int(.84*w))
    top, bottom = max(0, int(y-.25*h)), min(int(.94*h), int(y+.38*h))
    mask[top:bottom, left:right] = 255
    points = cv2.goodFeaturesToTrack(prior, 320, .014, 5, mask=mask)
    if points is None or len(points) < 18:
        return None
    options = dict(winSize=(25, 25), maxLevel=3)
    moved, ok, err = cv2.calcOpticalFlowPyrLK(prior, current, points, None, **options)
    back, reverse, _ = cv2.calcOpticalFlowPyrLK(current, prior, moved, None, **options)
    pairs = ((ok.ravel() != 0) & (reverse.ravel() != 0) & (err.ravel() < 18)
             & (np.linalg.norm(back - points, axis=2).ravel() < 1.3))
    src, dst = points[pairs, 0], moved[pairs, 0]
    if len(src) < 18:
        return None
    matrix, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=4)
    if matrix is None:
        return None
    support = src[mask.ravel() != 0]
    scale = np.linalg.norm(matrix[:, 0])
    if (len(support) < max(18, .48*len(src)) or not .82 < scale < 1.45
            or abs(matrix[1, 0]) > .11 or matrix[0, 0] < 0
            or np.any(np.ptp(support, axis=0) < (85, 50))
            or min((support[:, 0] < x-16).sum(), (support[:, 0] > x+16).sum(),
                   (support[:, 1] < y+5).sum(), (support[:, 1] > y+12).sum()) < 4):
        return None
    dx, dy = matrix @ (x, y, 1.)
    if not .18*w < dx < .83*w or not .2*h < dy < .82*h:
        return None
    return replace(hit, x=dx/w, y=dy/h, apparent_scale=scale*hit.apparent_scale, reference="tracked-walkway")


def expanded_end_wall(anchor, frame):
    """Compare grooves on the previously identified POWER PLANT wall across a step."""
    prior, hit = anchor
    turn_size = corner_scale(hit.reference)
    if turn_size is None or hit.apparent_scale < .70*turn_size:
        return None

    def profiles(gray):
        # The steel grooves run horizontally through all three bands. The
        # railing may move independently across the lower corners of the view.
        width = gray.shape[1]
        return np.stack([np.median(gray[:,round(left*width):round(right*width)], axis=1)
                         for left,right in ((.28,.39),(.39,.50),(.50,.61))]).astype(np.float32)

    def contrast(rows):
        return rows - cv2.GaussianBlur(rows, (25,1), 5)

    previous = contrast(profiles(prior))
    current = profiles(walkway_image(frame))[:,40:322]
    best_score, growth = 0., 1.
    for scale in np.arange(.95, 3.56, .05):
        shrunk = contrast(cv2.resize(current,(round(current.shape[1]/scale),3),interpolation=cv2.INTER_AREA))
        if min(row.std() for row in shrunk) < 2.5:
            continue
        scores = [cv2.matchTemplate(a[None,:], b[None,:], cv2.TM_CCOEFF_NORMED)
                  for a,b in zip(previous,shrunk)]
        # All bands have to register at the same height and scale. Allow two
        # pixels of perspective change across the width of the door.
        score = np.minimum.reduce([cv2.dilate(s,np.ones((1,5),np.uint8)) for s in scores]).max()
        if score > best_score:
            best_score, growth = score, scale
    if best_score >= .76 and growth >= 1.10 and hit.apparent_scale*growth >= 1.04*turn_size:
        return replace(hit, name="catwalk-end", x=.5, y=.5,
                       apparent_scale=float(hit.apparent_scale*growth), reference="expanded-end-wall")
    return None


def landmark(stage, frame, walkway_anchor=None, ladder_anchor=None, climbed=False):
    connected(frame)
    at_entrance = stage in ("turn right", "torpedo bay")
    entrance = second_passage_landmark(stage, frame) if at_entrance else None
    if entrance and entrance.name in ("torpedo-bay", "turret-corridor"):
        # Across this turn the signed door and the open red passage give the
        # actual walk bearing. A side jamb can remain visible in both views.
        return entrance
    hits = observe(frame)
    selected = select(stage, hits)
    if (selected is not None and selected.reference == "ladder-climb-controls"
            and upper_checkpoints.bronze_crest(frame) is not None):
        # The top wall can fill the view before the climbing controls fade.
        return replace(selected, reference="dismount-animation")
    if stage in ("start", "approach ladder") and selected and selected.name == "ladder-climb" and on_foot(frame):
        return next((h for h in hits if h.name == "ladder-base"), None)
    if stage == "climb" and (selected is None or selected.name != "ladder-top") and on_foot(frame):
        # A rung can still be visible after stepping off. The first on-foot
        # move at the crest is a stationary turn, even when the bridge is visible.
        if ((climbed or (selected and selected.name == "upper-landing"))
                and all(h.name in ("ladder-climb", "upper-landing") for h in hits)):
            return Landmark("ladder-top", .5, .5, 1., "dismounted-after-climb")
        return None
    if stage == "climb" and selected is not None and selected.name == "upper-landing":
        return None
    if stage == "upper station" and not any(h.name in ("wrong-door","upper-seated","turret-controls") for h in hits):
        if selected is not None and selected.name == "enter-turret":
            return selected
        if selected is None or selected.name != "turret-seat":
            prompt = upper_seat_prompt(frame)
            if prompt is not None:
                return prompt
        # At arm's length the chair can fill the frame and hide the cabin
        # landmarks. Its padded back and headrest remain in view.
        chair = upper_checkpoints.upper_chair_backrest(frame)
        if chair is not None:
            return chair
    if stage == "approach ladder" and not hits and ladder_anchor is not None:
        tracked = ladder_anchor.track(frame)
        if tracked is not None:
            return tracked
    if stage in ("start", "face ladder", "approach ladder") and not hits and on_foot(frame):
        ladder = upper_checkpoints.start_ladder(frame)
        if ladder is not None:
            return ladder
    if stage in ("start", "approach ladder") and selected is None and not any(hit.name == "wrong-door" for hit in hits):
        return cargo_door(frame)
    # The end wall can stay visible on the right after the second left turn.
    # It cannot start that turn again after the side walkway was acquired.
    old_wall = stage == "side walkway" and hits and all(h.name == "catwalk-end" for h in hits)
    if not hits or old_wall:
        passage = entrance if at_entrance else second_passage_landmark(stage, frame)
        if passage is not None:
            return passage
    if (not hits or old_wall) and walkway_anchor is not None and stage in ("catwalk", "side walkway", "corridor"):
        if stage == "catwalk":
            end = expanded_end_wall(walkway_anchor, frame)
            if end is not None:
                return end
        return track_walkway(walkway_anchor, frame)
    return selected


def aligned_turn(hit):
    """Keep overhead signs in view; center the chair and prompt more precisely."""
    dx = hit.x - .5
    dy = hit.y - .5
    pitch = dy if (hit.name == "turret-seat" or hit.reference == upper_checkpoints.START_LADDER
                   or hit.y < .15 or hit.y > .82) else 0
    if hit.name == "ladder-climb":
        # After walking onto the ladder, W climbs. The game controls the camera.
        return 0, 0
    tolerance = .065 if hit.name in ("upper-landing", "side-walkway", "turret-corridor") else .045
    if hit.name == "ladder-base":
        tolerance = .055
    return (
        max(-200, min(200, round(dx * 1350))) if abs(dx) > tolerance else 0,
        max(-105, min(105, round(pitch * 830))) if abs(pitch) > .075 else 0,
    )


def seated(frame):
    connected(frame)
    # Both turrets share the control HUD. This is called only after the signed
    # upper door, a localized seat prompt, and the input that started entry.
    return next((hit for hit in observe(frame) if hit.name in ("upper-seated", "turret-controls")), None)


# The first recorded ENTER TURRET prompt appeared at backrest scale 1.326.
# At 0.98 the chair was centered but still out of reach.
CHAIR_ENTRY_SCALE = 1.30


def close_chair(hit, minimum_scale=.95):
    return (hit is not None and hit.reference == "upper-chair-padding-and-headrest"
            and hit.apparent_scale >= minimum_scale and abs(hit.x - .5) <= .065 and .38 <= hit.y <= .69)


def same_closed_door(frame, hit):
    connected(frame)
    if not on_foot(frame):
        return False
    target = second_passage_landmark("torpedo bay", frame)
    return (target is not None and target.reference == "closed-torpedo-bay"
            and abs(target.x-hit.x) < .03 and abs(target.y-hit.y) < .045
            and .85 < target.apparent_scale/hit.apparent_scale < 1.18)


def waiting_at_upper_chair(before, after, hit, minimum_scale=CHAIR_ENTRY_SCALE):
    connected(after)
    if before.size != after.size or not on_foot(after) or not stationary(scene(before), scene(after)):
        return False
    if hit.name == "enter-turret":
        return prompt_unchanged(before, after, hit, station_prompt=upper_seat_prompt)
    current = upper_checkpoints.upper_chair_backrest(after)
    return (close_chair(current, minimum_scale) and abs(current.x - hit.x) <= .025 and abs(current.y - hit.y) <= .035
            and .91 <= current.apparent_scale / hit.apparent_scale <= 1.10)


def wait_at_ladder_crest(run, stream, frame):
    """Wait through the automatic step-off. Assist only a stationary attached player."""
    previous = scene(frame)
    nudges = still = 0
    for _ in range(24):
        if run.port.cancel.wait(.24):
            raise Halt("Stopped while stepping off the ladder")
        _, frame = live(run, stream)
        connected(frame)
        if on_foot(frame):
            return
        current = scene(frame)
        mounted = ladder_climb_controls(frame) is not None
        at_crest = upper_checkpoints.bronze_crest(frame) is not None
        still = still + 1 if mounted and at_crest and stationary(previous, current) else 0
        previous = current
        if still < 5:
            continue
        if nudges >= 2:
            break
        try:
            stamp = refreshed(run, stream, frame, check_frame=lambda fresh:
                              connected(fresh) and not on_foot(fresh) and ladder_climb_controls(fresh) is not None
                              and upper_checkpoints.bronze_crest(fresh) is not None and stationary(current, scene(fresh)))
        except SceneChanged:
            still = 0
            continue
        if callable(getattr(type(run), "walk_on_ladder", None)):
            run.walk_on_ladder(stamp, .12, finishing=True)
        else:
            walk(run, stamp, .12)
        run.log("RECOVERY", "Ladder still attached at the stationary crest. Short climb assist")
        nudges += 1
        still = 0
    raise Halt("Could not confirm stepping off the upper ladder")


def quarter_turn(run, stream, stage, direction, confirm_dismount=False):
    """Face the cross passage using the compass and the demonstrated doorway."""
    heading = getattr(run, "navigation_heading", lambda: None)
    origin = heading()
    remaining = direction * 90.
    goal = (origin + remaining) % 360 if isinstance(origin, (int, float)) else None
    # A pair of measured 460-count turns moved the in-game heading 25.2 degrees each.
    counts_per_degree = 460 / 25.2
    for step in range(12):
        run.port.check()
        _, frame = live(run, stream)
        connected(frame)
        if stage == "turn left" and (ladder_climb_controls(frame) or
                                     (confirm_dismount and step == 0 and not on_foot(frame))):
            return False
        if step:
            if stage == "turn right":
                entrance = second_passage_landmark(stage, frame)
                if (entrance is not None and entrance.reference == "closed-torpedo-bay"
                        and (abs(entrance.x - .5) <= .08 or second_passage.torpedo_door_sidestep(frame, entrance))):
                    return True
            current = heading()
            if goal is not None and isinstance(current, (int, float)):
                remaining = (goal - current + 180) % 360 - 180
            elif stage not in ("turn left", "turn at end"):
                visible = select(stage, observe(frame))
                if visible and visible.name not in ("torpedo-turn", "short-corner"):
                    # Guide the remaining alignment with the newly visible passage.
                    return True
        if abs(remaining) <= 2.5:
            return True
        yaw = max(-400, min(400, round(remaining * counts_per_degree)))
        try:
            stamp = refreshed(run, stream, frame, check_frame=lambda current: connected(current)
                              and (stage != "turn left" or not ladder_climb_controls(current))
                              and (not confirm_dismount or step > 0 or on_foot(current)))
        except SceneChanged:
            continue
        run.port.pulse("aim", stamp, yaw, 0)
        side = "Left" if direction < 0 else "Right"
        run.log("LOOK", f"{side} quarter-turn during {stage}: {abs(remaining):.0f} degrees remaining")
        remaining -= yaw / counts_per_degree
        if run.port.cancel.wait(.25):
            raise Halt("Stopped")
    raise Halt("Could not confirm the quarter-turn toward the upper turret")


def navigate(run, stream):
    stage = "start"
    can_adjust_walkway = False
    misses = turns = stalled = 0
    previous_walk = None
    advanced_on_catwalk = False
    station_at = None
    door_steps = 0
    door_side_offsets = []
    door_moving_until = 0.
    ladder_recovery = ()
    ladder_seen = 0.
    ladder_anchor = None
    ladder_tracked_steps = 0
    initial_climb_view = None
    climbed = False
    walkway_anchor = None
    tracked_steps = 0
    previous = getattr(run, "upper_station_resume", None)
    if isinstance(previous, Path):
        _, frame = live(run, stream)
        connected(frame)
        if same_station_after_stop(previous, run.source.hwnd, frame,
                                   upper_sign=lambda door: any(h.name == "upper-turret" for h in observe(door))):
            stage = "upper station"
            station_at = time.monotonic()
            if isinstance(run.directory, Path) and previous.resolve() != run.directory.resolve():
                copyfile(previous / "turret-01-sign.jpg", run.directory / "turret-01-sign.jpg")
            run.log("STAGE", "TURRET 01 UPPER confirmed from the preceding attempt and matching live cabin")
    if stage == "start":
        run.log("STAGE", "Find the ladder beside the LOWER DECK door")
    for _ in range(180):
        run.port.check()
        _, before = live(run, stream)
        first = landmark(stage, before, walkway_anchor, ladder_anchor, climbed)
        if stage == "torpedo bay" and first is None and time.monotonic() < door_moving_until:
            # The lettering can leave the frame as the door slides. Hold
            # the last centered heading until the aperture comes into view.
            if run.port.cancel.wait(.15):
                raise Halt("Stopped")
            continue
        if first is None:
            if stage == "upper station" and time.monotonic() - station_at < 7:
                # The numbered automatic door can obscure the chair for six
                # seconds as it opens. Keep facing it until the seat is visible.
                if run.port.cancel.wait(.25):
                    raise Halt("Stopped")
                continue
            misses += 1
            yaw = pitch = 0
            check_view = connected
            if stage in ("turn left", "turn at end", "turn right"):
                # Check both sides of the completed turn and return to its
                # heading. On the right turn a shut door can briefly hide the corridor.
                if misses in (2,4,6,8,10) and on_foot(before) and not ladder_climb_controls(before):
                    yaw = {2: -150, 4: -135, 6: 430, 8: 130, 10: -275}[misses]
                    if stage == "turn at end":
                        yaw = -yaw  # The second walkway opens to the right of the cargo rail.
                    check_view = lambda current: connected(current) and on_foot(current) and not ladder_climb_controls(current)
            elif stage in TURN_DIRECTION and turns < 9:
                yaw = TURN_DIRECTION[stage] * 150
            elif (stage == "approach ladder" and 2 <= misses < 2 + len(ladder_recovery)
                  and time.monotonic() - ladder_seen < 18):
                yaw = ladder_recovery[misses - 2]
            elif (stage in ("catwalk", "side walkway", "torpedo bay", "corridor", "upper station")
                  and misses in (3, 6, 9) and on_foot(before)):
                # Look either way while standing still, then restore the original
                # view if the passage or seat hasn't come back into sight.
                yaw = {3: -115, 6: 230, 9: -115}[misses]
                if stage == "upper station":
                    pitch = {3: 45, 6: 0, 9: -45}[misses]
                check_view = lambda current: connected(current) and on_foot(current)
            if yaw or pitch:
                try:
                    stamp = refreshed(run, stream, before, check_frame=check_view)
                except SceneChanged:
                    continue
                run.port.pulse("aim", stamp, yaw, pitch)
                run.log("LOOK", f"Finding the next landmark during {stage}, horizontal turn {yaw}")
                turns += 1
            elif misses >= 12:
                save_view(run, before, "upper-turret-landmark-lost.jpg")
                raise Halt(f"Lost the visual landmark during {stage}")
            if run.port.cancel.wait(.25):
                raise Halt("Stopped")
            continue

        _, frame = live(run, stream)
        hit = landmark(stage, frame, walkway_anchor, ladder_anchor, climbed)
        if hit is None or first.name != hit.name:
            continue
        # Different rungs can come into view as the camera settles. Once
        # mounted, W climbs straight up regardless of the rung's position.
        dismounted = "dismounted-after-climb" in (hit.reference, first.reference)
        if hit.name != "ladder-climb" and not dismounted and (abs(first.x-hit.x) > .05 or abs(first.y-hit.y) > .06):
            continue
        misses = 0
        if hit.name == "upper-turret":
            station_at = time.monotonic()
        if stage == "upper station" and time.monotonic() - station_at > 90:
            raise Halt("Reacquire the TURRET 01 UPPER sign before entering the chair")
        if stage == "upper station" and hit.name == "turret-seat" and first.reference == hit.reference:
            station_at = time.monotonic()
        # The body can reach the end wall just short of the reference scale.
        # Confirm two failed short W steps at that close, previously identified
        # POWER PLANT panel after actual forward progress on the blue catwalk.
        if stage == "catwalk" and advanced_on_catwalk and stalled >= 1 and hit.name == "upper-landing":
            required = corner_scale(hit.reference)
            if (required is not None and hit.apparent_scale >= .86*required and
                    previous_walk is not None and stationary(previous_walk,scene(frame))):
                hit = replace(hit, name="catwalk-end", reference="confirmed-wall-contact")
        if (stage == "side walkway" and hit.reference == first.reference == "beside-hatch"
                and min(hit.apparent_scale, first.apparent_scale) >= .65 and .40 < hit.x < .56):
            # The hatch is now alongside with a clear sightline. Face it from
            # the grating, then approach straight on to trigger the door.
            hit = replace(hit, name="torpedo-turn")
        next_stage, message = STAGE_FOR.get(hit.name, (stage, ""))
        if stage == "upper station" or (stage == "torpedo bay" and hit.name == "torpedo-turn"):
            # The open threshold can briefly expose the corridor reference again.
            next_stage = stage
        if next_stage != stage:
            if stage in ("turn right", "torpedo bay") and next_stage in ("corridor", "upper station"):
                if door_steps:
                    save_view(run, frame, "torpedo-bay-open.jpg")
                    run.log("DOOR OPEN", f"Passage visible after {door_steps} forward step(s) toward the closed TORPEDO BAY door")
                else:
                    run.log("DOOR OPEN", "Passage already visible when facing TORPEDO BAY")
            can_adjust_walkway = (stage, next_stage) in (("turn left", "catwalk"), ("turn at end", "side walkway"))
            stage = next_stage
            run.log("STAGE", message)
            walkway_anchor = None
            ladder_anchor = None
            turns = stalled = 0
            previous_walk = None
            advanced_on_catwalk = False
            if stage == "upper station":
                save_view(run, frame, "turret-01-sign.jpg")
            if stage == "climb":
                initial_climb_view = None
                climbed = False
            if stage in ("turn left", "turn at end", "face end wall", "turn right"):
                right = stage in ("face end wall", "turn right")
                if not quarter_turn(run, stream, stage, 1 if right else -1, confirm_dismount=dismounted):
                    stage = "climb"
                    run.log("STAGE", "Still on the ladder. Continue climbing to the landing")
                    continue
                # Stay facing the passage while looking for the next landmark.
                turns = 0 if stage == "turn right" else 9
                continue
            if stage in TURN_DIRECTION:
                continue
        if stage == "climb" and hit.reference == "dismount-animation":
            wait_at_ladder_crest(run, stream, frame)
            climbed = True
            continue
        aligned_chair = (stage == "upper station" and close_chair(first) and close_chair(hit)
                         and on_foot(before) and on_foot(frame))
        try:
            if can_adjust_walkway:
                key = passage_sidestep(frame, hit)
                if key and passage_sidestep(before, first) == key and on_foot(frame):
                    def still_at_rail(current):
                        return (connected(current) and on_foot(current)
                                and passage_sidestep(current, hit) == key
                                and stationary(scene(frame), scene(current)))

                    stamp = refreshed(run, stream, frame, check_frame=still_at_rail)
                    run.port.pulse(key, stamp)
                    can_adjust_walkway = False
                    run.log("MOVE", f"Short {key} sidestep to center on the grating during {stage}")
                    if run.port.cancel.wait(.25):
                        raise Halt("Stopped")
                    continue
            if hit.name == "enter-turret":
                stamp = refreshed(run, stream, frame, check_frame=lambda current:
                                  prompt_unchanged(frame, current, hit, station_prompt=upper_seat_prompt))
                run.port.pulse("F", stamp)
                save_view(run, frame, "turret-enter-prompt.jpg")
                run.log("STAGE", "Sent F. Checking the view from the upper turret seat")
                return verify_arrival(run, stream, (frame, hit), station="upper", seated=seated,
                                      station_prompt=upper_seat_prompt)
            if aligned_chair:
                ready = min(first.apparent_scale, hit.apparent_scale) >= CHAIR_ENTRY_SCALE
                minimum = CHAIR_ENTRY_SCALE if ready else .95
                stamp = refreshed(run, stream, frame, check_frame=lambda current:
                                  waiting_at_upper_chair(frame, current, hit, minimum))
                if ready:
                    run.port.pulse("F", stamp)
                    save_view(run, frame, "upper-chair-entry.jpg")
                    run.log("STAGE", "Sent F at the close upper turret chair. Checking for seat entry")
                    return verify_arrival(run, stream, (frame, hit), station="upper", seated=seated,
                                          waiting_target=waiting_at_upper_chair)
            elif hit.name == "ladder-climb":
                stamp = refreshed(run, stream, frame, check_frame=lambda current:
                                  connected(current) and not on_foot(current) and
                                  upper_checkpoints.bronze_crest(current) is None and
                                  (hit.reference != "ladder-climb-controls" or ladder_climb_controls(current) is not None))
            elif hit.reference == "closed-torpedo-bay":
                if first.reference != hit.reference:
                    continue
                # Preserve the heading once facing the door wall. Reassess the
                # bearing after each tap. Only repeat if the first tap brought
                # the same side of the doorway measurably closer to center.
                offset = hit.x - .5
                if (abs(offset) > .06 and len(door_side_offsets) < 2
                        and (not door_side_offsets or (offset * door_side_offsets[-1] > 0
                             and abs(offset) < abs(door_side_offsets[-1]) - .012))):
                    key = second_passage.torpedo_door_sidestep(frame, hit)
                    if key and second_passage.torpedo_door_sidestep(before, first) == key:
                        def door_still_offset(current):
                            return (connected(current) and on_foot(current)
                                    and second_passage.torpedo_door_sidestep(current, hit) == key)

                        stamp = refreshed(run, stream, frame, check_frame=door_still_offset)
                        run.port.pulse(key, stamp)
                        door_side_offsets.append(offset)
                        run.log("MOVE", f"Tapped {key} to line up with the closed TORPEDO BAY door (center {hit.x:.2f})")
                        if run.port.cancel.wait(.20):
                            raise Halt("Stopped")
                        continue
                stamp = refreshed(run, stream, frame, check_frame=lambda current: same_closed_door(current, hit))
            elif hit.reference == upper_checkpoints.START_LADDER:
                def same_ladder(fresh):
                    connected(fresh)
                    current = upper_checkpoints.start_ladder(fresh)
                    return (current is not None and on_foot(fresh)
                            and abs(current.x - hit.x) < .035 and abs(current.y - hit.y) < .035)

                stamp = refreshed(run, stream, frame, check_frame=same_ladder)
            elif hit.name == "ladder-base":
                # The game can finish grabbing the ladder while the previous
                # walking frame is being classified. Discard an on-foot aim
                # or step if the fresh frame has switched to climbing.
                stamp = refreshed(run, stream, frame, check_frame=lambda current:
                                  connected(current) and ladder_climb_controls(current) is None)
            else:
                stamp = refreshed(run, stream, frame, check_frame=connected)
        except SceneChanged:
            continue

        if hit.name == "torpedo-turn" and stage == "turn right":
            if turns >= 9:
                raise Halt("Could not face the TORPEDO BAY entrance")
            yaw, _ = aligned_turn(hit)
            run.port.pulse("aim", stamp, yaw or 45, 0)
            run.log("LOOK", f"Facing the TORPEDO BAY doorway, horizontal turn {yaw or 45}")
            turns += 1
            if run.port.cancel.wait(.20):
                raise Halt("Stopped")
            continue
        yaw, pitch = (0, 0) if aligned_chair else aligned_turn(hit)
        if hit.name == "ladder-base":
            # If a recentering move takes the rails out of view, look back over
            # that last angle and survey either side before taking another step.
            ladder_seen = time.monotonic()
            ladder_recovery = (-yaw, -90, 180, -90) if yaw else (-90, 180, -90)
            if hit.reference == "tracked-ladder":
                ladder_tracked_steps += 1
                if ladder_tracked_steps >= 2:
                    ladder_anchor = None
            else:
                ladder_tracked_steps = 0
                ladder_anchor = LadderAnchor(frame, hit)
        if yaw or pitch:
            run.port.pulse("aim", stamp, yaw, pitch)
            run.log("LOOK", f"Aligning with {hit.name} at {hit.x:.2f}, {hit.y:.2f} (turn {yaw}, pitch {pitch})")
            if run.port.cancel.wait(.20):
                raise Halt("Stopped")
            continue
        # A rung or a long corridor can keep the same apparent size even as the
        # environment passes. Compare successive stopped world views after W.
        current = scene(frame)
        if previous_walk is not None and stationary(previous_walk, current):
            stalled += 1
            if stalled >= 4:
                save_view(run, frame, "upper-turret-forward-stopped.jpg")
                raise Halt(f"Four forward steps produced no visible movement during {stage}")
        else:
            if stage == "catwalk" and previous_walk is not None:
                advanced_on_catwalk = True
            stalled = 0
        previous_walk = current
        if hit.name in ("upper-landing", "side-walkway", "turret-corridor"):
            if hit.reference == "tracked-walkway":
                tracked_steps += 1
                if tracked_steps >= 2:
                    walkway_anchor = None
            else:
                walkway_anchor = (walkway_image(frame), hit)
                tracked_steps = 0
        duration = WALK_SECONDS[hit.name]
        can_adjust_walkway = False
        if hit.name == "upper-turret" and hit.apparent_scale < .65:
            duration = .45
        if hit.reference == "closed-torpedo-bay":
            # From the catwalk the automatic door can still be several steps
            # away. Travel toward its center, tapering only at the threshold.
            duration = .78 if hit.apparent_scale < 1.30 else .48 if hit.apparent_scale < 1.80 else .28
            if door_steps >= 8:
                raise Halt("TORPEDO BAY stayed shut after eight confirmed forward steps")
        if hit.name == "turret-seat" and hit.reference == "upper-chair-padding-and-headrest":
            duration = .42 if hit.apparent_scale < .72 else .22
        if hit.name == "upper-landing":
            turn_size = corner_scale(hit.reference)
            if turn_size is not None and hit.apparent_scale >= .70*turn_size:
                duration = .18 if hit.apparent_scale >= .86*turn_size else .28
        if hit.name == "ladder-climb" and callable(getattr(type(run), "walk_on_ladder", None)):
            run.walk_on_ladder(stamp, duration)
        else:
            walk(run, stamp, duration)
        if hit.reference == "closed-torpedo-bay":
            if not door_steps:
                save_view(run, frame, "torpedo-bay-closed.jpg")
            door_steps += 1
            door_moving_until = time.monotonic() + 4.
            run.log("DOOR STEP", f"Walked toward closed TORPEDO BAY ({duration:.2f}s W, center {hit.x:.2f}, scale {hit.apparent_scale:.2f})")
        if hit.reference == "ladder-climb-controls":
            if initial_climb_view is None:
                initial_climb_view = current
            elif not stationary(initial_climb_view, current):
                climbed = True
    raise Halt(f"Upper turret route observation limit reached during {stage}")

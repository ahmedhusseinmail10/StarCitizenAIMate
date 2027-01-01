"""Forward hold lengths and the transition to short steps near the lift."""
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from leg import best, collar_approach, overlap_landmarks, raster, references, word_match
from policy import Halt
from rear_legs import rear_pair

FRONT_HOLD_SECONDS = .90


class RearGearStalled(Halt):
    """Fresh game views could not confirm forward progress."""


def shows_elevator(image):
    pixels = raster(image)
    if word_match(pixels,references())[0] >= .77:
        return True
    # CARGO BAY and ELEVATOR overlap on the approach from the rear.
    score, *_ = best(pixels,overlap_landmarks()[0],(.96,1,1.04),(.22,.12,.78,.85))
    return score >= .78


def rear_gear(image):
    pair = rear_pair(image)
    if pair is not None:
        return ("rear-pair", *pair)
    return collar_approach(image)


def rear_hold(stream):
    frames = getattr(getattr(stream,"ref",None),"frames",None)
    return 8.0 if isinstance(frames,deque) else 2.4


def gear_expansion(before, after, bearing, spacing):
    """Measure foreground structure expanding on both sides of a confirmed bearing."""
    if min(before.size)<100 or before.size!=after.size:
        return False
    size=(640,round(640*before.height/before.width))
    old,new=(np.asarray(im.convert("L").resize(size,Image.Resampling.BILINEAR))
             for im in (before,after))
    height,width=old.shape
    mask=np.zeros_like(old)
    for side in (-1,1):
        center=bearing+side*spacing/2
        left=max(.12,center-spacing*.28)
        right=min(.92,center+spacing*.28)
        # Select structural corners near the two legs, excluding the fixed HUD.
        mask[round(.20*height):round(.73*height),round(left*width):round(right*width)]=255
    points=cv2.goodFeaturesToTrack(old,160,.015,5,mask=mask)
    if points is None or len(points)<16:
        return False
    forward,ok,_=cv2.calcOpticalFlowPyrLK(old,new,points,None)
    backward,back_ok,_=cv2.calcOpticalFlowPyrLK(new,old,forward,None)
    good=ok.ravel().astype(bool)&back_ok.ravel().astype(bool)
    good &= np.linalg.norm((backward-points).reshape(-1,2),axis=1)<1.3
    start=points.reshape(-1,2)[good]
    finish=forward.reshape(-1,2)[good]
    if len(start)<16:
        return False
    matrix,inliers=cv2.estimateAffinePartial2D(start,finish,method=cv2.RANSAC,ransacReprojThreshold=1.8)
    if matrix is None:
        return False
    kept=start[inliers.ravel().astype(bool)]
    if len(kept)<max(15,len(start)*.45):
        return False
    scale=np.linalg.norm(matrix[:,0])
    return (1.012<scale<1.35 and matrix[0,0]>0 and abs(matrix[1,0])<.045
            and (kept[:,0]<(bearing-spacing*.2)*width).sum()>=5
            and (kept[:,0]>(bearing+spacing*.2)*width).sum()>=5)


def settled_expansion(before,after,bearing,spacing):
    """A delayed render can jump too far for successive-frame optical flow."""
    if min(before.size)<100 or before.size!=after.size:
        return False
    old,new=raster(before),raster(after)
    h,w=old.shape
    sift=cv2.SIFT_create(contrastThreshold=.016)
    old_points=[]
    new_points=[]
    for side in (-1,1):
        x=bearing+side*spacing/2
        source_mask=np.zeros_like(old)
        source_mask[round(.18*h):round(.76*h),
                    round(max(.09,x-.29*spacing)*w):round(min(.97,x+.29*spacing)*w)]=255
        target_mask=np.zeros_like(new)
        left,right=(.03,bearing) if side==-1 else (bearing,.98)
        target_mask[round(.13*h):round(.82*h),round(left*w):round(right*w)]=255
        source,a=sift.detectAndCompute(old,source_mask)
        target,b=sift.detectAndCompute(new,target_mask)
        if a is None or b is None or len(b)<2:
            return False
        matches={m.trainIdx:m for m,n in cv2.BFMatcher().knnMatch(a,b,k=2)
                 if m.distance<.76*n.distance}
        for match in matches.values():
            initial=source[match.queryIdx].pt
            final=target[match.trainIdx].pt
            if (final[0]-initial[0])*side>.025*spacing*w and abs(final[1]-initial[1])<.23*h:
                old_points.append(initial)
                new_points.append(final)
    if len(old_points)<16:
        return False
    points=np.float32(old_points)
    matrix,inliers=cv2.estimateAffinePartial2D(points,np.float32(new_points),
                    method=cv2.RANSAC,ransacReprojThreshold=.004*w)
    if matrix is None or not 1.04<matrix[0,0]<1.9 or abs(matrix[1,0])>.055:
        return False
    kept=points[inliers.ravel().astype(bool)]
    if len(kept)<.3*len(points):
        return False
    for side in (-1,1):
        part=kept[(kept[:,0]-bearing*w)*side>spacing*w*.18]
        if len(part)<5 or np.ptp(part[:,0])<.018*w or np.ptp(part[:,1])<.035*h:
            return False
    return True


def settled_progress(before, before_gear, after, after_gear):
    """Compare shoe gaps or collar gaps only against the same physical cue."""
    def widened(a,b):
        return (a and b and a[0]==b[0] and abs(a[1]-b[1])<.065
                and b[2]>a[2]+.002)
    if widened(before_gear,after_gear):
        return True
    if after_gear and before_gear[0]!=after_gear[0]:
        # rear_gear prefers shoes when both are visible. Recover the second
        # shared cue when the other frame can see only the collar landmarks.
        initial=before_gear if before_gear[0]=="collars" else collar_approach(before)
        final=after_gear if after_gear[0]=="collars" else collar_approach(after)
        if widened(initial,final):
            return True
    return (gear_expansion(before,after,*before_gear[1:3])
            or settled_expansion(before,after,*before_gear[1:3]))


class ApproachPace:
    def __init__(self):
        self.recheck = None

    def named_hold(self, distance, measured_rate):
        # The first hold measures closure at this character's speed setting.
        # Leave room for a new sighting and a fresh distance measurement.
        maximum = 4.0 if measured_rate is None else 8.0
        rate = max(6.0, 1.3 * (measured_rate or 6.0))
        return min(maximum, max(.45, (distance - 12) / rate))

    @contextmanager
    def watch(self, run, stream, seconds, following_rear=False, before=None, before_gear=None,
              front_lift=None):
        # Only long approaches benefit. The existing window capture produces
        # these frames asynchronously. This observer can only shorten a hold.
        ref = getattr(stream,"ref",None)
        self.recheck = None
        if seconds <= .5 or not isinstance(getattr(ref,"frames",None),deque):
            yield
            return
        finished = threading.Event()
        interrupt = threading.Event()
        run.port.walk_interrupt = interrupt
        issue = None
        anchor=before
        anchor_gear=before_gear
        latest=None
        stalled=False

        def observe_while_walking():
            nonlocal issue,anchor,anchor_gear,latest,stalled
            seq = ref.used
            last = time.monotonic()
            last_progress = last
            gaps = {anchor_gear[0]:anchor_gear[2]} if anchor_gear else {}
            missing_since = None
            flow_checked=last
            try:
                while not finished.wait(.025 if missing_since is not None else .10):
                    with ref.lock:
                        frame = ref.frames[-1] if ref.frames else None
                    now = time.monotonic()
                    if missing_since is not None and now - missing_since >= .30:
                        self.recheck = "Rear gear could not be confirmed on a fresh frame; checking again"
                        interrupt.set()
                        return
                    if frame and frame[0] > seq and now - frame[1] < .35:
                        seq, last, raw = frame
                        image = Image.frombytes("RGB",ref.rect[2:],raw)
                        latest=image
                        if front_lift is not None:
                            # This independent window stream can release W.
                            # The route rechecks a paired view before calling F.
                            if image.width>=3200:image=image.reduce(2)
                            if front_lift(image):
                                self.recheck = "Lift call cue in view; releasing W to verify it"
                                interrupt.set()
                                return
                            continue
                        gear = rear_gear(image)
                        if following_rear:
                            if gear is None:
                                # The centered rear landmarks were verified before W.
                                # A single frame of motion blur can hide both. Check
                                # the next fresh frame within a bounded interval.
                                if missing_since is not None:
                                    self.recheck = "Rear gear left view; rechecking for the front leg"
                                else:
                                    missing_since = last
                            elif abs(gear[1]-.5) > .065:
                                self.recheck = "Rear gear moved off center; checking steering"
                            else:
                                missing_since = None
                                # Feet and collars have different separations.
                                # Compare each cue with its own earlier width.
                                kind,gap = gear[0],gear[2]
                                if anchor is None:
                                    anchor,anchor_gear=image,gear
                                if gap > gaps.setdefault(kind,gap) + .002:
                                    gaps[kind] = gap
                                    last_progress = last
                                    anchor,anchor_gear=image,gear
                                elif last-last_progress>=.65 and last-flow_checked>=.4:
                                    flow_checked=last
                                    if gear_expansion(anchor,image,*anchor_gear[1:3]):
                                        last_progress=last
                                        anchor,anchor_gear=image,gear
                                    elif last-last_progress>=2.0:
                                        stalled=True
                                        interrupt.set()
                                        return
                        elif gear:
                            self.recheck = "Rear gear came into view; centering between the legs"
                        elif shows_elevator(image):
                            self.recheck = "Elevator marker in view; checking landing gear"
                        if self.recheck:
                            interrupt.set()
                            return
                    elif now - last > 1:
                        issue = "Game window frames stopped updating during approach"
                        interrupt.set()
                        return
            except Exception as exc:
                issue = f"Could not check landing gear during approach: {exc}"
                interrupt.set()

        watcher = threading.Thread(target=observe_while_walking,daemon=True)
        try:
            watcher.start()
            yield
        finally:
            finished.set()
            watcher.join()
            run.port.walk_interrupt = None
        if issue:
            raise Halt(issue)
        # These images are the existing Star Citizen HWND capture, never the
        # desktop. Save after releasing W so diagnostic I/O can't prolong input.
        directory=getattr(run,"directory",None)
        def retain(name,image):
            if isinstance(directory,Path) and image is not None:
                image.save(directory/name,quality=90)
        if following_rear and (stalled or self.recheck):
            retain("rear-watch-before.jpg",anchor)
            retain("rear-watch-last.jpg",latest)
        if stalled:
            if callable(getattr(stream,"read",None)):
                from compass_leg import paired
                for _ in range(2):
                    run.port.check()
                    _,settled,rect=paired(run,stream)
                    if rect!=ref.rect:
                        raise Halt("Game crop changed during rear gear check")
                    retain("rear-watch-settled.jpg",settled)
                    gear=rear_gear(settled)
                    if settled_progress(anchor,anchor_gear,settled,gear):
                        self.recheck="Forward progress confirmed after W release; centering again"
                        return
                    # A confirmed front leg can replace the rear pair as the
                    # player passes it. The route rechecks before taking a step.
                    if gear is None:
                        from leg import locate_leg
                        if locate_leg(settled,references()):
                            self.recheck="Front leg appeared; checking the lift approach"
                            return
                    run.port.cancel.wait(.17)
            raise RearGearStalled("Rear landing gear did not spread and forward progress was unverified")

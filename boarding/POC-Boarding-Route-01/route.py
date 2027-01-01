"""Perseus XL hangar route. Stage transitions consume new foreground observations."""
import time
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from compass_leg import Halt,paired,scene,stationary,heading,scan
from leg import references,locate,raster,word_match,named_elevator,near_geometry,best,close_strut_under_marker,close_panel_approach
from close_structure import structure, reacquire
from select_up import panel,glyph,button_word,survey as select_up
from entry import survey as enter
from left_prompt import prompt
from rear_legs import rear_pair
from boarding_pace import ApproachPace, RearGearStalled, FRONT_HOLD_SECONDS, rear_gear, rear_hold
from vision import client_rect,screen_pixels

ROOT=Path(__file__).resolve().parent
# A close-pose match must register the shaft and foot themselves. The hangar
# wall behind them can remain the same apparent size throughout the approach.
CLOSE_LEG_REGIONS = {
    "near.jpg": ((.435,.49,.536,.73), (.376,.756,.582,.895)),
    "call-side.jpg": ((.32,.50,.41,.744), (.25,.775,.465,.90)),
    "call-offset.jpg": ((.567,.557,.673,.82), (.536,.881,.78,.979)),
}
REGIONS={"upper-turn-wall.jpg":(.05,.08,.89,.94),"upper-front.jpg":(.32,.09,.65,.75),"lower-console-front.jpg":(.40,.23,.60,.70),"lowered-rails.jpg":(.29,.12,.55,.89),"call-offset.jpg":(.47,.48,.84,.97),"personnel-lift-console.jpg":(.19,.04,.69,.355),"upper-oblique.jpg":(.74,.12,.96,.89),"lowered-side.jpg":(.82,.17,.996,.97),"near.jpg":(.28,.42,.68,.97),"call-side.jpg":(.11,.28,.59,.95),
         "room-inside.jpg":(.15,.17,.86,.85),"room.jpg":(.12,.14,.89,.68),"upper.png":(.34,.22,.73,.83),"room-step.jpg":(.12,.14,.89,.68)}

def features(im, bounds):
    a=cv2.resize(np.asarray(im.convert("L")),(960,512),interpolation=cv2.INTER_AREA)
    mask=np.zeros_like(a)
    l,t,r,b=bounds
    mask[int(t*512):int(b*512),int(l*960):int(r*960)]=255
    pts,desc=cv2.SIFT_create(nfeatures=1300).detectAndCompute(a,mask)
    return np.float32([p.pt for p in pts]),desc

@lru_cache(4)
def reference(name):
    with Image.open(ROOT/name) as im:return features(im,REGIONS[name])

SCENE_BOUNDS=(.02,.03,.98,.98)

def agrees(im,name,scene_features=None):
    pts,ref=reference(name)
    coords,desc=features(im,SCENE_BOUNDS) if scene_features is None else scene_features
    if desc is None or len(desc)<2:return False
    matches=[a for a,b in cv2.BFMatcher().knnMatch(ref,desc,k=2) if a.distance<.70*b.distance]
    if len(matches)<18:return False
    a=pts[[m.queryIdx for m in matches]]
    b=coords[[m.trainIdx for m in matches]]
    mat,mask=cv2.estimateAffinePartial2D(a,b,method=cv2.RANSAC,ransacReprojThreshold=3)
    if mat is None:return False
    support=a[mask.ravel()>0]
    if name in CLOSE_LEG_REGIONS:
        normalized=support/np.array([960,512])
        for left,top,right,bottom in CLOSE_LEG_REGIONS[name]:
            inside=np.all((normalized >= (left,top)) & (normalized <= (right,bottom)),axis=1)
            if np.count_nonzero(inside)<4:
                return False
    scale=np.linalg.norm(mat[:,0])
    return (len(support)>=18 and len(support)>.55*len(matches) and
            np.ptp(support[:,0])>65 and np.ptp(support[:,1])>40 and
            .82<scale<1.23 and abs(mat[1,0])<.12 and
            abs(mat[0,2]+480*(mat[0,0]-1))<95 and abs(mat[1,2]+256*(mat[1,1]-1))<100)

def live(run,stream):
    stamp,im,rect=paired(run,stream)
    if rect!=run.rect:raise Halt("Game crop moved")
    return stamp,im

class SceneChanged(Halt):
    def __init__(self,frame):
        super().__init__("Scene changed during decision")
        self.frame=frame

def refreshed(run,stream,im,call_target=None,check_frame=None):
    stamp,frame=live(run,stream)
    if check_frame is not None and not check_frame(frame):raise SceneChanged(frame)
    if call_target is not None:
        # Match the already identified DOWN and F together on a fresh frame.
        # Camera sway can move the panel a few pixels even when the player is still.
        x,y=call_target
        radius=max(18,round(im.width*0.027))
        box=(max(0,int(x-radius)),max(0,int(y-radius)),
             min(im.width,int(x+radius)),min(im.height,int(y+radius)))
        if frame.size != im.size:
            raise SceneChanged(frame)
        margin=max(2,round(im.width*.0026))
        search_box=(box[0]-margin,box[1]-margin,box[2]+margin,box[3]+margin)
        original=np.asarray(im.crop(box).convert("L"))
        search=np.asarray(frame.crop(search_box).convert("L"))
        alignment=cv2.matchTemplate(search,original,cv2.TM_CCOEFF_NORMED)
        _,quality,_,(dx,dy)=cv2.minMaxLoc(alignment)
        if quality < .86:
            raise SceneChanged(frame)
        aligned=search[dy:dy+original.shape[0],dx:dx+original.shape[1]]
        before=cv2.resize(original,(96,96),interpolation=cv2.INTER_AREA).astype(np.float32)
        after=cv2.resize(aligned,(96,96),interpolation=cv2.INTER_AREA).astype(np.float32)
        lit=before>max(55,float(before.mean()+before.std()))
        if (lit.sum()<20 or cv2.matchTemplate(after,before,cv2.TM_CCOEFF_NORMED).item()<.90
                or np.abs(before[lit]-after[lit]).mean()>15):
            raise SceneChanged(frame)
        # Require the illuminated strokes to remain throughout the identified
        # control. A bright bezel can otherwise hide the loss of the smaller
        # adjacent DOWN label in a single average over the panel.
        lit_count=lit.reshape(8,12,8,12).sum(axis=(1,3))
        lost_light=(np.maximum(before-after,0)*lit).reshape(8,12,8,12).sum(axis=(1,3))
        if np.any((lit_count>=5) & (lost_light>38*lit_count)):
            raise SceneChanged(frame)
        # DOWN and its bezel can stay lit after the actionable F disappears.
        # Verify the lettering at the reported point, allowing slight sway.
        cx=round((x-box[0])*96/(box[2]-box[0]))
        cy=round((y-box[1])*96/(box[3]-box[1]))
        letter=before[max(0,cy-7):cy+7,max(0,cx-7):cx+7]
        area=after[max(0,cy-10):cy+10,max(0,cx-10):cx+10]
        if letter.std()<8 or cv2.matchTemplate(area,letter,cv2.TM_CCOEFF_NORMED).max()<.76:
            raise SceneChanged(frame)
        return stamp
    if not stationary(scene(im),scene(frame)):raise SceneChanged(frame)
    return stamp

def walk(run,stamp,seconds):
    run.port.walk_seconds=seconds
    run.port.pulse("W",stamp)
    ms,seen=run.port.last_pulse
    run.log("W",f"{ms} ms, Windows down={seen}")
    if not seen:raise Halt("W state unconfirmed")
    run.port.cancel.wait(.10 if seconds>=1.0 else .35)

class ApproachLost(Halt):
    def __init__(self, message, front_bearing, stalled=None):
        super().__init__(message)
        self.front_bearing = front_bearing
        self.stalled = stalled


def aligned_exterior_approach(frame, match=None):
    """The character is still outside, short of the lift, with gear ahead."""
    if match is None:
        match = locate(frame,references()) or reacquire(frame)
    return bool(match and match[0] in ("middle","mid-leg","far-leg","approach",
                                        "rear-pair","collars","tracked","front-foot")
                and abs(match[1]-.5) <= .045
                and not (ready_to_call(frame) or lowered_side(frame) or at_personnel_console(frame)))


def approach_leg(run,stream,eyes,last,pace):
    from boarding_recovery import search_nearby
    try:
        return follow_approach(run,stream,eyes,last,pace)
    except ApproachLost as issue:
        reason, bearing, stalled = str(issue), issue.front_bearing, issue.stalled

    def gear(frame):
        if bearing is None:
            rear = rear_gear(frame)
            if rear:
                return rear
        match = locate(frame,references()) or reacquire(frame)
        if match and (bearing is None or match[0] != "collars"):
            return match

    def recognize(frame):
        arrival = ready_to_call(frame)
        if isinstance(arrival,tuple):
            return "call", arrival
        if bearing is not None and close_panel_approach(frame,bearing) is not None:
            return "side-survey", None
        if arrival:return "call", arrival
        if lowered_side(frame) or at_personnel_console(frame):
            # Another player may have called the lift during our approach.
            # The lift stage confirms it is down again before entering.
            return "call", True
        match = gear(frame)
        if not match:
            return None
        # Seeing the same static foot again after a failed walk does not
        # unlock another walk. Require a larger foot or a new landmark.
        if stalled and match[0] == stalled[0] and match[2] <= stalled[2]*1.012:
            return None
        return "gear", match

    def aligned(frame):
        match = gear(frame)
        if match:
            return aligned_exterior_approach(frame,match)
        # Even if the foot is briefly hidden, ELEVATOR and the neighboring
        # CARGO BAY pin can independently corroborate the last front bearing.
        if bearing is not None:
            marker = named_elevator(frame)
            return bool(marker and abs(marker[1]-.5) <= .045 and
                        abs(marker[1]-bearing) <= .035 and marker[5] > .13)
        return False

    run.log("RECOVERY", f"{reason}. Checking the landing gear from nearby.")
    found = search_nearby(run,stream,recognize,aligned)
    if not found:
        raise Halt(f"{reason}. Landing gear search exhausted.")
    frame, (kind, evidence) = found
    if kind=="side-survey":return frame,None
    if kind == "call":
        return (frame,evidence) if isinstance(evidence,tuple) else None
    # Start from a fresh view. Preserve the rear-to-front handoff so the
    # peripheral collars cannot redirect a character already at the lift.
    new_bearing = None if evidence[0] in ("collars","rear-pair") else evidence[1]
    return follow_approach(run,stream,eyes,last,pace,new_bearing)


def follow_approach(run,stream,eyes,last,pace,front_bearing=None):
    refs=references()
    cadence=getattr(run,"approach_pace",None)
    if not isinstance(cadence,ApproachPace):cadence=ApproachPace()
    misses=0
    prev=None
    tracked=None
    from leg_track import LegTrack
    rolling=LegTrack()
    walked_scale=None
    rear_seen=False
    rear_gap_after_walk=None
    rear_waits=0
    progress_waits=0
    looks=0
    changes=0
    checks_without_growth=0
    final_advances=0
    largest_size={}
    last_walk_target=None
    last_gear=None
    def lost(message, stalled=None):
        # A blind entry or contradictory unconfirmed gear is not a route.
        if front_bearing is None and not rear_seen and last_gear is None:
            return Halt(message)
        return ApproachLost(message,front_bearing,stalled)
    def step_stamp(im):
        nonlocal changes,last_walk_target
        last_walk_target=None
        try:
            stamp=refreshed(run,stream,im)
        except SceneChanged as changed:
            changes+=1
            run.log("WAIT","View changed before input; rechecking the leg")
            if changes>=5:
                im.save(run.directory/"leg-before-change.jpg",quality=90)
                changed.frame.save(run.directory/"leg-halt.png")
                raise Halt("Five consecutive scene changes prevented a stable leg decision")
            run.port.cancel.wait(.25)
            return None
        changes=0
        return stamp
    while checks_without_growth<58:
        checks_without_growth+=1
        _,im=live(run,stream)
        # Even a clearly readable ELEVATOR pin can still be far ahead
        # between the back feet. Follow the pair first while it is visible.
        rear=rear_gear(im) if front_bearing is None else None
        if rear:
            _,check=live(run,stream)
            again=rear_gear(check)
            if not again:continue
            # Collar labels sit inboard of the feet. The two methods can
            # confirm the same steering direction, but their widths differ.
            if rear[0]==again[0]:
                if max(abs(a-b) for a,b in zip(rear[1:3],again[1:3]))>.014:continue
            elif abs(rear[1]-again[1])>.025:
                continue
            bearing,gap=again[1:3]
            if again[0]=="rear-pair" and rear_gap_after_walk is not None and gap<=rear_gap_after_walk+.002:
                # The first frame after W releases can precede movement on screen.
                rear_waits+=1
                if rear_waits>=3:raise lost("Rear legs did not spread after walking",again)
                run.port.cancel.wait(.3)
                continue
            rear_waits=0
            if not rear_seen:run.log("STAGE","Walk between the two rear legs")
            rear_seen=True
            im,m=check,again
            if m[0]=="rear-pair":
                run.log("REAR LEGS",f"Centering between rear feet; separation {gap:.1%}")
            else:
                run.log("REAR LEGS","Both docking collars and hull lights confirm the midpoint")
        else:
            if rear_seen and front_bearing is None:
                # A single missed pair must not switch to the distant front
                # gear that can already be seen between the two back feet.
                _,im=live(run,stream)
                if rear_gear(im) is not None:
                    continue
            arrival=ready_to_call(im)
            if isinstance(arrival,tuple):return im,arrival
            if front_bearing is not None and close_panel_approach(im,front_bearing) is not None:
                run.log("LIFT","Front strut reached call size; stopping to look up and to each side")
                return im,None
            if arrival:return None
            m=locate(im,refs)
            if front_bearing is not None and m and m[0]=="collars":
                m=None
        if m is None or (m[0] not in ("rear-pair","collars") and (rolling.locked or m[0]=="mid-leg")):
            fit=rolling.observe(im)
            if fit and (m is None or m[0] not in ("near","middle","front-foot")):
                # A different saved view starts a new scale baseline. The
                # independent scene-progress check still applies to this step.
                if rolling.reacquired:walked_scale=None
                if walked_scale is not None and fit[2]<=walked_scale*1.008:
                    progress_waits+=1
                    if progress_waits>=4:raise lost("Front leg did not expand after walking",fit)
                    run.port.cancel.wait(.14)
                    continue
                walked_scale=None
                m=fit
                run.log("TRACK",f"Shaft and foot: {fit[3]}/{fit[4]} points; relative size {fit[2]:.3f}")
        if m is None and tracked is not None:
            # Follow the previously confirmed shaft and foot as the word leaves the top.
            from bridge import bridge
            candidate=bridge(im,tracked[1],0)
            if (candidate and candidate[3]>=18 and candidate[3]>=.75*candidate[4]
                    and abs(candidate[1]-tracked[1])<.045
                    and .90<=candidate[2]/tracked[2]<=1.35):
                m=candidate
        if m is None and (front_bearing is not None or rear_seen or last is None):
            candidate=reacquire(im)
            if candidate:
                # Reacquire on a second foreground frame before trusting a wordless fit.
                _,confirm=live(run,stream)
                again=reacquire(confirm)
                if (again and candidate[0]==again[0] and abs(candidate[1]-again[1])<.015
                        and abs(candidate[2]-again[2])<.06
                        and (front_bearing is None or abs(again[1]-front_bearing)<.085)
                        and (tracked is None or (abs(again[1]-tracked[1])<.065
                             and .85<=again[2]/tracked[2]<=1.40))):
                    m,im=again,confirm
        # After the two rear checks above, a separated ELEVATOR and CARGO BAY
        # can mark the front bearing even when XL HANGAR covers the front foot.
        if m is None:
            label=named_elevator(im,front_bearing)
            if label:
                _,check=live(run,stream)
                again=named_elevator(check,front_bearing)
                if again and abs(label[1]-again[1])<.012 and abs(label[5]-again[5])<.02:
                    im,m=check,again
        if m is None and front_bearing is None and not looks:
            if rear_seen:
                # At the sides the shoes leave the frame. Survey for the front
                # leg while stationary; never use disappearance alone to walk.
                if misses==0:
                    stamp=step_stamp(im)
                    if stamp is None:continue
                    run.port.pulse("aim",stamp,0,-34)
                    run.port.cancel.wait(.30)
                    prev=None
                misses+=1
                if misses>4:
                    im.save(run.directory/"leg-halt.png")
                    raise lost("Could no longer confirm either the rear legs or the front leg under ELEVATOR")
                continue
        if m and m[0]!="rear-pair":
            rear_gap_after_walk=None
        if m and m[0]=="near":return
        if m and m[0] in ("approach","far-leg","middle","mid-leg","tracked","elevator-word","front-foot"):
            if front_bearing is None:run.log("STAGE","Walk toward the front leg beneath ELEVATOR")
            front_bearing=m[1]
            rear_seen=False
        if m and m[0]=="middle":
            tracked=m
        # Count a new maximum only after walking toward that same physical
        # target. Camera movements, fixed-size HUD words, and switches
        # between gear references cannot extend the approach.
        target=None
        if m and m[0] in ("rear-pair","collars","tracked","middle","mid-leg"):
            target=(m[0],rolling.scale_reference if m[0]=="tracked" else None)
            size=m[2]
            peak=largest_size.setdefault(target,size)
            if size>peak+max(.002,peak*.01):
                largest_size[target]=size
                if target==last_walk_target:
                    checks_without_growth=0
                    last_walk_target=None
        if m:
            last_gear=m
            misses=0
            off=m[1]-.5
            following_rear=m[0] in ("rear-pair","collars")
            hold=rear_hold(stream) if following_rear else FRONT_HOLD_SECONDS
            # On the front approach, centering the foot gives the next short
            # steps room to advance before another stationary camera survey.
            yaw=int(np.clip(off*260,-35,35)) if following_rear else round(np.clip(off*1350,-145,145))
        else:
            # Limited handoff across the last named range to the visible marker.
            misses+=1
            if misses>4:
                if isinstance(getattr(run,"directory",None),Path):
                    im.save(run.directory/"leg-halt.png")
                # Range brings us to the gear survey even if the two legs
                # were never seen. It authorizes looking for them; the
                # recovery step still requires fresh aligned exterior cues.
                if last is not None:
                    raise ApproachLost("Elevator bearing lost",front_bearing)
                raise lost("Elevator bearing lost")
            if front_bearing is not None:
                if misses in (1,3):
                    stamp=step_stamp(im)
                    if stamp is None:
                        misses-=1
                        continue
                    run.port.pulse("aim",stamp,0,-34)
                    run.port.cancel.wait(.30)
                    prev=None
                    walked_scale=None
                continue
            # A prior distance or a compass heading cannot place the ship's feet.
            # Survey the last known approach with W released and re-read the scene.
            if last is not None and misses in (1,3):
                stamp=step_stamp(im)
                if stamp is not None:
                    run.port.pulse("aim",stamp,0,32 if misses==1 else -64)
                    prev=None
                    run.port.cancel.wait(.3)
            continue
        current=scene(im)
        spreading = m and m[0]=="rear-pair" and rear_gap_after_walk is not None and m[2]>rear_gap_after_walk+.002
        if prev is not None and not spreading and np.abs(prev-current).mean()<1.5:
            progress_waits+=1
            if progress_waits>=4:raise lost("No apparent progress",m)
            run.port.cancel.wait(.14)
            continue
        progress_waits=0
        if m and m[0] in ("middle","tracked","mid-leg","elevator-word","front-foot"):
            score,word_x,word_y,_=word_match(raster(im),refs)
            visible=score>=.72 and abs(word_x-m[1])<.09
            high_leg=m[0] in ("middle","tracked") and m[5]<.50
            # A high marker is expected during the approach. Alternate a
            # pitch correction with a step on a fresh, independently matched
            # leg instead of repeatedly pitching while standing still.
            physical=m[0] in ("middle","mid-leg","tracked","front-foot")
            if ((visible and word_y<.13) or (not visible and (looks or high_leg))) and not (physical and looks):
                if looks>=4:
                    raise lost("Look-up survey ended without a usable elevator bearing",m)
                run.log("LOOK UP","Front leg verified; raising view with W and F released")
                stamp=step_stamp(im)
                if stamp is None:continue
                pitch=-round(np.clip((.24-word_y)*860,34,125)) if visible else -68
                run.port.pulse("aim",stamp,yaw if abs(off)>.045 else 0,pitch)
                looks+=1
                walked_scale=None
                prev=None
                run.port.cancel.wait(.30)
                continue
            if visible and word_y>=.13:looks=0
        if m[0]=="front-foot" and abs(off)>.055:
            correction=try_front_strafe(run,stream,im,m[1])
            if isinstance(correction,tuple):return correction
            if correction:
                walked_scale=prev=None
                continue
        stamp=step_stamp(im)
        if stamp is None:continue
        if abs(off)>.045:
            walked_scale=None
            rear_gap_after_walk=None
            run.port.pulse("aim",stamp,yaw,0)
            run.port.cancel.wait(.3);prev=None
        else:
            if m[0]=="front-foot":
                if final_advances>=2:
                    raise lost("Two final steps did not reach the lift call position",m)
                final_advances+=1
            looks=0
            walked_scale=m[2] if m and m[0]=="tracked" else None
            rear_gap_after_walk=m[2] if m and m[0]=="rear-pair" else None
            try:
                with cadence.watch(run,stream,hold,following_rear=following_rear,before=im,before_gear=m,
                                   front_lift=None if following_rear else
                                   lambda frame: front_lift_visible(frame,front_bearing)):
                    walk(run,stamp,hold)
            except RearGearStalled as exc:
                raise lost(str(exc),m) from exc
            last_walk_target=target
            if cadence.recheck:
                run.log("REAR LEGS" if following_rear else "LIFT",cadence.recheck)
                rear_gap_after_walk=None
                prev=None
            else:
                prev=current
    if isinstance(getattr(run,"directory",None),Path):
        im.save(run.directory/"leg-halt.png")
    raise lost("Could not verify that the landing gear was getting closer in 58 checks",last_gear)

def front_lift_visible(im,bearing=None):
    return ((bearing is not None and close_panel_approach(im,bearing) is not None)
            or under_lift(im) or call_prompt(im))

@lru_cache(1)
def call_finder():
    import importlib.util
    path=ROOT.parent/"POC008-Live-83"/"panel83.py"
    spec=importlib.util.spec_from_file_location("boarding_call_face",path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Panel()

def call_face(im):
    if im.width!=3840 or im.height<1564:return None
    hits=[]
    for top in sorted({0,im.height-1564}):
        hit=call_finder().locate(im.crop((0,top,3840,top+1564)))
        if hit and hit[0]=="full":hits.append((hit[2],hit[3]+top))
    if hits and all(np.hypot(x-hits[0][0],y-hits[0][1])<24 for x,y in hits):
        return hits[0]

@lru_cache(1)
def edge_ref():
    return cv2.imread(str(ROOT/"left-call-edge.png"),0)

def clipped_call_edge(im):
    if im.width!=3840:return None
    strip=np.asarray(im.crop((600,0,2420,132)).convert("L"))
    _,quality,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(strip,edge_ref(),cv2.TM_CCOEFF_NORMED))
    if quality>.84 and y<38:return x+650

def settled_side(run,stream):
    _,previous=live(run,stream)
    for _ in range(10):
        if run.port.cancel.wait(.18):raise Halt("Stopped during side survey")
        stamp,current=live(run,stream)
        if stationary(scene(previous),scene(current)):return stamp,current
        previous=current
    raise Halt("Side view did not settle")

def lowered_side(im):
    return lowered_platform(im,panel(im,wide=True)) or recorded_lowered_side(im)

def recorded_lowered_side(im):
    if agrees(im,"lowered-rails.jpg"):
        return True
    if agrees(im,"lowered-side.jpg"):
        box=panel(im,wide=True)
        return bool(box and box[0]>.77)
    return False

def at_personnel_console(im):
    box=panel(im)
    return bool(box and (glyph(im,box)>=.74 or button_word(im,box)=="up") and (agrees(im,"personnel-lift-console.jpg") or agrees(im,"lower-console-front.jpg")))

def resume_at_console(run,stream,eyes,image):
    if upper_landing_view(image):
        _,confirm=live(run,stream)
        if not upper_landing_view(confirm):return False
        run.log("UPPER","Upper landing confirmed; resuming turn")
        interior(run,stream,eyes)
        return True
    if not (at_personnel_console(image) or lowered_side(image)):
        return False
    _,confirm=live(run,stream)
    if not (at_personnel_console(confirm) or lowered_side(confirm)):
        return False
    run.port.check()
    run.log("STAGE","Lowered personnel lift confirmed; locating UP")
    enter_lowered(run,stream,eyes)
    run.port.check()
    interior(run,stream,eyes)
    return True

def enter_lowered(run,stream,eyes):
    _,first=settled_side(run,stream)
    if not lift_is_down(first):
        raise Halt("Lowered lift not verified on fresh view")
    _,confirm=settled_side(run,stream)
    if not lift_is_down(confirm):
        raise Halt("Lowered lift state changed")
    run.log("OPEN","Lowered lift verified before entry")
    enter(run,stream,eyes)
    ascent(run,stream,eyes)
    run.log("UPPER","Upper landing verified")

def ready_to_call(im):
    hit=call_prompt(im)
    if hit:return hit
    current=features(im,SCENE_BOUNDS)
    return (agrees(im,"near.jpg",current) or near_geometry(im)
            or agrees(im,"call-side.jpg",current) or agrees(im,"call-offset.jpg",current)
            or under_lift(im))

def side_marker(im):
    # The overhead pin moves outside the central leg-tracking region when
    # either call panel is in front of the player.
    score,x,y,_=best(raster(im),references()[0],(.96,1,1.04),(.13,0,.90,.83))
    return (x,y) if score>=.74 else None

class CallSurvey:
    # Screen positions of ELEVATOR when looking at the left and right panels.
    # In the successful recording the left panel was actionable with the pin
    # at (73%,10%) and (83%,6%). Also cover higher pitches on both sides.
    goals=((.73,.10),(.83,.06),(.27,.10),(.17,.06),
           (.27,.29),(.50,.29),(.73,.29),(.73,.46),(.50,.46),(.27,.46))

    def __init__(self, at_front_leg=False):
        self.position=(.5,.02)
        self.index=0
        self.attempts=0
        # Offsets from the approach view. Check the raised housing first,
        # then each side at the same pitch before making a wider survey.
        self.close_offsets=iter(((0,-64),(-90,-96),(90,-96),(0,-160)) if at_front_leg else ())
        self.close_offset=(0,0)
        self.pending_offset=None

    def next_move(self,marker):
        if marker is not None:self.position=marker
        if self.pending_offset is None:
            self.pending_offset=next(self.close_offsets,None)
        if self.pending_offset is not None:
            return tuple(target-now for target,now in zip(self.pending_offset,self.close_offset))
        x,y=self.position
        while self.index<len(self.goals):
            tx,ty=self.goals[self.index]
            if (abs(tx-x)>.035 or abs(ty-y)>.035) and self.attempts<5:
                # From the recorded camera sweep, 160 counts moved the pin
                # about 8% horizontally or 16% vertically near screen centre.
                return (round(np.clip((x-tx)*2000,-320,320)),
                        round(np.clip((y-ty)*960,-190,190)))
            self.index+=1
            self.attempts=0
        return None

    def moved(self,delta):
        # If the pin is momentarily clipped, continue from the last measured
        # pose. The next visible pin replaces this estimate.
        dx,dy=delta
        x,y=self.position
        self.position=(x-dx/2000,y-dy/960)
        if self.pending_offset is not None:
            self.close_offset=tuple(now+change for now,change in zip(self.close_offset,delta))
            self.pending_offset=None
            return
        self.attempts+=1

def call_prompt(im):
    return prompt(im) or call_face(im)

def lift_lip(im, marker):
    x,y=round(marker[0]*960),round(marker[1]*512)
    small=cv2.resize(np.asarray(im.convert("L")),(960,512),interpolation=cv2.INTER_AREA)
    return small[y+8:y+60,x-60:x+55]

@lru_cache(1)
def front_foot_lip():
    with Image.open(ROOT/"front-foot-raised-lip.png") as sample:
        return np.asarray(sample).copy()

def raised_approach_lip(im):
    marker=side_marker(im)
    if marker is None:return None
    lip=lift_lip(im,marker)
    sample=front_foot_lip()
    if lip.shape==sample.shape and cv2.matchTemplate(lip,sample,cv2.TM_CCOEFF_NORMED).item()>.82:
        return marker,lip

def strafe_dispatch_stamp(run,stream,confirmed,marker):
    # The second view has already passed the full panel search. Check for
    # changes on the dispatch view without repeating native-resolution OCR.
    def reduced(frame):
        return frame.resize((960,512),Image.Resampling.BOX).convert("RGB")
    baseline=reduced(confirmed)
    before_scene=scene(baseline)
    blue=np.asarray(baseline.getchannel("B"))
    kernel=np.ones((3,3),np.uint8)
    brightest=cv2.dilate(blue,kernel)
    dimmest=cv2.erode(blue,kernel)
    x,y=round(marker[0]*960),round(marker[1]*512)
    # Keep the mechanical lip under the last confirmed ELEVATOR mark.
    lip=np.asarray(baseline.convert("L"))[y+8:y+60,x-60:x+55]
    stamp,fresh=live(run,stream)
    if fresh.size!=confirmed.size:raise SceneChanged(fresh)
    after=reduced(fresh)
    if not stationary(before_scene,scene(after)):raise SceneChanged(fresh)
    window=np.asarray(after.convert("L"))[max(0,y+3):y+65,max(0,x-65):x+60]
    if (window.shape[0]<lip.shape[0] or window.shape[1]<lip.shape[1]
            or cv2.matchTemplate(window,lip,cv2.TM_CCOEFF_NORMED).max()<.93):
        raise SceneChanged(fresh)
    # A new blue or white control can be small and far to either side.
    # Count local changed bright pixels throughout the play area. The
    # one-pixel envelope accommodates shimmer in a stationary capture.
    observed=np.asarray(after.getchannel("B"))
    altered=((cv2.subtract(observed,brightest)>23)&(observed>78)
            |(cv2.subtract(dimmest,observed)>23)&(blue>78)).astype(np.uint8)
    # Ignore only the same fixed HUD corners excluded by the panel finder.
    altered[:163,:182]=0
    altered[:66,835:]=0
    altered[389:,758:]=0
    altered[399:,:96]=0
    if cv2.boxFilter(altered,cv2.CV_16U,(9,9),normalize=False).max()>=10:
        raise SceneChanged(fresh)
    return stamp

def try_front_strafe(run,stream,im,bearing):
    """Correct the grounded front-foot alignment once, ahead of the call stage."""
    from leg import near_approach
    if (getattr(run.port,"supports_boarding_adjustments",False) is not True
            or getattr(run,"exterior_strafe_used",False) is True or not .055<abs(bearing-.5)<.14):
        return False
    outline=raised_approach_lip(im)
    if outline is None:return False
    marker,lip=outline
    # Spend the candidate before recapturing. A contradictory view returns
    # the route to ordinary steering instead of perpetually retrying a strafe.
    run.exterior_strafe_used=True
    _,confirm=live(run,stream)
    hit=call_prompt(confirm)
    if hit:return confirm,hit
    if lift_is_down(confirm) or under_lift(confirm) or close_panel_approach(confirm) is not None:
        return confirm,None
    foot=near_approach(confirm)
    if (not foot or abs(foot[0]-bearing)>.013 or not .055<abs(foot[0]-.5)<.14
            or (registered_lip_score(confirm,marker,lip) or 0)<.91):
        return True  # Reinspect the changed view before any movement.
    try:
        stamp=strafe_dispatch_stamp(run,stream,confirm,marker)
    except SceneChanged as changed:
        hit=call_prompt(changed.frame)
        return (changed.frame,hit) if hit else True
    key="A" if foot[0]<.5 else "D"
    run.port.pulse(key,stamp)
    run.log("LEG",f"One short {key} correction toward the front foot")
    return True

@lru_cache(1)
def raised_lips():
    samples=[cv2.imread(str(ROOT/"raised-lift-lip.png"),cv2.IMREAD_GRAYSCALE)]
    for name in ("near.jpg","call-side.jpg","a1e8ff69-3a85-4ee4-96ed-3738a57bb080.png"):
        with Image.open(ROOT/name) as im:
            samples.append(lift_lip(im,side_marker(im)))
    return samples

def raised_marker(im):
    marker=side_marker(im)
    if marker is None:return None
    lip=lift_lip(im,marker)
    # The pin remains above the gear while the lift descends. Inspect the
    # mechanical lip below the letters, which moves relative to that pin.
    if any(ref.shape == lip.shape and cv2.matchTemplate(lip,ref,cv2.TM_CCOEFF_NORMED).item()>.80
           for ref in raised_lips()):
        return marker
    return None

def under_lift(im):
    marker=raised_marker(im)
    return bool(marker and (close_strut_under_marker(raster(im),*marker) or near_geometry(im)
                            or agrees(im,"call-side.jpg")))

def housing_descriptors(gray):
    points,desc=cv2.SIFT_create(nfeatures=600).detectAndCompute(gray,None)
    return np.float32([p.pt for p in points]),desc

@lru_cache(1)
def lowered_housing_reference():
    return housing_descriptors(cv2.imread(str(ROOT/"lowered-console-housing.png"),cv2.IMREAD_GRAYSCALE))

def lowered_housing(im,box):
    # At call distance the small screen is often too blurred for OCR. Verify
    # the relative location and scale of mechanical features around the screen.
    x,y,w,h=box
    if not .007<w<.045:return False
    bounds=tuple(round(v*n) for v,n in zip((x-6*w,y-4*h,x+6*w,y+1.6*h),im.size*2))
    housing=np.asarray(im.crop(bounds).convert("L").resize((360,320)))
    pts,ref=lowered_housing_reference()
    coords,desc=housing_descriptors(housing)
    if desc is None or len(desc)<2:return False
    matches=[a for a,b in cv2.BFMatcher().knnMatch(ref,desc,k=2)
             if a.distance<.72*b.distance and 105<pts[a.queryIdx,0]<250]
    if len(matches)<14:return False
    source=pts[[m.queryIdx for m in matches]]
    dest=coords[[m.trainIdx for m in matches]]
    mat,mask=cv2.estimateAffinePartial2D(source,dest,method=cv2.RANSAC,ransacReprojThreshold=4)
    if mat is None:return False
    support=source[mask.ravel()>0]
    extent=np.ptp(support,axis=0)
    center=np.array([180,220])
    return (len(support)>=14 and extent[0]>45 and extent[1]>60 and
            .85<mat[0,0]<1.17 and abs(mat[1,0])<.08 and
            np.linalg.norm(mat[:,:2]@center+mat[:,2]-center)<28)

@lru_cache(1)
def lowered_platform_parts():
    # Left carriage rail, stationary landing foot and extended deck, relative
    # to the purple screen. The samples exclude the screen itself and HUD.
    ref=cv2.imread(str(ROOT/"lowered-platform-front.png"),cv2.IMREAD_GRAYSCALE)
    return tuple((ref[t:b,l:r],(l+r)/2-158.5,(t+b)/2-53)
                 for l,t,r,b in ((87,6,142,85),(2,95,85,143),(56,152,307,206)))

def lowered_platform(im,box):
    if box is None:return False
    x,y,w,h=box
    if not (.006<w<.041 and .020<h<.14):return False
    height=round(960*im.height/im.width)
    gray=np.asarray(im.convert("L").resize((960,height),Image.Resampling.BILINEAR))
    # At distance the segmented screen width varies by a pixel or two.
    # All three pieces must agree at the same scale and at their expected
    # offsets. A carriage still in flight sits above the grounded foot.
    for factor in (1.,.92,1.09,.84,1.18):
        scale=w*960/10.5*factor
        for part,dx,dy in lowered_platform_parts():
            template=cv2.resize(part,None,fx=scale,fy=scale,interpolation=cv2.INTER_LINEAR)
            ph,pw=template.shape
            left=round(960*x+dx*scale-pw/2)
            top=round(height*y+dy*scale-ph/2)
            margin=max(5,round(7*scale))
            area=gray[max(0,top-margin):max(0,top+ph+margin),
                      max(0,left-margin):max(0,left+pw+margin)]
            if area.shape[0]<ph or area.shape[1]<pw:break
            if cv2.matchTemplate(area,template,cv2.TM_CCOEFF_NORMED).max()<.78:break
        else:
            return True
    return False

def lift_is_down(im):
    box=panel(im,wide=True)
    if box:
        if lowered_platform(im,box):return True
        score=glyph(im,box)
        if score>=.58 and lowered_housing(im,box):return True
        word=button_word(im,box)
        if word=="open":return False
        if word=="up" or score>.70:return True
    return recorded_lowered_side(im)

def call_stamp(run,stream,im,cue):
    if isinstance(cue,tuple):
        return refreshed(run,stream,im,call_target=cue)
    # Close-range geometry was checked on im. Recheck the closed lip and the
    # whole scene on the dispatch frame, keeping the input within its time limit.
    stamp,fresh=live(run,stream)
    if not stationary(scene(im),scene(fresh)) or raised_marker(fresh) is None:
        raise SceneChanged(fresh)
    return stamp

CALL_NUDGE_SECONDS=4
CALL_RESPONSE_SECONDS=6

def registered_lip_score(im, marker, original_lip):
    current=side_marker(im)
    if current is None or np.linalg.norm(np.subtract(current,marker))>=.025:
        return None
    lip=lift_lip(im,current)
    if lip.shape!=original_lip.shape:
        return None
    return cv2.matchTemplate(lip,original_lip,cv2.TM_CCOEFF_NORMED).item()

def same_call_housing(before,after,bearing):
    if before.size!=after.size or not stationary(scene(before),scene(after)):return False
    # A global scene comparison alone can miss a moving carriage above the leg.
    width,height=before.size
    bounds=(round((bearing-.11)*width),round(.03*height),
            round((bearing+.11)*width),round(.90*height))
    def tiles(frame):
        gray=frame.crop(bounds).convert("L").resize((96,192),Image.Resampling.BILINEAR)
        return np.asarray(gray,dtype=np.int16).reshape(12,16,6,16)
    difference=np.abs(tiles(before)-tiles(after))
    return np.max(np.mean(difference,axis=(1,3)))<12

def position_call_stamp(run,stream,first,bearing):
    _,second=live(run,stream)
    other=close_panel_approach(second)
    if (other is None or abs(other-bearing)>.025 or panel(second,wide=True) or lift_is_down(second)
            or not same_call_housing(first,second,bearing)):
        raise SceneChanged(second)
    # Recognition can take longer than the input stamp lifetime. Register
    # the confirmed scene again on the exact frame used to dispatch F.
    stamp,last=live(run,stream)
    if panel(last,wide=True) or not same_call_housing(second,last,other):
        raise SceneChanged(last)
    return stamp

def attempt_position_calls(run,stream,before):
    """False means the initial pose changed before any call was sent."""
    bearing=close_panel_approach(before)
    if bearing is None or panel(before,wide=True) or lift_is_down(before):return False
    try:
        stamp=position_call_stamp(run,stream,before,bearing)
    except SceneChanged:
        return False
    run.port.pulse("F",stamp)
    run.log("CALL","Pressed F at the confirmed close front leg")
    return finish_position_calls(run,stream,before,bearing,1)

def finish_position_calls(run,stream,before,bearing,attempts):
    """One bounded camera sweep, including the wait after its last call."""
    started=time.monotonic()
    route_end=getattr(run,"attempt_deadline",None)
    deadline=min(started+40,route_end) if isinstance(route_end,(int,float)) else started+40
    survey=CallSurvey(at_front_leg=True)
    marker=raised_marker(before)
    lip=lift_lip(before,marker) if marker else None
    baseline=before
    observed_motion=False
    down_reads=0
    looks=0
    called_at=started
    looking=False
    while time.monotonic()<deadline:
        if run.port.cancel.wait(.35):raise Halt("Stopped while watching the lift")
        _,frame=live(run,stream)
        if lift_is_down(frame):
            observed_motion=True
            down_reads+=1
            if down_reads>=2:
                run.log("OPEN","Lowered personnel lift confirmed twice")
                return True
            continue
        down_reads=0
        if observed_motion:continue
        # A physical console of uncertain state preempts sending F.
        if panel(frame,wide=True):continue
        if marker and lip is not None:
            quality=registered_lip_score(frame,marker,lip)
            if quality is not None and quality<.65:
                observed_motion=True
                run.log("WAIT","Lift housing moved; waiting for the lowered platform")
                continue
        if time.monotonic()-called_at<CALL_NUDGE_SECONDS:continue
        if not looking and baseline is not None and not same_call_housing(baseline,frame,bearing):
            # The change could be player sway or carriage motion. Keep the
            # camera still until the reference returns or descent is confirmed.
            continue
        if looking:
            next_bearing=close_panel_approach(frame)
            cue=call_prompt(frame) if next_bearing is None else None
            if next_bearing is not None or cue or under_lift(frame):
                try:
                    if next_bearing is not None:
                        stamp=position_call_stamp(run,stream,frame,next_bearing)
                        bearing=next_bearing
                    else:
                        stamp=call_stamp(run,stream,frame,cue or True)
                except SceneChanged:
                    continue
                if time.monotonic()>=deadline:break
                run.port.pulse("F",stamp)
                attempts+=1
                run.log("CALL",f"Pressed F at the lift after looking around (call {attempts})")
                called_at=time.monotonic()
                looking=False
                baseline=frame
                marker=raised_marker(frame)
                lip=lift_lip(frame,marker) if marker else None
                continue
        if looks>=4:
            if looking:break
            continue
        try:
            stamp=refreshed(run,stream,frame)
        except SceneChanged:
            continue
        if time.monotonic()>=deadline:break
        delta=survey.next_move(None)
        run.port.pulse("aim",stamp,*delta)
        survey.moved(delta)
        looks+=1
        run.log("LOOK","Checking another side of the lift")
        looking=True
        marker=lip=baseline=None  # camera motion must never count as descent
        if run.port.cancel.wait(.30):raise Halt("Stopped while the lift view was settling")
    raise Halt(f"Lift descent unconfirmed after {attempts} calls at the front leg")

def watch_call(run,stream,before,cue):
    attempts=1
    called=time.monotonic()
    attempt_deadline=getattr(run,"attempt_deadline",None)
    if not isinstance(attempt_deadline,(int,float)):
        attempt_deadline=called+600
    deadline=min(called+40,attempt_deadline)
    original_scene=scene(before)
    marker=side_marker(before)
    original_lip=lift_lip(before,marker) if marker else None
    descent_seen=False
    changed_reads=0
    steady_reads=0
    nudged=False
    # Keep the camera within twelve counts of its starting position. The
    # first small look favors the side where the call panel was observed.
    first_yaw=-12 if isinstance(cue,tuple) and cue[0]<before.width/2 else 12
    yaw_position=0
    confirmed=0
    index=0
    def still_closed(frame):
        score=registered_lip_score(frame,marker,original_lip)
        return score is not None and score>=.80
    while time.monotonic()<deadline:
        if run.port.cancel.wait(.35):raise Halt("Stopped while watching the personnel lift")
        try:
            _,after=live(run,stream)
        except Halt as exc:
            if not str(exc).startswith("No fresh, visually consistent game frame."):raise
            confirmed=0
            steady_reads=0
            continue
        if index<32:
            after.save(run.directory/f"call-after-{index:02}.jpg",quality=88)
        elif index%8==0:
            after.save(run.directory/"call-latest.jpg",quality=88)
        index+=1
        if lift_is_down(after):
            descent_seen=True
            confirmed+=1
            if confirmed>=2:
                run.log("OPEN","Lift down; approaching the UP console")
                return
            continue
        confirmed=0
        if descent_seen:continue
        lip_match=registered_lip_score(after,marker,original_lip) if marker is not None else None
        if (isinstance(cue,tuple) and attempts==1 and lip_match is None and changed_reads==0
                and time.monotonic()-called>=CALL_NUDGE_SECONDS and not under_lift(after)):
            bearing=close_panel_approach(after)
            if (bearing is not None and not panel(after,wide=True)
                    and same_call_housing(before,after,bearing)):
                return finish_position_calls(run,stream,after,bearing,attempts)
        if marker is None:
            # A side-panel F alone can trigger the first call. Only repeat
            # once the raised physical assembly provides a motion reference.
            if not under_lift(after):
                steady_reads=0
                continue
            marker=side_marker(after)
            if marker is None:
                steady_reads=0
                continue
            original_lip=lift_lip(after,marker)
            lip_match=registered_lip_score(after,marker,original_lip)
        if lip_match is not None:
            # In the descent recording the overhead marker stays still as the
            # lip moves away. F can remain visible for several of these frames.
            changed_reads = changed_reads+1 if lip_match<.65 else 0
            if changed_reads>=2:
                descent_seen=True
                run.log("WAIT","Lift housing moved; watching for the lowered platform")
                continue
        current_scene=scene(after)
        if lip_match is None or lip_match<.80 or (original_scene is not None and not stationary(original_scene,current_scene)):
            steady_reads=0
            continue
        fresh=call_prompt(after) or under_lift(after)
        if not fresh:
            steady_reads=0
            continue
        steady_reads+=1
        if original_scene is None:
            original_scene=current_scene
        interval=CALL_RESPONSE_SECONDS if nudged else CALL_NUDGE_SECONDS
        if steady_reads<2 or time.monotonic()-called<interval:continue
        try:
            stamp=refreshed(run,stream,after,call_target=fresh if isinstance(fresh,tuple) else None,
                            check_frame=still_closed)
        except SceneChanged:
            steady_reads=0
            continue
        if time.monotonic()>=deadline:break
        if not nudged:
            next_position=first_yaw if yaw_position!=first_yaw else -first_yaw
            run.port.pulse("aim",stamp,next_position-yaw_position,0)
            yaw_position=next_position
            nudged=True
            steady_reads=0
            # Recheck the physical lip against its ORIGINAL appearance after
            # the look and establish two steady views at this new angle.
            original_scene=None
            run.log("LOOK","Small look by the raised lift; checking again before F")
            continue
        run.port.pulse("F",stamp)
        attempts+=1
        nudged=False
        called=time.monotonic()
        steady_reads=0
        deadline=min(called+40,attempt_deadline)
        run.log("CALL",f"Lift still raised; pressed F again (call {attempts})")
    raise Halt(f"Lift descent unconfirmed after {attempts} call{'s' if attempts!=1 else ''}")

def call_lift(run,stream,eyes,sighting=None):
    from leg import close_panel_approach, near_approach, overshot_panel_approach
    sweep=CallSurvey()
    lifts=0
    recovered=False
    closed_gap=False
    check_distance=True
    search_at_leg=False
    can_back_up=(sighting is not None and sighting[1] is None
                 and getattr(run.port,"supports_boarding_adjustments",False) is True)
    for step in range(41):
        if sighting is None:
            _,im=live(run,stream)
            hit=call_prompt(im)
        else:
            im,hit=sighting
            sighting=None
            if hit is None:hit=call_prompt(im)
        if lift_is_down(im):
            _,confirm=live(run,stream)
            if lift_is_down(confirm):
                run.log("OPEN","Lowered personnel lift is already present")
                return
            continue
        cue=hit or under_lift(im)
        if cue:
            try:
                stamp=call_stamp(run,stream,im,cue)
            except SceneChanged as changed:
                sighting=(changed.frame,call_prompt(changed.frame))
                continue
            run.port.pulse("F",stamp)
            source="the lift call panel" if hit else "the verified raised personnel lift"
            run.log("CALL",f"Pressed F at {source}; watching for descent")
            im.save(run.directory/f"side-{step:02}.jpg",quality=90)
            return watch_call(run,stream,im,cue)
        if check_distance:
            check_distance=False
            if close_panel_approach(im) is not None:
                closed_gap=True
                if can_back_up and overshot_panel_approach(im) is not None and side_marker(im) is None:
                    can_back_up=False
                    _,confirm=settled_side(run,stream)
                    # Only retrace the last approach at the fully clipped,
                    # oversized strut. A newly visible call always goes first.
                    if (overshot_panel_approach(confirm) is not None and side_marker(confirm) is None
                            and not (lift_is_down(confirm) or call_prompt(confirm) or under_lift(confirm))
                            and stationary(scene(im),scene(confirm))):
                        try:
                            stamp=refreshed(run,stream,confirm)
                        except SceneChanged as changed:
                            sighting=(changed.frame,call_prompt(changed.frame))
                        else:
                            run.port.pulse("S",stamp)
                            run.log("LIFT","Stepped back slightly to bring the overhead controls into view")
                            _,now=settled_side(run,stream)
                            sighting=(now,call_prompt(now))
                    else:
                        sighting=(confirm,call_prompt(confirm))
                    check_distance=True
                    continue
                if attempt_position_calls(run,stream,im):
                    return
                sweep=CallSurvey(at_front_leg=True)
                search_at_leg=True
                run.log("SIDE","Front leg at call distance. Looking slightly up, then left and right.")
                # The walk may still be settling. Try the confirmed position
                # again at rest and after each subsequent camera adjustment.
                _,settled=settled_side(run,stream)
                sighting=(settled,call_prompt(settled))
                continue
        if search_at_leg and close_panel_approach(im) is not None and attempt_position_calls(run,stream,im):
            return
        if not closed_gap and near_approach(im) is not None:
            # A close-looking foot can still be short of the overhead lift.
            # Hand it back to normal tracking once. That stage obtains new
            # observations before each move and can return a visible F directly.
            closed_gap=True
            run.log("STAGE","Close the gap to the front leg under ELEVATOR")
            sighting=approach_leg(run,stream,eyes,None,None)
            run.port.check()
            run.log("STAGE","Call the personnel lift")
            sweep=CallSurvey()
            check_distance=True
            continue
        im.save(run.directory/f"side-{step:02}.jpg",quality=90)
        marker=side_marker(im)
        delta=sweep.next_move(marker)
        if lifts<4 and (edge_x:=clipped_call_edge(im)) is not None:
            delta=(int(np.clip((edge_x-im.width/2)*.12,-48,48)),-100)
            lifts+=1
        if delta is None or step>=39:
            if recovered:break
            from boarding_recovery import search_nearby
            result=search_nearby(run,stream,lambda frame: lift_is_down(frame) or call_prompt(frame) or under_lift(frame),
                                 can_step=None if closed_gap else aligned_exterior_approach)
            recovered=True
            if not result:break
            recovered_view,evidence=result
            sighting=(recovered_view,evidence if isinstance(evidence,tuple) else None)
            continue
        try:
            stamp=refreshed(run,stream,im)
        except SceneChanged as changed:
            sighting=(changed.frame,call_prompt(changed.frame))
            continue
        run.port.pulse("aim",stamp,*delta)
        sweep.moved(delta)
        run.log("SIDE",f"Camera adjustment {delta}; waiting for settled frames")
        if run.port.cancel.wait(.25):raise Halt("Stopped during side survey")
        _,settled=settled_side(run,stream)
        sighting=(settled,call_prompt(settled))
    raise Halt("Side survey finished without a uniquely aligned calling panel")

def ascent(run,stream,eyes):
    original=select_up(run,stream,eyes)
    verify_upper(run,stream,original)

def upper_arrival(im):
    b=panel(im)
    if not b:return False
    text=screen_text(im,b)
    for name in ("upper-oblique.jpg","upper.png","upper-front.jpg"):
        if agrees(im,name):
            template=open_template(name)
            score=cv2.matchTemplate(text,template,cv2.TM_CCOEFF_NORMED).item()
            if score>.76 or button_word(im,b)=="open":return True
    return False

def open_at_button(im,original):
    box=panel(im)
    if box is None or original is None:return False
    if any(abs(a-b)>limit for a,b,limit in zip(box,original,(.025,.035,.018,.045))):return False
    text=screen_text(im,box)
    return any(cv2.matchTemplate(text,open_template(name),cv2.TM_CCOEFF_NORMED).item()>.76
               for name in ("upper-oblique.jpg","upper.png","upper-front.jpg")) or button_word(im,box)=="open"

def paired_open(run,stream,original):
    # During ascent, the background can animate between captures. Independently
    # verify the same labelled button in both sources. This is observation only.
    run.port.check()
    ref=stream.ref
    if ref is None or ref.error or ref.rect!=run.rect:return False
    with ref.lock:
        latest=ref.frames[-1] if ref.frames else None
    if not latest:return False
    seq,arrival,data=latest
    if seq<=ref.used or time.monotonic()-arrival>.13:return False
    display=screen_pixels(run.rect)
    run.port.check()
    if time.monotonic()-arrival>.25:return False
    ref.used=seq
    window=Image.frombytes("RGB",run.rect[2:],data)
    return open_at_button(window,original) and open_at_button(display,original)

def verify_upper(run,stream,original=None):
    consecutive=0
    deadline=time.monotonic()+50
    j=0
    while time.monotonic()<deadline:
        if run.port.cancel.wait(.35):raise Halt("Stopped")
        run.port.check()
        try:
            _,im,rect=stream.read(run.port.cancel)
            if rect!=run.rect:raise Halt("Game crop moved")
            im.save(run.directory/f"rise-{j:02}.jpg",quality=90)
            j+=1
            seen=upper_arrival(im) or open_at_button(im,original)
        except Halt as exc:
            if not str(exc).startswith("No fresh, visually consistent game frame."):raise
            seen=original is not None and paired_open(run,stream,original)
        consecutive=consecutive+1 if seen else 0
        if consecutive>=2:
            run.log("UPPER","Upper landing OPEN panel verified twice")
            return
    raise Halt("Upper landing OPEN panel not verified")

@lru_cache(3)
def open_template(name="open-ref.jpg"):
    with Image.open(ROOT/("open-ref.jpg" if name=="upper.png" else name)) as ref:
        return screen_text(ref,panel(ref))
def screen_text(im,b):
    x,y,w,h=b;W,H=im.size
    return np.asarray(im.crop(tuple(map(int,((x-.43*w)*W,(y-.12*h)*H,(x+.43*w)*W,(y+.12*h)*H)))).convert("L").resize((160,65)))
def glyph_match(im,b):
    return float(cv2.matchTemplate(screen_text(im,b),open_template(),cv2.TM_CCOEFF_NORMED).item())

def map_faces_interior(im):
    from boarding_navigation import map_bearing
    angle = map_bearing(im)
    return angle is not None and abs(angle) < 15


@lru_cache(2)
def lift_detail_reference(name):
    gray=cv2.imread(str(ROOT/name),cv2.IMREAD_GRAYSCALE)
    keys,desc=cv2.SIFT_create(nfeatures=2200,contrastThreshold=.018).detectAndCompute(gray,None)
    return np.float32([key.pt for key in keys])/1.5,desc


def matched_lift_detail(ref,rd,points,desc):
    if desc is None or len(desc)<2:return None
    pairs={a.trainIdx:a for a,b in cv2.BFMatcher().knnMatch(rd,desc,k=2) if a.distance<.70*b.distance}
    if len(pairs)<30:
        return None
    src=ref[[m.queryIdx for m in pairs.values()]]
    dst=points[list(pairs)]
    mat,mask=cv2.findHomography(src,dst,cv2.RANSAC,3)
    if mat is None:return None
    inliers=mask.ravel().astype(bool)
    if (inliers.sum()<max(30,len(pairs)*.55) or
            not np.all(np.ptp(dst[inliers],axis=0)>[100,48])):
        return None
    return src[inliers]


def upper_landing_view(im):
    if upper_arrival(im) or agrees(im,"upper-turn-wall.jpg"):
        return True
    # Facing out, confirm the threshold stripe and metal lip in front of the
    # doorway. The same visible doorway from inside the room is insufficient.
    if doorway(im) is not None:
        support=matched_lift_detail(*lift_detail_reference("upper-loading-threshold.jpg"),
                                    *door_features(im,(.02,.36,.96,.98)))
        if support is not None and np.all(np.ptp(support,axis=0)>[135,45]):
            return True
    support=matched_lift_detail(*lift_detail_reference("upper-lift-wall-detail.jpg"),
                                *door_features(im,(.02,.02,.97,.95)))
    if support is None or not np.all(np.ptp(support,axis=0)>[150,110]):
        return False
    # Require separate support on the upper trim and service hatch. Both
    # remain visible when the game's camera clips a bay on the minimap.
    x,y=support.T
    return np.count_nonzero(y<110)>=6 and np.count_nonzero((x>300)&(y>125))>=10


def interior(run,stream,eyes):
    from turn_capture import for_turn
    with for_turn(stream) as views:
        turn_to_interior(run,views)
        return finish_walk(run,views)


def turn_to_interior(run,stream):
    from boarding_navigation import map_bearing, signed_angle
    goal = None
    direction = 1
    turned = False
    pitch_survey = 0
    for _ in range(22):
        _, im = settled_side(run,stream)
        door=doorway(im)
        if door is not None:
            dx,dy=door-[475,215]
            if abs(dx)<80 and abs(dy)<55:
                run.log("TURN","Facing the ship interior doorway; aligning for the walk")
                return
            # The doorway can first appear at the far edge. Continue turning
            # on its measured bearing before handing off to the walking checks.
            try:
                stamp=refreshed(run,stream,im)
            except SceneChanged:
                continue
            yaw=int(np.clip(dx*1.6,-360,360))
            pitch=int(np.clip(dy*1.6,-125,125))
            run.port.pulse("aim",stamp,yaw,pitch)
            if yaw:
                turned=True
                direction=1 if yaw>0 else -1
            run.log("TURN","Turning toward the visible interior doorway")
            run.port.cancel.wait(.35)
            continue

        map_error = map_bearing(im)
        read_heading = getattr(run,"navigation_heading",None)
        current = read_heading() if read_heading else None
        if not isinstance(current,(int,float)):
            current = None
        if not turned and (map_error is None or abs(map_error)<120):
            box=panel(im)
            if box and abs(box[0]-.5)<.065 and open_at_button(im,box):
                # The exit is behind a centered OPEN console. A map symbol on
                # the console side must never turn an about-face into a pitch scan.
                map_error=180
        if goal is None and current is not None and map_error is not None:
            goal = (current + map_error) % 360

        error = map_error
        if current is not None and goal is not None:
            compass_error = signed_angle(goal-current)
            error = compass_error
            run.log("TURN",f"Heading {current:.0f} degrees, interior bearing about {goal:.0f} degrees")
        elif map_error is not None:
            run.log("TURN",f"Minimap shows {abs(map_error):.0f} degrees {'right' if map_error>0 else 'left'} to the interior")

        yaw, pitch = direction*400, 0
        if error is not None:
            if abs(error) < 14:
                if pitch_survey == 3:
                    break
                yaw, pitch = 0, (-135,270,-135)[pitch_survey]
                pitch_survey += 1
            else:
                pitch_survey = 0
                # Near the back of the compass, small bearing changes can flip
                # +179 to -179. Continue the turn already in progress.
                if turned and abs(error)>155:
                    error=direction*abs(error)
                yaw = int(np.clip(8*error,-400,400))
        try:
            stamp = refreshed(run,stream,im)
        except SceneChanged:
            continue
        run.port.pulse("aim",stamp,yaw,pitch)
        if yaw:
            turned=True
            direction=1 if yaw>0 else -1
        run.port.cancel.wait(.35)
    from boarding_recovery import search_nearby
    run.log("RECOVERY","Looking around the upper landing for the interior doorway")
    if not search_nearby(run,stream,lambda frame: doorway(frame) is not None):
        raise Halt("Interior doorway not seen during turn or local search")


def door_features(im,bounds):
    a=cv2.resize(np.asarray(im.convert("L")),(1440,768),interpolation=cv2.INTER_AREA)
    l,t,r,b=bounds
    x,y=int(l*1440),int(t*768)
    crop=a[y:int(b*768),x:int(r*1440)]
    keys,desc=cv2.SIFT_create(nfeatures=5500,contrastThreshold=.018).detectAndCompute(crop,None)
    return np.float32([k.pt for k in keys]).reshape(-1,2)/1.5+np.float32([x,y])/1.5,desc

@lru_cache(1)
def doorway_ref():
    with Image.open(ROOT/"room.jpg") as im:
        points, desc = door_features(im,(.31,.25,.73,.53))
    # Isolate the doorway and jambs. The ladder and wall lettering sit at
    # other depths and move differently as the player turns across the lift.
    jamb = np.all((points > [395,130]) & (points < [555,268]), axis=1)
    return points[jamb], desc[jamb]

def doorway(im):
    points,ref=doorway_ref()
    pts,desc=door_features(im,(.01,.01,.99,.96))
    if desc is None or len(desc)<2:return None
    matches={a.trainIdx:a for a,b in cv2.BFMatcher().knnMatch(ref,desc,k=2) if a.distance<.76*b.distance}
    if len(matches)<16:return None
    source=points[[m.queryIdx for m in matches.values()]]
    target=pts[list(matches)]
    matrix,mask=cv2.findHomography(source,target,cv2.RANSAC,2.7)
    if matrix is None:return None
    support=source[mask.ravel()>0]
    if len(support)<max(16,.55*len(matches)) or np.any(np.ptp(support,axis=0)<[85,45]):
        return None
    if cv2.pointPolygonTest(cv2.convexHull(support),(475,215),False)<0:
        return None
    anchors=np.float32([[[475,215],[420,165],[530,165],[420,250]]])
    center,top_left,top_right,bottom_left=cv2.perspectiveTransform(anchors,matrix)[0]
    right,down=top_right-top_left,bottom_left-top_left
    if not (60<right[0]<225 and 40<down[1]<180 and abs(right[1])<.4*right[0]
            and abs(down[0])<.65*down[1] and 0<center[0]<960 and 0<center[1]<512):
        return None
    return center

@lru_cache(2)
def floor_ref(name):
    with Image.open(ROOT/name) as im:return door_features(im,(.20,.54,.80,.90))

def walking_view(im,name):
    if agrees(im,name):return True
    pos=doorway(im)
    if pos is None or abs(pos[0]-475)>55 or abs(pos[1]-215)>48:
        if not (map_faces_interior(im) and at_cabin_wall(im, name)):return False
    # Register the actual walking surface independently of the doorway and lift post.
    points,ref=floor_ref(name)
    pts,desc=door_features(im,(.05,.46,.95,.98))
    if desc is None or len(desc)<2:return False
    pairs=cv2.BFMatcher().knnMatch(ref,desc,k=2)
    unique={a.trainIdx:a for a,b in pairs if a.distance<.73*b.distance}
    if len(unique)<16:return False
    a=points[[m.queryIdx for m in unique.values()]]
    b=pts[[m.trainIdx for m in unique.values()]]
    h,mask=cv2.findHomography(a,b,cv2.RANSAC,3)
    if h is None:return False
    v=a[mask.ravel()>0]
    if len(v)<16 or np.ptp(v[:,0])<200 or np.ptp(v[:,1])<60:return False
    anchors=np.float32([[[300,340],[660,340],[480,450]]])
    mapped=cv2.perspectiveTransform(anchors,h)[0]
    return bool(np.max(np.abs(mapped-anchors[0]),axis=0)[0]<100 and
                np.max(np.abs(mapped[:,1]-anchors[0,:,1]))<65)

def finish_walk(run,stream):
    from boarding_recovery import search_nearby
    searched=False
    for i in range(12):
        _,im=settled_side(run,stream)
        im.save(run.directory/f"room-align-{i:02}.jpg",quality=90)
        pos=doorway(im)
        if pos is None:
            if i<4:continue
            if searched:raise Halt("Interior doorway not localized")
            searched=True
            run.log("RECOVERY","Looking right, left, up and down for the interior doorway")
            if not search_nearby(run,stream,lambda frame: doorway(frame) is not None):
                raise Halt("Interior doorway not localized")
            continue
        dx,dy=pos-[475,215]
        if abs(dx)<35 and abs(dy)<28 and walking_view(im,"room.jpg"):break
        if abs(dx)<8 and abs(dy)<8:
            if not searched:
                searched=True
                run.log("RECOVERY","Looking around the doorway for the walkway into the ship")
                if search_nearby(run,stream,lambda frame: walking_view(frame,"room.jpg")):
                    continue
            raise Halt("Interior floor not confirmed")
        run.port.pulse("aim",refreshed(run,stream,im),int(np.clip(dx*1.6,-215,215)),int(np.clip(dy*1.6,-110,110)))
        run.port.cancel.wait(.45)
    else:raise Halt("Interior alignment budget reached")
    return walk_interior_steps(run,stream)


def walk_interior_steps(run,stream,*,first_step_verified=False):
    for step in range(int(first_step_verified),2):
        _,before=live(run,stream)
        if not walking_view(before,"room-step.jpg" if step else "room.jpg"):
            raise Halt("Interior walkway changed")
        before.save(run.directory/f"before-interior-step-{step+1}.jpg",quality=90)
        walk(run,refreshed(run,stream,before),.64)
        for _ in range(4):
            _,after=settled_side(run,stream)
            if advanced_inside(before,after):
                break
        else:
            raise Halt("Forward travel inside the ship was not visible")
        after.save(run.directory/f"interior-step-{step+1}.jpg",quality=90)

    _,confirm=settled_side(run,stream)
    confirm.save(run.directory/"interior-confirm.jpg", quality=90)
    if not (inside_view(after) and inside_view(confirm)):
        raise Halt("Walk ended; final ship interior could not be confirmed")
    # The doorway and minimap are already visible from the lift. Confirm
    # the second step's displacement still holds on the final settled view.
    if not advanced_inside(before,confirm):
        raise Halt("Walk ended; the last step into the ship could not be confirmed")
    run.log("COMPLETE","You are inside the ship. AIMate estimates you walked 5 m.")


def resume_first_interior_step(run,stream,previous):
    """Recover a previously dispatched first step only after observing its result."""
    from turn_capture import for_turn
    before=previous/"before-interior-step-1.jpg"
    if (previous/"before-interior-step-2.jpg").is_file() or (previous/"interior-step-1.jpg").is_file():
        return False
    if not before.is_file():
        # Earlier versions retained the settled alignment frame just before W.
        aligned=sorted(previous.glob("room-align-*.jpg"))
        if not aligned:return False
        before=aligned[-1]
    with Image.open(before) as original, for_turn(stream) as views:
        if not walking_view(original,"room.jpg"):return False
        for _ in range(2):
            _,current=settled_side(run,views)
            if not (walking_view(current,"room-step.jpg") and advanced_inside(original,current)):
                return False
        run.log("STAGE","First step inside confirmed; finishing the remaining step")
        walk_interior_steps(run,views,first_step_verified=True)
        return True


def advanced_inside(before,after):
    # Follow the aisle and floor panels between the fixed HUD margins.
    # The right-side MEDICAL BED tooltip alone can yield hundreds of matches.
    aisle = (.16,.45,.80,.88)
    points, desc = door_features(before,aisle)
    fresh, other = door_features(after,aisle)
    if desc is None or other is None or min(len(desc),len(other)) < 2:
        return False
    matcher = cv2.BFMatcher()
    reverse = {m.queryIdx:m.trainIdx for m,n in matcher.knnMatch(other,desc,k=2)
               if m.distance < .77*n.distance}
    matched = {m.trainIdx:m for m,n in matcher.knnMatch(desc,other,k=2)
               if m.distance < .72*n.distance and reverse.get(m.trainIdx)==m.queryIdx}
    if len(matched) < 12:
        return False
    old = points[[m.queryIdx for m in matched.values()]]
    motion = fresh[list(matched)] - old
    # Nearby descriptors on one light or strip of lettering share one vote.
    # Forward travel moves multiple areas on each side outward and downward.
    cells = np.floor(old/30).astype(int)
    occupied = np.unique(cells,axis=0)
    shifts = np.array([np.median(motion[(cells==cell).all(axis=1)],axis=0)
                       for cell in occupied])
    centers = (occupied[:,0]+.5)*30
    for side, sign in ((centers<430,-1), (centers>530,1)):
        visible = shifts[side]
        if len(visible)<6 or np.mean((sign*visible[:,0]>3) & (visible[:,1]>1))<.57:
            return False
    return True


@lru_cache(3)
def cabin_wall_reference(name):
    # Both sides of the bulkhead stay visible when the LOWER DECK door shuts.
    with Image.open(ROOT/name) as ref:
        points, descriptors = door_features(ref, (.15, .15, .91, .55))
    fixed = (points[:, 0] < 360) | (points[:, 0] > 595)
    return points[fixed], descriptors[fixed]


def at_cabin_wall(im, name="room-inside.jpg"):
    points, reference_desc = cabin_wall_reference(name)
    fresh, desc = door_features(im, (.02, .05, .98, .65))
    if desc is None or len(desc) < 2:
        return False
    pairs = {m.trainIdx: m for m, n in cv2.BFMatcher().knnMatch(reference_desc, desc, k=2)
             if m.distance < .72 * n.distance}
    if len(pairs) < 24:
        return False
    old = points[[m.queryIdx for m in pairs.values()]]
    transform, mask = cv2.estimateAffinePartial2D(old, fresh[list(pairs)], method=cv2.RANSAC,
                                                  ransacReprojThreshold=4)
    if transform is None:
        return False
    support = old[mask.ravel() != 0]
    for side in (support[support[:, 0] < 360], support[support[:, 0] > 595]):
        if len(side) < 12 or np.any(np.ptp(side, axis=0) < [60, 22]):
            return False
    center_offset = transform @ [480, 256, 1] - [480, 256]
    return (len(support) > .55 * len(pairs) and .90 < np.linalg.norm(transform[:, 0]) < 1.17
            and abs(transform[1, 0]) < .12 and np.all(np.abs(center_offset) < [55, 48]))


def inside_view(im):
    return (agrees(im, "room-inside.jpg") or
            (map_faces_interior(im) and (doorway(im) is not None or at_cabin_wall(im))))


def complete_route(run,stream,eyes,last,pace,sighting=None):
    if sighting is None:
        run.port.check()
        run.log("STAGE","Locate landing gear on the approach to the lift")
        sighting=approach_leg(run,stream,eyes,last,pace)
    run.port.check()
    run.log("STAGE","Call the personnel lift")
    call_lift(run,stream,eyes,sighting)
    for name,action in [
        ("Enter and approach UP",enter),
        ("Select UP and verify the upper landing",ascent),
        ("Turn around and walk into the ship",interior)]:
        run.port.check()
        run.log("STAGE",name)
        action(run,stream,eyes)

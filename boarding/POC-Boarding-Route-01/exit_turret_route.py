"""Leave the turret with one long Y press and confirm the on-foot controls."""
from functools import lru_cache
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image

from lower_turret_route import connected, save_view
from policy import Halt
from route import live, scene, stationary
from turret_checkpoints import observe, seated_hud


@lru_cache(maxsize=1)
def foot_templates():
    root = Path(__file__).resolve().parent
    with Image.open(root / "on-foot-interact-mode.png") as mode, Image.open(root / "on-foot-pit-menu.png") as menu:
        return np.asarray(mode).copy(), np.asarray(menu).copy()


def on_foot(frame):
    """Match the blue INTERACT MODE and PIT MENU labels together after exit."""
    w, h = frame.size
    if w < 640 or h < 320:
        return False
    left, top = round(.78*w), round(.76*h)
    return on_foot_region(frame.crop((left, top, w, h)), w)


def on_foot_region(region, w):
    """Read the lower-right game HUD at the scale of the full client."""
    width = min(1920, w)
    scale = width / w
    region = region.convert("RGB").resize(
        (round(region.width*scale), round(region.height*scale)), Image.Resampling.BILINEAR)
    rgb = np.asarray(region)
    blue = cv2.subtract(rgb[:, :, 2], rgb[:, :, 0])
    for factor in (1., .9, 1.1):
        size = width/1920*factor
        mode, menu = (cv2.resize(template, None, fx=size, fy=size,
                                 interpolation=cv2.INTER_LINEAR) for template in foot_templates())
        if any(a < b for a,b in zip(blue.shape, mode.shape)):
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(blue, mode, cv2.TM_CCOEFF_NORMED))
        if score < .68:
            continue
        # PIT MENU sits one line below and starts slightly left of INTERACT MODE.
        margin = max(3, round(9*size))
        x0 = max(0, x-round(31*size)-margin)
        y0 = max(0, y+round(30*size)-margin)
        near = blue[y0:y0+menu.shape[0]+2*margin, x0:x0+menu.shape[1]+2*margin]
        if (all(a >= b for a, b in zip(near.shape, menu.shape)) and
                cv2.matchTemplate(near, menu, cv2.TM_CCOEFF_NORMED).max() >= .66):
            return True
    return False


@lru_cache(maxsize=1)
def exit_control_template():
    with Image.open(Path(__file__).with_name("turret-exit-seat-y.png")) as image:
        return np.asarray(image).copy()


def exit_control(frame):
    """The unpowered seat shows EXIT SEAT and a boxed Y before GYRO MODE appears."""
    w, h = frame.size
    if w < 640 or h < 320:
        return False
    width = min(w, 1920)
    scale = width/w
    left, top = round(.78*w), round(.76*h)
    region = frame.crop((left, top, w, h)).resize((round((w-left)*scale), round((h-top)*scale)),
                                                 Image.Resampling.BILINEAR)
    gray = np.asarray(region.convert("L"))
    bright = cv2.subtract(gray, cv2.GaussianBlur(gray, (0, 0), 3*width/1920))
    for factor in (1., .9, 1.1):
        size = width/1920*factor
        ref = cv2.resize(exit_control_template(), None, fx=size, fy=size, interpolation=cv2.INTER_LINEAR)
        if any(a < b for a,b in zip(bright.shape, ref.shape)):
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(bright, ref, cv2.TM_CCOEFF_NORMED))
        if score < .73:
            continue
        patch = bright[y:y+ref.shape[0], x:x+ref.shape[1]]
        glyph = np.s_[round(12*size):round(28*size), round(115*size):round(127*size)]
        if cv2.matchTemplate(patch[glyph], ref[glyph], cv2.TM_CCOEFF_NORMED).item() >= .62:
            return True
    return False


def exit_turret(run, stream):
    run.log("STAGE", "Looking for the turret controls and EXIT SEAT")
    deadline = time.monotonic() + 12
    held = False
    matches = 0
    previous_foot_view = None
    while time.monotonic() < deadline:
        run.port.check()
        stamp, frame = live(run, stream)
        connected(frame)
        if held:
            foot_view = scene(frame) if on_foot(frame) and not exit_control(frame) else None
            if foot_view is None:
                matches = 0
            elif previous_foot_view is not None and stationary(previous_foot_view, foot_view):
                matches += 1
            else:
                matches = 1
            previous_foot_view = foot_view
            if matches >= 3:
                save_view(run, frame, "turret-exited.jpg")
                run.log("COMPLETE", "I am out of the turret, Captain.")
                return
        else:
            powered = seated_hud(frame) is not None
            seated = powered or (exit_control(frame) and any(hit.name == "lower-seated" for hit in observe(frame)))
            matches = matches + 1 if seated else 0
            if matches >= 2:
                # Recheck the prompt just before dispatch. The preceding frame's
                # disconnect and cockpit checks may use up the input time limit.
                stamp, fresh = live(run, stream)
                if not (seated_hud(fresh) if powered else exit_control(fresh)):
                    matches = 0
                    continue
                run.port.pulse("Y", stamp)
                held = True
                matches = 0
                deadline = time.monotonic() + 25
                run.log("STAGE", "Released Y. Checking for the on-foot controls")
        if run.port.cancel.wait(.35):
            raise Halt("Stopped")
    if held:
        raise Halt("Y was released. The on-foot controls could not be confirmed")
    raise Halt("The turret controls and EXIT SEAT were not visible")

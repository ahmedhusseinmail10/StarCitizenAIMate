"""On-foot route from the Perseus cargo room to the lower turret seat."""
import json
import sys
import time
from dataclasses import replace
from functools import partial
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from compass_leg import Halt
from inputs import down
from route import SceneChanged, live, refreshed
from vision import foreground

TRAINING = Path(__file__).resolve().parent.parent / "Perseus-Lower-Turret-Training"
sys.path.insert(0, str(TRAINING))
from turret_checkpoints import nearby_seat_prompt, observe, seat_prompt, seated_hud


def choose(stage, landmarks):
    hits = {item.name: item for item in landmarks}
    if "upper-turret" in hits:
        raise Halt("Upper turret identified. Lower turret boarding stopped.")
    choices = {
        "start": ("lower-turret", "open-passage", "lower-deck", "cargo-room-door"),
        "approach door": ("lower-turret", "open-passage", "lower-deck", "cargo-room-door"),
        "corridor": ("lower-turret", "open-passage"),
        "lower station": ("enter-turret", "turret-seat", "lower-turret", "station-threshold", "open-passage"),
        "entering": ("lower-seated",),
    }
    hit = next((hits[name] for name in choices[stage] if name in hits), None)
    stairs = hits.get("open-passage")
    if hit is not None and hit.name == "lower-turret" and stairs and stairs.reference.startswith("corridor-stair"):
        # The placard identifies the station. Steer through the center of
        # the steps when both are visible, even if the door is at the edge.
        return replace(stairs, name=hit.name)
    return hit


def landmark(stage, frame):
    connected(frame)
    if stage == "entering":
        controls = seated_hud(frame)
        if controls is not None:
            return controls
    hit = choose(stage, observe(frame))
    if stage == "lower station" and (hit is None or hit.name != "enter-turret"):
        # At arm's length the chair can extend beyond the frame. The complete
        # world prompt over the reticle is still usable at the verified station.
        prompt = nearby_seat_prompt(frame)
        if prompt is not None:
            return prompt
    if hit is not None or stage not in ("start","approach door"):
        return hit
    from cargo_door import cargo_door
    return cargo_door(frame)


def connected(frame):
    from cargo_door import network_error_code
    code = network_error_code(frame)
    if code == "30028":
        raise Halt("Star Citizen disconnected for inactivity. Reconnect before boarding the lower turret.")
    if code:
        raise Halt(f"Star Citizen network error {code}. Reconnect before boarding the turret.")
    return True


def prompt_image(frame):
    width = min(1600, frame.width)
    return np.asarray(frame.convert("L").resize(
        (width, round(width * frame.height / frame.width)), Image.Resampling.BILINEAR))


def prompt_unchanged(before, after, hit, *, station_prompt=None):
    # Verify the world-space action text again on the actual dispatch frame.
    connected(after)
    if before.size != after.size:
        return False
    current = station_prompt(after) if station_prompt is not None else None
    if current is None:
        current = seat_prompt(prompt_image(after),hit)
    if current is None:
        current = nearby_seat_prompt(after)
    return current is not None and abs(current.x-hit.x)<.015 and abs(current.y-hit.y)<.022


def same_waiting_prompt(before, after, hit, *, station_prompt=None):
    if before.size != after.size:
        return False
    # An ignored tap leaves the cabin still. As soon as the player starts
    # moving into the seat, stop retrying even if the text briefly persists.
    def scene(image):
        return np.asarray(image.convert("L").resize((160, 90), Image.Resampling.BILINEAR))[10:80, 32:129]
    a, b = scene(before), scene(after)
    return (a.std() > 8 and b.std() > 8 and
            np.corrcoef(a.ravel(), b.ravel())[0, 1] > .95 and
            prompt_unchanged(before, after, hit, station_prompt=station_prompt))


def save_view(run, frame, name):
    if isinstance(run.directory, Path):
        frame.convert("RGB").save(run.directory / name, quality=91)


def matching_minimap(previous, current):
    # Compare the blue map interior, excluding its border and the scene behind it.
    def blue_map(image):
        w, h = image.size
        rect = (round(.03*w), round(.045*h), round(.153*w), round(.247*h))
        rgb = image.crop(rect).convert("RGB").resize((150, 125), Image.Resampling.BILINEAR)
        red, green, blue = np.asarray(rgb, dtype=np.float32).transpose(2, 0, 1)
        return np.maximum(blue-red-35, 0) * (green-red > 18)
    a, b = blue_map(previous), blue_map(current)
    return (a.std() > 12 and b.std() > 12 and
            np.corrcoef(a.ravel(), b.ravel())[0, 1] > .88)


def same_station_after_stop(previous, hwnd, frame, *, upper_sign=None):
    """Match the stopped view to a recent attempt at the same signed station."""
    station = "upper" if upper_sign else "lower"
    number = "01 UPPER" if upper_sign else "02 LOWER"
    stopped_view = "upper-turret-landmark-lost.jpg" if upper_sign else "turret-landmark-lost.jpg"
    try:
        records = [json.loads(line) for line in (previous / "attempts.jsonl").read_text().splitlines()]
        starts = [r["detail"] for r in records if r["event"] == "START"]
        if not (len(starts) == 1 and starts[0].startswith(f"game={hwnd},") and records[-1]["event"] == "END"
                and any(r["event"] == "STAGE" and r["detail"].startswith(f"TURRET {number} confirmed") for r in records)
                and any(r["event"] == "HALTED" and f"Lost the visual landmark during {station} station" in r["detail"] for r in records)):
            return False
        with Image.open(previous / stopped_view) as reference:
            def reduced(image):
                return np.asarray(image.convert("L").resize((320, 180), Image.Resampling.BILINEAR))
            previous_scene = reduced(reference)
            prior = previous_scene[30:150, 65:255]
            current = reduced(frame)
            window = current[22:158, 53:267]
            if prior.std() < 10 or window.std() < 10:
                return False
            # Head sway shifted the stopped chair and cabin several pixels on
            # retry. Locate the entire prior center region within a small window.
            scores = cv2.matchTemplate(window, prior, cv2.TM_CCOEFF_NORMED)
            _, score, _, (left, top) = cv2.minMaxLoc(scores)
            if score <= .94:
                return False
            age = time.time() - records[-1]["at"]
            if age < 0:
                return False
            if upper_sign:
                if age > 600:
                    return False
                # Both turrets use the same seat. Confirm the outer cabin on
                # both sides of the stopped seat at the same head-sway offset.
                dx, dy = left - 12, top - 8
                for x in (20, 232):
                    old = previous_scene[25:155, x:x+68]
                    new = current[25+dy:155+dy, x+dx:x+68+dx]
                    if old.std() < 9 or cv2.matchTemplate(new, old, cv2.TM_CCOEFF_NORMED).item() < .90:
                        return False
                with Image.open(previous / "turret-01-sign.jpg") as door:
                    return upper_sign(door)
            if age < 600 and scores[8, 12] > .94:
                return True
            hits = observe(frame)
            names = {hit.name for hit in hits}
            if "upper-turret" in names:
                return False
            # The map can be hidden on the stairs. Recover the signed stop
            # only when the cabin on both sides also matches at the same shift.
            if age < 3600 and any(h.reference.startswith("corridor-stair") for h in hits):
                dx, dy = left - 12, top - 8
                for x in (25, 258):
                    old = previous_scene[42:136, x:x+37]
                    new = current[42+dy:136+dy, x+dx:x+37+dx]
                    if old.std() < 9 or cv2.matchTemplate(new, old, cv2.TM_CCOEFF_NORMED).item() < .90:
                        return False
                return True
            # At the chair use the map and a fresh seat or entry prompt.
            return matching_minimap(reference, frame) and (
                "turret-seat" in names or nearby_seat_prompt(frame) is not None)
    except (ValueError, OSError, IndexError, KeyError, TypeError):
        return False


def interrupted_entry(previous, hwnd):
    try:
        records = [json.loads(line) for line in (previous / "attempts.jsonl").read_text().splitlines()]
        starts = [r for r in records if r["event"] == "START"]
        if (len(starts) != 1 or not starts[0]["detail"].startswith(f"game={hwnd},")
                or records[-1]["event"] != "END"):
            return False
        signed = False
        entry_time = None
        for record in records[records.index(starts[0])+1:]:
            event, detail = record["event"], record["detail"]
            if event == "COMPLETE":
                return False
            if event == "STAGE" and detail.startswith("TURRET 02 LOWER confirmed"):
                signed = True
            elif signed and event == "STAGE" and detail in (
                    "Sent F. Checking the view from the lower turret seat",
                    "Sent F once. Checking the view from the lower turret seat"):
                entry_time = record["at"]
            elif event == "HALTED" and entry_time is not None and 0 <= time.time()-entry_time <= 3600:
                if not any(cue in detail.lower() for cue in ("focus", "eligible", "seat entry could not be verified")):
                    return False
                with Image.open(previous / "turret-enter-prompt.jpg") as prompt:
                    return nearby_seat_prompt(prompt) is not None
    except (ValueError, OSError, KeyError, IndexError, TypeError):
        pass
    return False


def verify_arrival(run, stream, entry_prompt=None, *, station="lower", seated=None, station_prompt=None,
                   waiting_target=None, prepare_retry=None):
    if seated is None:
        seated = lambda frame: landmark("entering", frame)
    waiting_prompt = waiting_target or (partial(same_waiting_prompt, station_prompt=station_prompt)
                                        if station_prompt is not None else same_waiting_prompt)
    taps = 1
    next_tap = time.monotonic() + 1.5
    deadline = time.monotonic() + 35
    can_wait_for_focus = True
    while time.monotonic() < deadline:
        try:
            run.port.check()
            _, before = live(run, stream)
            first = seated(before)
            if first is not None:
                entry_prompt = None
                _, frame = live(run, stream)
                if seated(frame) is not None:
                    save_view(run, frame, "turret-seated.jpg")
                    run.log("COMPLETE", f"I have boarded the {station} turret, Captain.")
                    return
            elif entry_prompt is not None:
                pressed_view, pressed_hit = entry_prompt
                if not waiting_prompt(pressed_view, before, pressed_hit):
                    entry_prompt = None
                elif time.monotonic() >= next_tap:
                    try:
                        if prepare_retry is not None:
                            entry_prompt = prepare_retry(run, stream, before, pressed_hit)
                            if entry_prompt is None:
                                continue
                            pressed_view, pressed_hit = entry_prompt
                            before = pressed_view
                        stamp = refreshed(run, stream, before, check_frame=lambda fresh:
                                          waiting_prompt(pressed_view, fresh, pressed_hit))
                    except SceneChanged:
                        entry_prompt = None
                    else:
                        run.port.pulse("F", stamp)
                        taps += 1
                        next_tap = time.monotonic() + 1.5
                        run.log("STAGE", f"Entry target still visible on the stationary chair. Sent F ({taps}/3)")
                        if taps == 3:
                            entry_prompt = None
        except (Halt, RuntimeError):
            if (not can_wait_for_focus or run.port.cancel.is_set() or down(0x13)
                    or run.retired.value or foreground() == run.source.hwnd):
                raise
            # F is already released. If focus briefly leaves during the seat
            # animation, only observation may resume once the game returns.
            entry_prompt = None
            can_wait_for_focus = False
            run.log("WAIT", f"Return to Star Citizen to verify the {station} turret seat")
            until = time.monotonic() + 45
            while foreground() != run.source.hwnd:
                if run.port.cancel.wait(.15) or down(0x13) or run.retired.value:
                    raise Halt("Stopped or game window closed while waiting for the seat view")
                if time.monotonic() >= until:
                    raise Halt(f"Game focus did not return to verify {station} turret seat entry")
            deadline = time.monotonic() + 35
            continue
        if run.port.cancel.wait(.28):
            raise Halt("Stopped")
    raise Halt(f"{station.capitalize()} turret seat entry could not be verified after {taps} F press(es)")


def navigate(run, stream):
    stage = "start"
    misses = 0
    stationary_steps = 0
    last_step = None
    lower_confirmed_at = None
    previous = getattr(run, "lower_station_resume", None)
    if isinstance(previous, Path):
        if interrupted_entry(previous, run.source.hwnd):
            run.log("STAGE", "Checking the lower turret seat after the previous entry")
            return verify_arrival(run, stream)
        _, current = live(run, stream)
        connected(current)
        if same_station_after_stop(previous, run.source.hwnd, current):
            stage = "lower station"
            lower_confirmed_at = time.monotonic()
            run.log("STAGE", "TURRET 02 LOWER confirmed from the preceding attempt and matching live view")
    if stage == "start":
        run.log("STAGE", "Face the LOWER DECK door from the boarding endpoint")
    for _ in range(110):
        run.port.check()
        _, before = live(run, stream)
        first = landmark(stage, before)
        if first is None:
            misses += 1
            # The closed door markings disappear while the panels slide.
            # Wait in place for the newly exposed corridor or seat.
            waiting_for_door = stage in ("approach door","lower station") and last_step is not None
            if misses >= (14 if waiting_for_door else 7):
                save_view(run,before,"turret-landmark-lost.jpg")
                raise Halt(f"Lost the visual landmark during {stage}")
            if run.port.cancel.wait(.28):
                raise Halt("Stopped")
            continue
        _, frame = live(run, stream)
        hit = landmark(stage, frame)
        if (hit is None or hit.name != first.name or abs(hit.x-first.x) > .04
                or abs(hit.y-first.y) > .05):
            continue
        misses = 0
        if hit.name == "lower-turret":
            lower_confirmed_at = time.monotonic()
        if stage in ("start", "approach door") and hit.name == "open-passage":
            stage = "corridor"
            run.log("STAGE", "Follow the corridor toward the red stairs")
        elif stage in ("start", "approach door", "corridor") and hit.name == "lower-turret":
            stage = "lower station"
            save_view(run,frame,"turret-02-sign.jpg")
            run.log("STAGE", "TURRET 02 LOWER confirmed. Approach its automatic door")
        elif stage == "start":
            stage = "approach door"
            run.log("STAGE", "Approach the automatic LOWER DECK door")
        if stage == "lower station" and time.monotonic()-lower_confirmed_at>60:
            raise Halt("The lower station identification expired before seat entry")
        if hit.name == "enter-turret":
            # Both turret seats expose the same prompt. The lower-door stage
            # above has already identified this station by its numbered sign.
            try:
                stamp = refreshed(run, stream, frame, check_frame=lambda fresh: prompt_unchanged(frame, fresh, hit))
            except SceneChanged:
                continue
            run.port.pulse("F", stamp)
            save_view(run,frame,"turret-enter-prompt.jpg")
            run.log("STAGE", "Sent F. Checking the view from the lower turret seat")
            return verify_arrival(run, stream, (frame, hit))

        # The route is straight through both doors. Recenter on the next
        # visible doorway, stair or seat before each short forward hold.
        dx = hit.x-.5
        dy = hit.y-.50
        close_chair = hit.name == "turret-seat" and hit.reference in ("chair-near-frontal", "chair-high-back")
        if close_chair:
            # The controls need the reticle over the chair. At this distance
            # pitch toward the seat before another step can carry it below view.
            pitch_error = dy
        elif hit.name == "turret-seat":
            # A centered chair is walkable while the seatback is still above
            # or below the reticle. Aim down once the chair fills the view.
            pitch_error = dy if hit.y < .30 or hit.y > .70 else 0.
        elif hit.reference.startswith("corridor-stair"):
            # Follow the middle of the treads horizontally. Chasing a low
            # tread with the camera drops the door and chair out of view.
            pitch_error = 0.
        else:
            # The recorded signs are naturally overhead while climbing. Keep
            # them visible without continually pitching toward the door label.
            pitch_error = hit.y-.30 if hit.y<.15 else hit.y-.63 if hit.y>.78 else 0.
        try:
            stamp = refreshed(run, stream, frame, check_frame=connected)
        except SceneChanged:
            continue
        if abs(dx) > .045 or abs(pitch_error) > .06:
            yaw = round(np.clip(dx*1450, -200, 200)) if abs(dx) > .025 else 0
            pitch = round(np.clip(pitch_error*870, -130, 130))
            run.port.pulse("aim", stamp, yaw, pitch)
        else:
            if last_step and last_step[0] == hit.reference:
                if hit.apparent_scale < last_step[1]*1.012:
                    stationary_steps += 1
                else:
                    stationary_steps = 0
            else:
                stationary_steps = 0
            if stationary_steps >= 3:
                save_view(run,frame,"turret-forward-halt.jpg")
                raise Halt("Forward progress toward the turret landmark was not visible")
            last_step = (hit.reference, hit.apparent_scale)
            near_door = stage == "lower station" and hit.name in ("lower-turret", "station-threshold", "open-passage")
            run.port.walk_seconds = .23 if close_chair or near_door else .42
            run.port.pulse("W", stamp)
            if not run.port.last_pulse[1]:
                raise Halt("Forward movement was not confirmed")
            run.log("W",f"{run.port.last_pulse[0]} ms toward {hit.name}")
        if run.port.cancel.wait(.25):
            raise Halt("Stopped")
    raise Halt("Lower turret route observation limit reached")

"""Extra foreground inputs used only by the manual Board Ship route."""
import ctypes
from ctypes import wintypes
import time

from inputs import Input, Key, Mouse, Port, down, emit, send, u
from policy import Halt


SPEED_NOTCHES = 24
WHEEL_DELTA = 120
ADJUST_SECONDS = .14
ADJUST_SCANS = {"A": 0x1E, "D": 0x20, "S": 0x1F}


def boarding_event(name, pressed=True, dx=0, dy=0):
    if name not in ADJUST_SCANS and name not in ("wheel-up", "F12", "Y"):
        return emit(name, pressed, dx, dy)
    event = Input()
    if name == "wheel-up":
        event.data.mouse = Mouse(0, 0, WHEEL_DELTA, 0x0800, 0, 0)
    else:
        event.kind = 1
        scan = 0x15 if name == "Y" else ADJUST_SCANS.get(name,0x58)
        event.data.key = Key(0, scan, 0x0008 if pressed else 0x000A, 0, 0)
    if send(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
        raise OSError(f"Windows did not accept {name}")


def pointer_over_game(hwnd):
    point = wintypes.POINT()
    if not u.GetCursorPos(ctypes.byref(point)):
        return False
    window_at = u.WindowFromPoint
    window_at.argtypes = [wintypes.POINT]
    window_at.restype = wintypes.HWND
    target = window_at(point)
    return target == hwnd or bool(target and u.IsChild(wintypes.HWND(hwnd), wintypes.HWND(target)))


class BoardingPort(Port):
    supports_boarding_adjustments = True

    def __init__(self, guard, hwnd, send_event=boarding_event):
        super().__init__(guard, send_event)
        self.hwnd = hwnd

    def pulse(self, name, stamp, dx=0, dy=0):
        adjustment = name in ADJUST_SCANS
        if not adjustment and name not in ("wheel-up", "F12"):
            return super().pulse(name, stamp, dx, dy)
        with self.lock:
            self.check()
            if not 0 <= time.monotonic() - stamp < .35:
                raise Halt("Observation expired before boarding input")
            if name == "wheel-up":
                if not pointer_over_game(self.hwnd):
                    raise Halt("Point the mouse inside the game before setting walking speed")
                self.send_event(name)
                return
            if adjustment:
                if self.walk_interrupt is not None and self.walk_interrupt.is_set():
                    raise Halt("Movement was interrupted")
                if self.owned or any(down(ord(key)) for key in "WASDF"):
                    raise Halt("Another movement or interaction key is already held")
            elif down(0x7B):
                raise Halt("F12 is already held")
            self.owned.add(name)
            try:
                self.send_event(name, True)
            except BaseException:
                self.release()
                raise
        try:
            until = time.monotonic() + (ADJUST_SECONDS if adjustment else .065)
            while time.monotonic() < until:
                self.check()
                if adjustment and self.walk_interrupt is not None and self.walk_interrupt.is_set():
                    break
                self.cancel.wait(.005)
        finally:
            self.release()


class TurretPort(BoardingPort):
    def pulse(self, name, stamp, dx=0, dy=0):
        if name not in ("aim","W","A","S","D","F"):
            raise Halt("Unsupported turret navigation input")
        return super().pulse(name, stamp, dx, dy)


# Keep the name used by existing lower-turret tools.
LowerTurretPort = TurretPort


class ExitTurretPort(BoardingPort):
    hold_seconds = 1.5

    def pulse(self, name, stamp, dx=0, dy=0):
        if name != "Y":
            raise Halt("Exit Turret only supports holding Y")
        with self.lock:
            self.check()
            if not 0 <= time.monotonic() - stamp < .35:
                raise Halt("The turret view expired before exit")
            if self.owned or down(ord("Y")):
                raise Halt("Y is already held")
            self.owned.add("Y")
            try:
                self.send_event("Y", True)
            except BaseException:
                self.release()
                raise
        try:
            until = time.monotonic() + self.hold_seconds
            while time.monotonic() < until:
                self.check()
                self.cancel.wait(.01)
        finally:
            self.release()


class StartingSpeed:
    def __init__(self):
        self.remaining = SPEED_NOTCHES
        self.misses = 0

    def apply(self, run, stream, image):
        from route import SceneChanged, refreshed

        # Keep any detents already sent if a new standing view has to be acquired.
        stamp = None
        while self.remaining:
            if stamp is None or time.monotonic() - stamp >= .18:
                try:
                    stamp = refreshed(run, stream, image)
                except SceneChanged:
                    self.misses += 1
                    if self.misses >= 4:
                        raise Halt("The hangar view kept changing while setting walking speed")
                    run.log("WAIT","Rechecking the hangar view before the next speed adjustment")
                    return
            run.port.pulse("wheel-up", stamp)
            self.remaining -= 1
            self.misses = 0
            if self.remaining and run.port.cancel.wait(.035):
                raise Halt("Stopped while setting walking speed")
        run.log("SPEED", f"Sent {SPEED_NOTCHES} wheel-up notches for maximum walking speed")

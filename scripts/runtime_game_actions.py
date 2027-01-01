"""Opt-in Windows game actions. Training captures and idle nudges require explicit requests."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import PureWindowsPath
import time

from prompt_events import PromptEvents


class FocusChanged(OSError):
    """A focus guard rejected the target before input was inserted."""


class StaleFrame(ValueError):
    pass


class GameActions:
    """Single UI-thread controller. Polling only while the user has armed a feature."""
    interval = 60
    party_request_seconds = 5
    labels = ("party_invitation", "shared_mission", "other_notification", "no_prompt", "uncertain")

    def __init__(self, port, clock=time.perf_counter):
        self.port, self.clock = port, clock
        self.keys = None
        self.last_capture = "No samples this run"
        self.log_error = ""
        self.detector = getattr(port, "detector", None)
        self.events = PromptEvents()
        self.stop()

    def record(self, message):
        writer = getattr(self.port, "record_training", None)
        if writer:
            try:
                writer(message)
            except OSError as exc:
                self.log_error = f"Local log unavailable · {exc}"

    def trace(self, event, **fields):
        writer = getattr(self.port, "action_log", None)
        if writer:
            try:
                writer(event, **fields)
            except OSError:
                self.log_error = "Local action diagnostics unavailable"

    def stop(self, reason="manual_stop"):
        if getattr(self, "auto", None):
            self.trace("stop", reason=reason, enabled=sorted(self.auto))
        if getattr(self, "capture_label", None):
            self.record("Training stopped · stop or Esc")
        if self.keys:
            self.keys.close()
            self.keys = None
        self.auto = set()
        self.party_events = self.party_deadline = self.party_game = None
        self.party_dispatched = False
        self.party_command_status = "Ready" if self.detector is not None else "Party OCR unavailable"
        self.events.reset_continuity()
        self.next_frame = 0
        self.auto_game = None
        self.auto_client_size = None
        self.auto_status = "Off" if self.detector else getattr(self.port, "detector_status", "Windows OCR unavailable")
        self.activity = False
        self.game = self.due = self.capture_label = self.invite_game = None
        self.direction = 1
        self.f8_released = False
        self.one_shot = False
        self.capture_due = None
        self.activity_status = "Off"
        self.party_status = "Training off"
        self.close_mission_reader()

    def close_mission_reader(self):
        close_reader = getattr(self.detector, "close", None)
        if close_reader:
            try:
                close_reader()
            except OSError:
                self.log_error = "English OCR helper cleanup could not be confirmed"

    def display_state(self):
        return (self.activity, self.activity_status, self.capture_label, self.party_status,
                self.last_capture, self.log_error, frozenset(self.auto), self.auto_status,
                self.party_pending, self.party_command_status)

    @property
    def party_pending(self):
        return self.party_events is not None

    @property
    def selected_prompts(self):
        return self.auto | {"party_invitation"} if self.party_pending else self.auto

    @property
    def running(self):
        return bool(self.auto or self.party_pending or self.activity or self.capture_label is not None)

    def keyboard(self):
        if self.running and self.keys is None and hasattr(self.port, "listen"):
            try:
                self.keys = self.port.listen()
            except OSError as exc:
                self.stop("keyboard_listener_failed")
                self.last_capture = self.activity_status = self.auto_status = str(exc)
                self.party_command_status = str(exc)
        elif not self.running and self.keys:
            self.keys.close()
            self.keys = None

    def request_party_invitation(self):
        if self.party_pending or self.detector is None or self.capture_label is not None:
            return
        self.party_events = PromptEvents()
        self.party_dispatched = False
        self.party_deadline = self.clock() + self.party_request_seconds
        self.party_game = None
        self.party_command_status = "Looking for a party invitation · focus the game"
        if not self.auto:
            self.auto_game = self.wait_reason = None
        self.next_frame = 0
        self.keyboard()
        if self.party_pending:
            try:
                # A spoken command can arrive with the game already focused.
                # Play can start from the app and acquire the game on a later tick.
                self.party_game = self.port.foreground()
            except (OSError, ValueError) as exc:
                self.finish_party_request(str(exc))

    def cancel_party_invitation(self):
        if self.party_pending:
            self.finish_party_request("Cancelled")

    def finish_party_request(self, status):
        self.party_events = self.party_deadline = self.party_game = None
        self.party_command_status = status
        if not self.auto:
            self.auto_game = self.wait_reason = None
            self.auto_status = "Off"
        self.keyboard()

    def expire_party_request(self, now):
        if self.party_pending and now >= self.party_deadline:
            self.finish_party_request("Timed out · no party input sent")

    def toggle_auto(self, label):
        if label != "shared_mission" or self.detector is None or self.capture_label:
            return
        self.auto.symmetric_difference_update({label})
        if label not in self.auto:
            self.close_mission_reader()
        self.events.reset_continuity()
        self.next_frame = 0
        self.trace("feature", feature=label, on=label in self.auto, enabled=sorted(self.auto),
                   state="waiting_for_game" if self.auto else "off")
        self.auto_game = None
        self.wait_reason = None
        self.auto_status = "Waiting for game" if self.auto else "Off"
        self.keyboard()

    def pause_auto(self, focus):
        self.events.reset_continuity()
        self.next_frame = 0
        self.auto_game = None
        self.wait_reason = focus
        self.auto_status = "Paused · waiting for game focus"
        self.trace("focus_pause", reason="qualifying_focus_lost",
                   focus=focus, stage=self.stage, enabled=sorted(self.auto))
        self.keyboard()

    def poll_auto(self, target, now):
        if self.auto_game and target != self.auto_game:
            self.pause_auto(self.focus_code(target))
            return
        if not target:
            reason = self.focus_code(target)
            if reason != self.wait_reason:
                self.trace("waiting_for_game", focus=reason)
                self.wait_reason = reason
            return
        if now < self.next_frame:
            return
        if self.auto_game is None:
            self.auto_status = "Watching for selected prompts" if self.events.ready else "Waiting for clear HUD"
            self.trace("focus_acquired", state="watching" if self.events.ready else "waiting_for_clear")
        self.auto_game = target
        self.next_frame = now + .20
        self.stage = "capture"
        party_request = self.party_events
        from prompt_ocr import LivePromptOCR, WindowsPromptOCR
        use_mission_region = isinstance(self.detector, LivePromptOCR) and "shared_mission" in self.auto
        grab = self.port.grab_mission if use_mission_region else self.port.grab
        with grab(target) as frame:
            captured = self.clock()
            acquired = frame.info.get("capture_started", now)
            if not now <= acquired <= captured:
                raise ValueError("Invalid capture timestamp")
            if self.port.foreground() != target:
                raise FocusChanged("Game focus changed during capture")
            self.stage = "ocr"
            client_size = frame.info.get("mission_client_size", frame.size)
            if client_size != self.auto_client_size:
                self.events.reset_continuity()
                if self.party_pending:
                    self.party_events.reset_continuity()
                self.auto_client_size = client_size
            if isinstance(self.detector, LivePromptOCR):
                label = self.detector.classify_enabled(frame, self.selected_prompts, not self.events.ready,
                                                       mission_cleared=self.events.mission_cleared)
            else:
                label = self.detector.classify(frame)
            if label not in self.labels:
                raise ValueError("Unknown OCR classification")
        finished = self.clock()
        self.expire_party_request(finished)
        if not self.selected_prompts:
            return
        timing = dict(capture_ms=round((captured-now)*1000), ocr_ms=round((finished-captured)*1000))
        # Only the built-in OCR reader supplies fixed diagnostic codes.
        if isinstance(self.detector, WindowsPromptOCR):
            timing["ocr_reason"] = self.detector.last_reason
        timing["age_ms"] = round((finished-acquired)*1000)
        if self.port.foreground() != target:
            self.trace("observation", label=label, state="focus_lost", **timing)
            raise FocusChanged("Game focus changed during OCR")
        if finished - acquired > .5:
            self.events.reset_continuity()
            if self.party_pending:
                self.party_events.reset_continuity()
            self.next_frame = 0
            self.trace("observation", label=label, state="stale_frame", ready=self.events.ready, **timing)
            self.auto_status = "Waiting for a fresh frame"
            return
        gap = self.events.gap_at(acquired)
        exact_title = isinstance(self.detector, LivePromptOCR) and self.detector.last_reason in (
            "mission_title", "mission_title_retry", "mission_title_slot")
        decision = self.events.observe(label, acquired, exact_mission_title=exact_title)
        if label == "party_invitation":
            # A fresh command must collect its own confirmation, even if the
            # mission monitor saw this banner before the command arrived.
            decision = None
        if (party_request is not None and party_request is self.party_events and
                party_request.observe(label, acquired) == "party_invitation"):
            decision = "party_invitation"
        timing["gap_reset"] = gap
        if decision in self.selected_prompts:
            state = "selected_prompt"
        elif decision:
            state = "feature_off"
        elif label == "uncertain":
            state = "uncertain"
        elif self.events.mission_cleared and not self.events.ready:
            state = "ready_for_next_mission"
        else:
            state = "armed" if self.events.ready else "waiting_for_clear_or_confirmation"
        self.trace("observation", label=label, state=state, ready=self.events.ready, **timing)
        if decision in self.selected_prompts:
            self.stage = "dispatch"
            self.dispatch_feature = decision

            def check_fresh():
                at = self.clock()
                if (decision not in self.selected_prompts or at - acquired > .5 or
                        (decision == "party_invitation" and
                         (self.party_events is not party_request or at >= self.party_deadline))):
                    raise StaleFrame()

            if self.port.held(27) or (self.keys and self.keys.escape):
                raise OSError("Stopped by Esc")
            if self.port.foreground() != target:
                raise FocusChanged("Input withheld · focus changed")
            try:
                check_fresh()
                self.port.accept(target, self.keys, check_fresh)
            except StaleFrame:
                self.expire_party_request(self.clock())
                self.events.reset_continuity()
                if self.party_pending:
                    self.party_events.reset_continuity()
                self.trace("dispatch", feature=decision, result="withheld_stale")
                self.auto_status = "Waiting for a fresh frame"
                return
            self.events.mark_dispatched(decision if exact_title else None)
            self.trace("dispatch", feature=decision, result="os_inserted_down_up")
            self.auto_status = f"[ dispatched for {decision} · waiting for clear HUD"
            if decision == "party_invitation":
                self.party_dispatched = True
                self.finish_party_request("Sent [ for one party invitation")
        elif self.events.ready:
            self.auto_status = "Watching for selected prompts"
        elif self.events.mission_cleared:
            self.auto_status = "Ready for next shared mission"
        else:
            self.auto_status = "Waiting for clear HUD"

    def focus_code(self, target):
        if target:
            if self.auto_game and target[:4] == self.auto_game[:4]:
                return "foreground_changed"
            return "different_game_instance"
        reason = getattr(self.port, "focus_reason", "")
        if "identity" in reason:
            return "foreground_identity"
        return {
            "game hidden or minimized": "hidden",
            "game GUI thread state unavailable": "gui_state_unavailable",
            "game window lacks active or keyboard focus": "keyboard_focus",
            "game menu, move/resize, mouse capture or caret active": "menu_or_controls",
            "qualified": "foreground_changed",
            "foreground changed during check": "foreground_changed",
        }.get(reason, "unqualified")

    def keep_active(self, enabled):
        self.activity = enabled
        self.game = self.due = None
        self.activity_status = "Waiting for game" if enabled else "Off"
        self.keyboard()

    def train_party(self, label, *, one_shot=False):
        if self.capture_label is not None:
            self.finish_capture("Training stopped")
            return
        if label not in self.labels:
            raise ValueError("Unknown training label")
        self.cancel_party_invitation()
        self.auto.clear()
        self.close_mission_reader()
        self.auto_status = "Off · training" if self.detector else getattr(self.port, "detector_status", "Windows OCR unavailable")
        self.capture_label = label
        self.one_shot = one_shot
        self.capture_due = None
        self.edges_seen = self.capture_attempts = 0
        self.keyboard()
        if self.capture_label is None:
            return
        if self.keys:
            self.keys.set_training(not one_shot)
        mode = "one sample after 1 second" if one_shot else "tap F8"
        self.party_status = f"Training armed · focus game · {mode}"
        self.record(f"Training armed · {label} · {mode}")

    def finish_capture(self, message):
        self.capture_label = self.invite_game = None
        self.f8_released = False
        self.one_shot = False
        self.capture_due = None
        self.party_status = message
        self.record(f"{message} · F8 edges {self.edges_seen} · capture attempts {self.capture_attempts}")
        if self.keys:
            self.keys.set_training(False)
        self.keyboard()

    def poll_capture(self, target, presses):
        for hwnd, stamp, source in presses:
            self.edges_seen += 1
            self.record(f"F8 observed · {source} · hwnd={hwnd} · age={self.clock()-stamp:.3f}s")
        if any(not target or hwnd != target[0] for hwnd, _, _ in presses):
            self.last_capture = "F8 ignored · game was not the qualifying foreground window"
            self.record(self.last_capture)
        if self.invite_game and self.invite_game != target:
            reason = "different game instance" if target else getattr(self.port, "focus_reason", "game unavailable")
            self.finish_capture(f"Training stopped · game focus changed · {reason}")
        elif target:
            if self.invite_game is None:
                self.party_status = "Game focused · waiting 1 second" if self.one_shot else "Game focused · tap F8 for sample"
                self.record(f"{self.party_status} · hwnd={target[0]}")
                if self.one_shot:
                    self.capture_due = self.clock() + 1
            self.invite_game = target
            if self.one_shot:
                if self.clock() >= self.capture_due and self.save_sample(target):
                    self.finish_capture("One sample saved · training off")
                return
            if self.keys:
                for hwnd, stamp, _ in presses:
                    if hwnd == target[0]:
                        if not 0 <= self.clock() - stamp <= .75:
                            self.last_capture = "F8 arrived too late · tap again"
                            self.record(self.last_capture)
                        elif not self.save_sample(target):
                            break
                return
            if not self.port.held(0x77):
                self.f8_released = True
            elif self.f8_released:
                self.f8_released = False
                self.save_sample(target)

    def save_sample(self, target):
        self.capture_attempts += 1
        backend = getattr(self.port, "training_backend", "test port")
        self.record(f"Capture starting · {self.capture_label} · hwnd={target[0]} · {backend}")
        try:
            path = self.port.capture_example(target, self.capture_label)
            self.last_capture = f"Saved {path}" if path else "Sample saved locally"
            self.party_status = "Sample saved · F8 for another"
            self.record(self.last_capture)
            return True
        except (OSError, ValueError) as exc:
            self.last_capture = f"Capture failed · {exc}"
            self.finish_capture(self.last_capture)
            return False

    def tick(self):
        if not self.running:
            return
        self.stage = "keyboard_or_focus"
        try:
            target = self.port.foreground()
            if self.keys and self.capture_label and not self.one_shot:
                self.keys.sample_f8(target[0] if target else None, self.port.held, self.clock)
            escape, presses = self.keys.take() if self.keys else (False, [])
            if escape or self.port.held(0x1b):
                if self.capture_label and presses:
                    self.record(f"Esc preempted {len(presses)} queued F8 edge(s)")
                self.stop("escape")
                return
            now = self.clock()
            if self.capture_label is not None:
                self.poll_capture(target, presses)
            self.expire_party_request(now)
            if self.party_pending:
                if self.party_game is not None and self.party_game != target:
                    self.finish_party_request("Cancelled · game focus changed")
                else:
                    self.party_game = target
            if self.selected_prompts:
                try:
                    self.poll_auto(target, now)
                except FocusChanged:
                    if self.port.held(27) or (self.keys and self.keys.escape):
                        self.stop("escape")
                        return
                    if self.party_pending:
                        self.finish_party_request("Cancelled · game focus changed")
                    self.pause_auto(self.focus_code(None))
                    self.game = self.due = None
                    return
            if self.activity:
                if not target:
                    self.game = self.due = None
                    self.activity_status = "Paused · game unfocused"
                elif target != self.game:
                    self.game, self.due = target, now+self.interval
                    self.activity_status = "On · waiting for idle"
                elif now >= self.due and self.port.idle_ms() >= self.interval*1000:
                    try:
                        self.port.move(target,self.direction)
                    except (OSError,ValueError) as exc:
                        self.keep_active(False)
                        self.activity_status = str(exc)
                        return
                    self.direction *= -1
                    self.due = self.clock()+self.interval
                    self.activity_status = "On · nudge sent"
        except (OSError, ValueError) as exc:
            # Map exceptions to fixed codes. Never persist OCR text or helper stderr.
            detail = str(exc).casefold()
            reason = next((code for needle, code in (
                ("esc", "escape"), ("focus", "focus_or_controls_changed"), ("timed out", "timeout"),
                ("dimensions", "unsupported_geometry"), ("key unavailable", "binding_or_key_held"),
                ("scan code", "unsupported_binding"), ("partial", "os_partial"),
                ("declined", "os_declined")) if needle in detail), "failed")
            if self.selected_prompts:
                fields = {"feature": self.dispatch_feature} if self.stage == "dispatch" else {}
                self.trace(self.stage, result=reason, enabled=sorted(self.selected_prompts), **fields)
                if reason == "focus_or_controls_changed":
                    self.trace("focus_check", reason=self.focus_code(None))
            if self.stage == "dispatch" and reason == "os_partial":
                self.events.mark_dispatched()
            self.stop(self.stage + "_" + reason)
            self.party_command_status = str(exc)
            self.activity_status = "Off"
            self.party_status = self.auto_status = self.last_capture = str(exc)


class PartyInvitationSession:
    """Expose the existing one-shot request to the triggered action list."""

    def __init__(self, actions):
        self.actions = actions

    @property
    def available(self):
        return self.actions.detector is not None and self.actions.capture_label is None

    @property
    def running(self):
        return self.actions.party_pending

    @property
    def completed(self):
        return self.actions.party_dispatched

    @property
    def status(self):
        return self.actions.party_command_status

    def start(self):
        self.actions.request_party_invitation()

    def stop(self):
        self.actions.cancel_party_invitation()

    def poll(self):
        self.actions.tick()


class Mouse(C.Structure):
    _fields_ = [("dx",W.LONG),("dy",W.LONG),("data",W.DWORD),("flags",W.DWORD),
                ("time",W.DWORD),("extra",C.c_size_t)]


class MouseInput(C.Structure):
    _fields_ = [("kind",W.DWORD),("mouse",Mouse)]


class Keyboard(C.Structure):
    _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", C.c_size_t)]


class Payload(C.Union):
    _fields_ = [("keyboard", Keyboard), ("mouse", Mouse)]


class Input(C.Structure):
    _fields_ = [("kind", W.DWORD), ("payload", Payload)]


class LastInput(C.Structure):
    _fields_ = [("size",W.UINT),("ticks",W.DWORD)]


class GuiInfo(C.Structure):
    _fields_ = [("size",W.DWORD),("flags",W.DWORD)] + [
        (name,W.HWND) for name in ("active","focus","capture","menu","move","caret")
    ] + [("rect",W.RECT)]


def bind_api(user, name, result, *params):
    fn = getattr(user,name)
    fn.argtypes,fn.restype = params,result
    return fn


class WindowsCapturePort:
    training_backend = "Windows Graphics Capture"

    def __init__(self):
        import psutil
        self.ps = psutil
        user = C.WinDLL("user32",use_last_error=True)
        self.front = bind_api(user, "GetForegroundWindow",W.HWND)
        self.title = bind_api(user, "GetWindowTextW",C.c_int,W.HWND,W.LPWSTR,C.c_int)
        self.kind = bind_api(user, "GetClassNameW",C.c_int,W.HWND,W.LPWSTR,C.c_int)
        self.thread = bind_api(user, "GetWindowThreadProcessId",W.DWORD,W.HWND,C.POINTER(W.DWORD))
        self.gui = bind_api(user, "GetGUIThreadInfo",W.BOOL,W.DWORD,C.POINTER(GuiInfo))
        self.visible = bind_api(user, "IsWindowVisible",W.BOOL,W.HWND)
        self.minimized = bind_api(user, "IsIconic",W.BOOL,W.HWND)
        self.state = bind_api(user, "GetAsyncKeyState",C.c_short,C.c_int)

    def identity(self, hwnd):
        if not hwnd:
            return None
        name,kind = C.create_unicode_buffer(256),C.create_unicode_buffer(128)
        self.title(hwnd,name,len(name)); self.kind(hwnd,kind,len(kind))
        if name.value.strip() != "Star Citizen" or kind.value != "CryENGINE":
            return None
        pid = W.DWORD()
        tid = self.thread(hwnd,C.byref(pid))
        try:
            proc = self.ps.Process(pid.value)
            if tid and PureWindowsPath(proc.exe()).name.casefold() == "starcitizen.exe":
                return hwnd,pid.value,tid,proc.create_time()
        except self.ps.Error:
            pass
        return None

    def foreground(self):
        listener = getattr(self, "listener", None)
        epoch = getattr(listener, "focus_epoch", None)
        hwnd = self.front()
        target = self.identity(hwnd)
        if not target:
            self.focus_reason = f"foreground hwnd={hwnd} failed game identity"
            return None
        info = GuiInfo(size=C.sizeof(GuiInfo))
        if not self.visible(hwnd) or self.minimized(hwnd):
            self.focus_reason = "game hidden or minimized"
        elif not self.gui(target[2], C.byref(info)):
            self.focus_reason = "game GUI thread state unavailable"
        elif info.active != hwnd or info.focus != hwnd:
            self.focus_reason = "game window lacks active or keyboard focus"
        elif info.flags & 0x1e or info.capture not in (None, hwnd) or info.caret:
            self.focus_reason = "game menu, move/resize, mouse capture or caret active"
        elif self.front() != hwnd or epoch != getattr(listener, "focus_epoch", None):
            self.focus_reason = "foreground changed during check"
        else:
            self.focus_reason = "qualified"
            return target if epoch is None else (*target, epoch)
        return None

    def held(self, vk):
        return bool(self.state(vk) & 0x8000)

    def grab(self, target):
        return self.training_frame(target, prompt_only=True)

    def grab_mission(self, target):
        return self.training_frame(target, mission_prompt=True)

    def check_training_target(self, target):
        if not target or self.foreground() != target:
            raise FocusChanged("Game focus changed during capture")
        listener = getattr(self, "listener", None)
        if self.held(27) or (listener and listener.escape):
            raise OSError("Capture stopped by Esc")

    def training_frame(self, target, *, prompt_only=False, mission_prompt=False):
        from io import BytesIO
        from pathlib import Path
        import subprocess
        from PIL import Image

        self.check_training_target(target)
        helper = Path(__file__).resolve().parents[1] / "installer" / "WindowSample.exe"
        args = [str(helper), str(target[0]), str(target[1])]
        if mission_prompt:
            args.append("--mission-prompt")
        elif prompt_only:
            args.append("--prompt")
        try:
            result = subprocess.run(args,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=7,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired as exc:
            raise OSError("Windows Graphics Capture helper timed out") from exc
        self.check_training_target(target)
        if result.returncode:
            reason = result.stderr.decode("utf-8", errors="replace").strip()
            if reason.startswith("Windows Graphics Capture: Game focus or window ownership changed ("):
                raise FocusChanged("Game focus changed during capture")
            raise OSError(reason or f"Window capture helper exited with code {result.returncode}")
        with BytesIO(result.stdout) as stream, Image.open(stream, formats=["BMP"]) as image:
            if prompt_only or mission_prompt:
                try:
                    tag, ticks, frequency, *geometry = result.stderr.split()
                    if tag != b"capture_qpc" or int(frequency) <= 0 or len(geometry) != (2 if mission_prompt else 0):
                        raise ValueError
                    capture_started = int(ticks) / int(frequency)
                except ValueError as exc:
                    raise ValueError("Invalid capture metadata") from exc
                expected = (980, 525)
                if mission_prompt:
                    from prompt_ocr import mission_viewport_bounds
                    client = tuple(map(int, geometry))
                    left, top, right, bottom = mission_viewport_bounds(client)
                    expected = (right-left, bottom-top)
                if image.size != expected:
                    raise ValueError("Unexpected OCR viewport dimensions")
            frame = image.convert("RGB")
            if prompt_only or mission_prompt:
                frame.info["capture_started"] = capture_started
            if mission_prompt:
                frame.info["mission_client_size"] = client
            return frame


class WindowsGamePort(WindowsCapturePort):
    def __init__(self):
        super().__init__()
        user = C.WinDLL("user32", use_last_error=True)
        self.last = bind_api(user, "GetLastInputInfo",W.BOOL,C.POINTER(LastInput))
        self.ticks = C.WinDLL("kernel32").GetTickCount
        self.ticks.restype = W.DWORD
        self.send = bind_api(user, "SendInput",W.UINT,W.UINT,C.POINTER(MouseInput),C.c_int)
        from uuid import uuid4
        self.capture_session = uuid4().hex
        from prompt_action_log import ActionLog
        from prompt_detector import data_dir
        self.action_log = ActionLog(data_dir(), self.capture_session)
        self.layout = bind_api(user, "GetKeyboardLayout", W.HANDLE, W.DWORD)
        self.key_for_char = bind_api(user, "VkKeyScanExW", C.c_short, W.WCHAR, W.HANDLE)
        self.scan_code = bind_api(user, "MapVirtualKeyExW", W.UINT, W.UINT, W.UINT, W.HANDLE)
        from prompt_ocr import HELPER, LivePromptOCR
        self.detector = LivePromptOCR() if HELPER.is_file() else None
        self.detector_status = "Windows OCR helper unavailable"

    def record_training(self, message):
        from prompt_detector import data_dir
        from datetime import datetime
        folder = data_dir() / "training-logs"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"{self.capture_session}.log").open("a", encoding="utf8") as stream:
            stream.write(f"{datetime.now().astimezone().isoformat()} {message}\n")

    def listen(self):
        from runtime_key_edges import KeyEdges
        self.listener = KeyEdges()
        return self.listener

    def idle_ms(self):
        data = LastInput(size=C.sizeof(LastInput))
        if not self.last(C.byref(data)):
            raise OSError("Idle time unavailable")
        return (self.ticks()-data.ticks) & 0xffffffff

    def guard(self, target):
        if self.held(27):
            raise OSError("Input withheld - stopped by Esc")
        controls_held = any(self.held(k) for k in (1,2,4,5,6,16,17,18,91,92))
        if not target or self.foreground() != target:
            raise FocusChanged("Input withheld - game focus changed")
        if controls_held:
            raise OSError("Input withheld - active controls")

    def move(self, target, direction):
        if direction not in (-1,1):
            raise ValueError("Invalid mouse delta")
        packet = MouseInput(0,Mouse(direction,0,0,1,0,0))
        self.guard(target)
        if getattr(self, "listener", None) and self.listener.escape:
            raise OSError("Stopped by Esc")
        if self.send(1,C.byref(packet),C.sizeof(packet)) != 1:
            raise OSError("Windows declined mouse input")

    def accept(self, target, keys, check_fresh=None):
        layout = self.layout(target[2])
        vk = self.key_for_char("[", layout)
        if not 0 < vk <= 255 or self.held(vk):
            raise OSError("Unmodified [ key unavailable or already down")
        scan = self.scan_code(vk, 0, layout)
        if not 0 < scan <= 127:
            raise OSError("Unsupported [ scan code")
        packets = (Input * 2)(Input(1, Payload(keyboard=Keyboard(0, scan, 8, 0, 0))),
                              Input(1, Payload(keyboard=Keyboard(0, scan, 10, 0, 0))))
        self.guard(target)
        if keys and keys.escape:
            raise OSError("Stopped by Esc")
        if check_fresh:
            check_fresh()
        count = self.send(2, C.cast(packets, C.POINTER(MouseInput)), C.sizeof(Input))
        if count == 1 and self.foreground() == target:
            self.send(1, C.cast(C.byref(packets[1]), C.POINTER(MouseInput)), C.sizeof(Input))
        if count != 2:
            reason = "partial" if count == 1 else "declined"
            raise OSError(f"Incomplete [ input · OS {reason} · automatic modes stopped")

    def capture_example(self, target, label):
        from pathlib import Path
        import os
        from tempfile import NamedTemporaryFile
        from uuid import uuid4
        if label not in GameActions.labels:
            raise ValueError("Unknown training label")
        with self.training_frame(target) as frame:
            captured_at = time.time_ns()
            self.check_training_target(target)
            with frame.convert("L") as gray:
                extrema = gray.getextrema()
            if not extrema or extrema[0] == extrema[1]:
                raise ValueError(f"Windows Graphics Capture returned an empty or uniform game client "
                                 f"({frame.width}×{frame.height}, grayscale range {extrema})")
            folder = Path(os.environ["LOCALAPPDATA"]) / "StarCitizenAIMate" / "party-captures"
            folder = folder / self.capture_session / label
            folder.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as stream:
                temp = Path(stream.name)
            try:
                frame.save(temp, format="PNG")
                self.check_training_target(target)
                return temp.replace(folder / f"{captured_at}-{uuid4().hex}.png")
            finally:
                temp.unlink(missing_ok=True)

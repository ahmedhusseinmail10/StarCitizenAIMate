"""Local manual boarding trigger. A child owns the HUD, input guard and key releases."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

ROUTE_FOLDER = "POC-Boarding-Route-01"
BUNDLED_ROOT = Path(__file__).resolve().parents[1] / "boarding"
INSTALLED_ROOT = Path("G:/AIMate-Deployment/Development")
SHIP_FILES = ("approach_demo.py", "room-inside.jpg")


def boarding_package():
    """Locate the worker and its private visual references as one route pack."""
    configured = os.environ.get("AIMATE_BOARDING_ROOT")
    if configured:
        return Path(configured).expanduser().resolve() / ROUTE_FOLDER
    bundled = BUNDLED_ROOT / ROUTE_FOLDER
    for candidate in (bundled, INSTALLED_ROOT / ROUTE_FOLDER):
        if all((candidate / name).is_file() for name in SHIP_FILES):
            return candidate
    return bundled


class BoardingSession:
    required_files = SHIP_FILES
    attempt_prefix = "AIMate-boarding-"
    start_stage = "Find the RSI Perseus name and distance"

    def __init__(self, package=None, wait_for_game=False):
        self.package = boarding_package() if package is None else package
        self.wait_for_game = wait_for_game
        self.process = None
        self.directory = None
        self.status = "Ready"
        self.stage = ""
        self.boarded = False
        self.identified = False
        self.resume_until = 0.0
        self.stopping = False
        self.inputs_released = False
        self.stop_deadline = None
        self.offset = 0

    @property
    def available(self):
        return all((self.package / name).is_file() for name in self.required_files)

    @property
    def running(self):
        return self.process is not None

    @property
    def completed(self):
        return self.boarded

    def worker_options(self, previous):
        if time.monotonic() < self.resume_until:
            options = ["--resume-recognized"]
            if (previous and self.status.endswith("Forward travel inside the ship was not visible")
                    and (previous/"before-interior-step-1.jpg").is_file()
                    and not (previous/"before-interior-step-2.jpg").is_file()):
                options.extend(["--resume-first-interior-step",str(previous)])
            return options
        return []

    def start(self):
        if self.running or not self.available:
            return
        options = self.worker_options(self.directory)
        if self.wait_for_game:
            options.insert(0, "--wait-for-game")
        self.directory = Path(tempfile.mkdtemp(prefix=self.attempt_prefix))
        script = self.package / "approach_demo.py"
        command = [sys.executable, "-B", str(script), str(self.directory), *options]
        with (self.directory / "startup.txt").open("wb") as output:
            self.process = subprocess.Popen(
                command,
                cwd=self.package, stdin=subprocess.PIPE, stdout=output,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        self.offset = 0
        self.stopping = False
        self.inputs_released = False
        self.stop_deadline = None
        self.stage = self.start_stage
        self.boarded = False
        self.identified = False
        self.status = "Starting · return to Star Citizen"

    def stop(self):
        if self.running and not self.stopping:
            self.process.stdin.close()
            self.stopping = True
            self.stop_deadline = time.monotonic() + 5
            self.status = "Stopping · releasing inputs"

    def _read_updates(self):
        log = self.directory / "attempts.jsonl"
        if log.exists():
            with log.open("rb") as src:
                src.seek(self.offset)
                for line in src:
                    if not line.endswith(b"\n"):break
                    self.offset += len(line)
                    record = json.loads(line)
                    event, detail = record["event"], record["detail"]
                    if event == "INPUTS RELEASED":
                        self.inputs_released = True
                    elif event == "STAGE":
                        self.stage = self.status = detail
                    elif event == "HALTED":
                        self.boarded = False
                        self.status = f"Stopped · {self.stage} · {detail}"
                    elif event == "COMPLETE":
                        self.boarded = True
                        self.status = detail
                    elif event == "SETTLED":
                        self.identified = True
                        self.status = detail
                    elif event in ("WAITING FOR GAME","RECOVERY","CALL","PANEL","UPPER","TURN","OPEN","CLICK"):
                        self.status = detail

    def poll(self):
        if not self.running:
            return
        code = self.process.poll()
        try:
            self._read_updates()
            if (code is None and self.stopping and self.inputs_released
                    and self.stop_deadline is not None and time.monotonic() >= self.stop_deadline):
                # A capture or HUD cleanup may still be blocked after the stop
                # thread has disabled and released all game inputs.
                self.process.terminate()
                self.stop_deadline = None
        except (OSError, ValueError, TypeError, KeyError):
            self.boarded = False
            raise
        finally:
            if code is not None:
                # The child has exited even when its final observation log is unreadable.
                process, self.process = self.process, None
                process.stdin.close()
        if code is not None:
            if self.boarded:
                self.resume_until = 0.0
            elif self.identified:
                self.resume_until = time.monotonic() + 600
            if self.stopping and not self.boarded:
                self.status = "Stopped"
                self.boarded = False
            elif code:
                self.boarded = False
                lines = (self.directory / "startup.txt").read_text(errors="replace").splitlines()
                self.status = lines[-1] if lines else f"Boarding exited ({code})"
            elif not self.boarded and not self.status.startswith("Stopped"):
                self.status = "Stopped · completion unconfirmed"
            self.stopping = False


class LowerTurretSession(BoardingSession):
    required_files = ("approach_demo.py", "lower_turret_route.py", "cargo_door.py",
                      "room-inside.jpg", "network-error-30028.png")
    training_modules = (("Perseus-Lower-Turret-Training", "turret_checkpoints.py"),)
    attempt_prefix = "AIMate-lower-turret-"
    station = "lower"
    lost_station_frame = "turret-landmark-lost.jpg"
    start_stage = "Find the boarding endpoint inside the RSI Perseus"

    @property
    def available(self):
        try:
            needed = [self.package / name for name in self.required_files]
            for folder, module in self.training_modules:
                training = self.package.parent / folder
                references = training / "checkpoint-references"
                names = (references / "required.txt").read_text(encoding="utf-8-sig").splitlines()
                if not names or any(name != Path(name).name or not name.lower().endswith(".png") for name in names):
                    return False
                needed.append(training / module)
                needed.extend(references / name for name in names)
            return all(path.is_file() and path.stat().st_size > 0 for path in needed)
        except (OSError, UnicodeError):
            return False

    def last_station_attempt(self):
        recent = []
        root = Path(tempfile.gettempdir())
        try:
            for entry in root.glob(self.attempt_prefix + "????????"):
                suffix = entry.name[len(self.attempt_prefix):]
                if not all(c in "abcdefghijklmnopqrstuvwxyz0123456789_" for c in suffix):
                    continue
                info = entry.lstat()
                if stat.S_ISDIR(info.st_mode) and not (
                        os.name == "nt" and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    recent.append((info.st_mtime_ns, entry))
            for _, candidate in sorted(recent, reverse=True):
                log = candidate / "attempts.jsonl"
                if log.stat().st_size > 1024 * 1024:
                    break
                records = [json.loads(line) for line in log.read_bytes().splitlines()]
                halts = [r.get("detail", "") for r in records if r["event"] == "HALTED"]
                if not halts:
                    break
                if halts[-1].endswith(f"Lost the visual landmark during {self.station} station"):
                    return candidate if (candidate / self.lost_station_frame).is_file() else None
                # If the player has already pressed F, the worker can recheck
                # the seated view before trying to navigate the route again.
                stages = [r.get("detail", "") for r in records if r["event"] == "STAGE"]
                if (self.station == "lower" and records[-1]["event"] == "END"
                        and any(stage.startswith("TURRET 02 LOWER confirmed") for stage in stages)
                        and any(stage.startswith("Sent F") for stage in stages)
                        and (candidate / "turret-enter-prompt.jpg").is_file()):
                    return candidate
                # Unfocused retries and misses at the initial observation sent no input.
                # Never look past another run that actually traversed the route.
                passive = {"START", "WAITING FOR GAME", "HALTED", "END"}
                if halts[-1].endswith("Lost the visual landmark during start"):
                    passive.update(("CROP", "STAGE"))
                if any(r["event"] not in passive for r in records):
                    break
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return None

    def worker_options(self, previous):
        options = [f"--{self.station}-turret"]
        if previous is not None and self.status.endswith(f"Lost the visual landmark during {self.station} station"):
            candidate = previous
        elif self.wait_for_game:
            candidate = self.last_station_attempt()
        else:
            candidate = None
        if candidate is not None:
            options.extend([f"--resume-{self.station}-station", str(candidate)])
        return options


class UpperTurretSession(LowerTurretSession):
    required_files = (*LowerTurretSession.required_files, "upper_turret_route.py", "network-error-30013.png",
                      "exit_turret_route.py", "on-foot-interact-mode.png", "on-foot-pit-menu.png",
                      "second_passage.py", "second-passage/side-grating.jpg", "second-passage/beside-hatch.jpg",
                      "second-passage/corner-grating.jpg", "second-passage/corner-right-of-rail.jpg",
                      "second-passage/red-passage.jpg", "second-passage/closed-torpedo-bay.jpg",
                      "second-passage/open-torpedo-threshold.jpg")
    training_modules = (
        *LowerTurretSession.training_modules,
        ("Perseus-Upper-Turret-Training", "upper_checkpoints.py"),
    )
    attempt_prefix = "AIMate-upper-turret-"
    station = "upper"
    lost_station_frame = "upper-turret-landmark-lost.jpg"
    start_stage = "Find the ladder beside LOWER DECK"


class ExitTurretSession(LowerTurretSession):
    required_files = (*LowerTurretSession.required_files, "exit_turret_route.py",
                      "turret-exit-seat-y.png", "on-foot-interact-mode.png", "on-foot-pit-menu.png")
    attempt_prefix = "AIMate-exit-turret-"
    start_stage = "Check the turret seat"

    def worker_options(self, previous):
        return ["--exit-turret"]

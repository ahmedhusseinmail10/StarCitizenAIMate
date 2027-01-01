"""One contained capture/OCR worker. The controller grants every sample and OCR phase."""
from ctypes import WinDLL, byref, c_int64
from contextlib import closing, contextmanager
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mission_file_replay"))
import observe
sys.path.insert(0, str(Path(__file__).resolve().parent))
from windows import Foreground, require_worker_job

CAPTURE = "e1b6d33a86aa76e51f50521428fc923a1e7afabcb2d5220a4702e56d596c1592"


@contextmanager
def capture_helper(reader):
    path = Path(reader).parents[1] / "installer" / "WindowSample.exe"
    with observe.local_stream(str(path)) as stream:
        if observe.sha(observe.bounded(stream, 4 << 20)) != CAPTURE:
            raise ValueError("capture pin mismatch")
        yield path


def send(*items):
    print(json.dumps(items), flush=True)


def capture_start(raw, frequency, before, after):
    parts = raw.split()
    if (len(parts) != 3 or parts[0] != b"capture_qpc" or
            not all(p.isdigit() and len(p) <= 20 for p in parts[1:]) or
            frequency <= 0 or int(parts[2]) != frequency):
        raise ValueError("invalid helper clock")
    ns = int(parts[1]) * 10**9 // frequency
    if not before <= ns <= after:
        raise ValueError("helper clock outside acquisition interval")
    return ns


def grab(helper, hwnd, pid, frequency):
    before = perf_counter_ns()
    result = subprocess.run([str(helper), str(hwnd), str(pid), "--prompt"], executable=str(helper),
                            stdin=subprocess.DEVNULL,
                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                            check=True, timeout=7)
    after = perf_counter_ns()
    start = capture_start(result.stderr, frequency, before, after)
    with Image.open(BytesIO(result.stdout), formats=["BMP"]) as bmp:
        if bmp.size != (980, 525):
            raise ValueError("invalid viewport")
        frame = bmp.convert("RGB")
    return frame, (before, start, after, perf_counter_ns())


def launch_gate(event, args, capture, ocr, hwnd, pid):
    if event != "subprocess.Popen":
        return
    exe, cmd, cwd, env = args
    # Windows subprocess audit receives the serialized command line.
    for stage, argv in (("capture", [capture, str(hwnd), str(pid), "--prompt"]),
                        ("ocr", [ocr]), ("ocr", [ocr, "--panel-and-compass"])):
        explicit_exe = exe == argv[0] or (stage == "ocr" and exe is None)
        if explicit_exe and cmd == subprocess.list2cmdline(argv) and cwd is None and env is None:
            send("launch", stage)
            if input() != "grant":
                raise ValueError("launch retired")
            return
    raise ValueError("unexpected child")


def run():
    # No child launch or native capture until the parent has attached this worker to its job.
    job, reader, hwnd, pid, tid, created = json.loads(input())
    require_worker_job(job)
    if type(hwnd) is not int or type(pid) is not int or min(hwnd, pid) <= 0:
        raise ValueError("invalid target")
    freq = c_int64()
    if not WinDLL("kernel32").QueryPerformanceFrequency(byref(freq)):
        raise ValueError("QPC unavailable")
    with capture_helper(reader) as helper, observe.classifier(reader) as classify, closing(Foreground()) as focus:
        ocr = str(helper.with_name("PromptOcr.exe"))
        target = focus.snapshot()
        if target is None or target[:4] != (hwnd, pid, tid, created):
            raise ValueError("unqualified capture target")

        def check():
            if focus.snapshot() != target:
                raise InterruptedError("focus retired")

        def gate(event, args):
            if event == "subprocess.Popen":
                check()
                launch_gate(event, args, str(helper), ocr, hwnd, pid)
                check()

        sys.addaudithook(gate)
        while True:
            send("ready")
            if input() != "sample":
                return
            check()
            frame, timing = grab(helper, hwnd, pid, freq.value)
            with frame:
                check()
                send("captured", *timing)
                if input() != "ocr":
                    return
                before = perf_counter_ns()
                check()
                state, reason = classify(frame)
                check()
                send("result", before, perf_counter_ns(), state, reason)


if __name__ == "__main__":
    try:
        run()
    except Exception:
        sys.exit(1)

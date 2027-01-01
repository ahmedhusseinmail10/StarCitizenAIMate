"""Capture one pair of consecutive rejected party-like panels for offline review."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from prompt_detector import data_dir
from prompt_ocr import HELPER, WindowsPromptOCR, read_regions
from prompt_events import PromptEvents
from runtime_game_actions import FocusChanged, WindowsCapturePort
from runtime_key_edges import KeyEdges


def party_evidence(frame):
    # Diagnostic filter only. A reviewer determines actual visibility from pixels.
    with frame.crop((20, 215, 960, 525)) as panel:
        rows, _ = read_regions(panel)
    title = any(35 <= x <= 95 and 55 <= y <= 90
                and re.search(r"\b(party|invite|invitation)\b", text)
                for x, y, text in rows)
    action = any(250 <= x <= 535 and 155 <= y <= 290
                 and re.search(r"\b(accept|decline)\b", text) for x, y, text in rows)
    return title and action


def watch(port, folder, deadline, *, clock=time.perf_counter, sleep=time.sleep,
          reader=None, evidence=party_evidence):
    reader = reader or WindowsPromptOCR()
    origin = clock()
    utc = datetime.now(timezone.utc)

    def timestamp(tick):
        return (utc + timedelta(seconds=tick - origin)).isoformat(timespec="microseconds")

    def active():
        if port.listener.error:
            raise OSError(port.listener.error)
        return clock() < deadline and not (port.listener.escape or port.held(27))

    previous = None
    while active():
        target = port.foreground()
        if target:
            try:
                start = clock()
                with port.grab(target) as frame:
                    stamp = frame.info["capture_started"]
                    if frame.size != (980, 525) or not start <= stamp <= clock():
                        raise ValueError("Invalid native viewport or capture timestamp")
                    port.check_training_target(target)
                    label = reader.classify(frame)
                    observed = clock()
                    reason = reader.last_reason
                    port.check_training_target(target)
                    if (label == "uncertain" and reason == "unexpected_header"
                            and observed - stamp <= .5 and active() and evidence(frame)):
                        port.check_training_target(target)
                        record = dict(capture_start_utc=timestamp(stamp),
                                      detector_result_utc=timestamp(observed),
                                      capture_start_qpc_seconds=stamp, label=label, reason=reason)
                        if (previous and target == previous[0]
                                and 0 < stamp - previous[1] <= PromptEvents.max_gap and active()):
                            folder.mkdir(parents=True, exist_ok=True)
                            with TemporaryDirectory(dir=folder) as staging:
                                pair = Path(staging) / "pair"
                                pair.mkdir()
                                records = []
                                for index, (image, meta) in enumerate(
                                        [(previous[2], previous[3]), (frame, record)], 1):
                                    name = f"frame-{index}.png"
                                    image.save(pair / name, "PNG", compress_level=1)
                                    records.append(dict(file=name, **meta))
                                (pair / "frames.json").write_text(
                                    json.dumps(records, indent=2), encoding="utf-8")
                                port.check_training_target(target)
                                if active():
                                    final = folder / ("party-header-pair-" + uuid4().hex)
                                    pair.rename(final)
                                    return final
                        previous = target, stamp, frame.copy(), record
                    else:
                        previous = None
            except FocusChanged:
                previous = None
        else:
            previous = None
        sleep(min(.1, max(0, deadline - clock())))
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", action="store_true", required=True)
    parser.parse_args()
    if not HELPER.is_file() or not HELPER.with_name("WindowSample.exe").is_file():
        parser.error("Missing installed OCR or capture helper")
    port = WindowsCapturePort()
    port.listener = KeyEdges()
    try:
        print("Armed for five minutes. Escape cancels.", flush=True)
        saved = watch(port, data_dir() / "diagnostic-captures", time.perf_counter() + 300)
        print(saved or "Ended without a qualifying pair.", flush=True)
    finally:
        port.listener.close()


if __name__ == "__main__":
    main()

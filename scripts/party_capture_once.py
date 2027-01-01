"""Explicit, capture-only diagnostic for an exact party invitation heading."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
import time

from prompt_detector import data_dir
from prompt_ocr import panel_result, read_regions, HELPER
from runtime_game_actions import FocusChanged, WindowsCapturePort
from runtime_key_edges import KeyEdges


def inspect_panel(frame):
    with frame.crop((20, 215, 960, 525)) as panel:
        rows, _ = read_regions(panel)
    _, reason = panel_result(rows)
    party = any(35 <= x <= 95 and 55 <= y <= 90 and
                text == "party invite received: accept invitation?" for x, y, text in rows)
    # The existing matcher checks header ambiguity before the action labels.
    # Only the diagnostic crop may ignore the state of those labels.
    if party and reason not in {"header_count", "unexpected_header"}:
        return "exact_party_heading"
    return reason


def watch(port, destination, deadline, *, clock=time.perf_counter, sleep=time.sleep,
          inspect=inspect_panel, report=None):
    counts = Counter()
    next_report = clock() + 5

    def cancelled():
        if port.listener.error:
            raise OSError(port.listener.error)
        return port.listener.escape or port.held(27)

    while clock() < deadline and not cancelled():
        target = port.foreground()
        if target:
            try:
                start = clock()
                with port.grab(target) as frame:
                    stamp = frame.info["capture_started"]
                    if frame.size != (980, 525) or not start <= stamp <= clock():
                        raise ValueError("Invalid viewport or capture timestamp")
                    port.check_training_target(target)
                    reason = inspect(frame)
                    port.check_training_target(target)
                    counts[reason] += 1
                    if clock() - stamp > .5:
                        counts["stale_after_ocr"] += 1
                    elif reason == "exact_party_heading":
                        with BytesIO() as buf:
                            frame.save(buf, "PNG", compress_level=1)
                            port.check_training_target(target)
                            now = clock()
                            if not cancelled() and now < deadline and now - stamp <= .5:
                                # Exclusive creation: never replace another diagnostic.
                                with destination.open("xb") as stream:
                                    try:
                                        stream.write(buf.getbuffer())
                                    except BaseException:
                                        stream.close()
                                        destination.unlink()
                                        raise
                                return "saved", counts
                            counts["withheld_at_save"] += 1
            except FocusChanged:
                counts["focus_interrupted"] += 1
        else:
            counts["unfocused_polls"] += 1
        if report and clock() >= next_report:
            report(dict(counts))
            next_report = clock() + 5
        sleep(min(.2, max(0, deadline - clock())))
    return "cancelled" if cancelled() else "timed_out", counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", action="store_true", required=True)
    parser.parse_args()
    if not HELPER.is_file() or not HELPER.with_name("WindowSample.exe").is_file():
        parser.error("Missing local OCR or capture helper")
    folder = data_dir() / "diagnostic-captures"
    folder.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("party-heading-%Y%m%dT%H%M%S%fZ.png")
    port = WindowsCapturePort()
    port.listener = KeyEdges()
    try:
        deadline = time.perf_counter() + 300
        print("READY - capture only, five minutes, Escape cancels", flush=True)
        result, counts = watch(port, folder / name, deadline,
                               report=lambda values: print("progress", values, flush=True))
        print(result, dict(counts), folder / name if result == "saved" else "", flush=True)
    finally:
        port.listener.close()


if __name__ == "__main__":
    main()

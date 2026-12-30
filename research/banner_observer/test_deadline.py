"""Generated protocol pipe, controlled monotonic clocks and real retirement locks."""
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller


class Deadline(unittest.TestCase):
    messages = [["ready"], ["launch", "capture"], ["captured", 110, 210, 220, 230],
                ["launch", "ocr"], ["launch", "ocr"], ["result", 350, 550, "unknown", "bearing_missing"]]
    replies = [b"sample\n", b"grant\n", b"ocr\n", b"grant\n", b"grant\n"]

    def trial(self, stage, scenario):
        observer = controller.Observer("unused", 1)
        observer.deadline = 1000
        target = (11, 12, 13, 14, 0)
        replies = BytesIO()
        read, write = os.pipe()
        stream = self.enterContext(os.fdopen(read, "rb", buffering=0))
        writer = self.enterContext(os.fdopen(write, "wb", buffering=0))
        writer.write(b"".join(json.dumps(msg).encode()+b"\n" for msg in self.messages))
        proc = SimpleNamespace(stdout=stream, stdin=replies, poll=lambda: None)
        decoded = -1
        decision = False
        samples = 0
        waiting = threading.Event()
        rival = None
        loads = json.loads

        def decode(line):
            nonlocal decoded, decision
            decoded += 1
            decision = True
            return loads(line)

        def contend():
            waiting.set()
            if scenario == "stop_waits":
                observer.stop()
            else:
                observer._timeout()

        def clock():
            nonlocal samples, rival
            if decision and decoded == stage:
                samples += 1
                if scenario in ("deadline_waits", "stop_waits") and samples == 1:
                    # Capture a timely sample, then deschedule under the decision lock.
                    # The timeout callback cannot retire until the supervisor yields it.
                    rival = threading.Thread(target=contend)
                    rival.start()
                    self.assertTrue(waiting.wait(1))
                    return 999
                if scenario == "stop_waits":
                    return 999
                return 1000 if scenario == "equal" else 1000 + 8_120_000
            return 100*(decoded+1)

        def focus():
            if decision and decoded == stage and scenario == "stop_wins":
                observer.stop()  # Last focus check, before decision lock.
            return target

        # poll() follows the pre-read focus check, outside the decision lock.
        def poll():
            nonlocal decision
            if rival:
                self.assertTrue(observer.retired.wait(1))
            decision = False
            return None

        proc.poll = poll
        with patch.object(controller, "time", SimpleNamespace(perf_counter_ns=clock)), \
                patch.object(controller.json, "loads", decode):
            observer._loop(proc, SimpleNamespace(snapshot=focus), target)
            if rival:
                rival.join(1)
                self.assertFalse(rival.is_alive())
        return observer, replies.getvalue()

    def test_exact_or_late_stamp_for_each_grant_and_row(self):
        for stage in range(len(self.messages)):
            for scenario in ("equal", "late", "stop_wins"):
                with self.subTest(stage=stage, scenario=scenario):
                    s, replies = self.trial(stage, scenario)
                    self.assertEqual(replies, b"".join(self.replies[:stage]))
                    self.assertEqual(s.rows, [])
                    self.assertEqual(s.status, "stopped" if scenario == "stop_wins" else "deadline")

    def test_pause_after_precheck_with_timeout_contending(self):
        s, _ = self.trial(5, "deadline_waits")
        row, = s.rows
        self.assertEqual(row["capture_start_ns"] + row["publication_age_ns"], s.deadline-1)
        self.assertEqual(s.status, "deadline")

    def test_stop_contending_with_timely_row_at_inclusive_ocr_bounds(self):
        self.messages = [*self.messages[:-1], ["result", 400, 500, "unknown", "bearing_missing"]]
        s, replies = self.trial(5, "stop_waits")
        self.assertEqual(replies, b"".join(self.replies))
        row, = s.rows
        self.assertEqual(row["capture_start_ns"] + row["publication_age_ns"], s.deadline-1)
        self.assertEqual((row["ocr_ns"], row["ocr_calls"], s.status), (100, 2, "stopped"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

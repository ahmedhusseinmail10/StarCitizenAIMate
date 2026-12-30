"""Generated notification replay. The only output port is a JSON report."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
from time import perf_counter_ns

from PIL import Image, ImageDraw, ImageFont


# Fixed experiment profile. The sender line is an invented fixture convention.
SIZE = (940, 310)
PROFILE = "generated-en-panel-v1"
SENDER = "nova"
TTL_MS = 500
CONFIRM_MS = 180


def load_reader(path):
    spec = importlib.util.spec_from_file_location("aimate_local_prompt_ocr", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.reader_origin = "explicit-local-module"
    return module


def render(scene="mission", title="Amber", sender="Nova"):
    panel = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(panel)
    font = ImageFont.truetype("arial.ttf", 24)
    def line(x, y, text):
        draw.text((x, y), text, fill="black", font=font)
    if scene in ("mission", "both"):
        line(45, 20, "Contract Shared: " + title)
    if scene in ("party", "both"):
        line(50, 62, "Party Invite Received: Accept Invitation?")
    if scene != "empty":
        line(45, 105, "Sender: " + sender)
        line(268, 178, "ACCEPT")
        line(500, 178, "DECLINE")
    return panel


def interpret(rows, panel_result):
    mission = [text for _, _, text in rows if text.startswith("contract shared:")]
    party = [text for _, _, text in rows if "party invite" in text]
    # Count even incomplete sender labels for ambiguity. Only the strict fixture
    # grammar below can supply a candidate value.
    senders = [(x, y, text) for x, y, text in rows if re.match(r"^sender\b", text)]
    if len(mission) + len(party) > 1 or len(senders) > 1:
        return "conflict", None, "competing headers or senders"
    label, reason = panel_result(rows)
    if label != "shared_mission":
        return ("party" if label == "party_invitation" else "unknown"), None, reason
    if len(senders) != 1 or not mission:
        return "unknown", None, "missing sender or title"
    x, y, text = senders[0]
    sender = re.fullmatch(r"sender: ([a-z0-9-]+)", text)
    title = re.fullmatch(r"contract shared: ([a-z0-9-]+)", mission[0])
    if not (35 <= x <= 65 and 100 <= y <= 130 and sender and title):
        return "unknown", None, "unbound sender or title"
    return "mission", (sender[1], title[1]), "matched"


class Replay:
    def __init__(self, reader):
        self.reader = reader
        self.epoch = 0
        self.reset()

    def reset(self):
        self.epoch += 1
        self.clock = self.last_index = self.last_acquired = -1
        self.arm_after_ms = -1
        self.armed = False
        self.proposed = {}
        self.clear("reset")

    def clear(self, reason):
        self.first = self.key = self.expiry = None
        self.state = dict(state="unknown", reason=reason, evidence=[], proposal=None)

    def arm_next_preview(self):
        self.clear("preview setting changed")
        self.arm_after_ms = self.clock
        self.armed = True

    def cancel(self):
        self.clear("stopped")
        self.armed = False

    def tick(self, ms):
        if type(ms) is not int or ms < 0 or ms < self.clock:
            self.clear("invalid replay clock")
            raise ValueError("invalid replay clock; reset for a seek")
        self.clock = ms
        if self.expiry is not None and ms >= self.expiry:
            self.clear("expired")

    def snapshot(self):
        return dict(**copy.deepcopy(self.state), epoch=self.epoch, clock_ms=self.clock,
                    expires_ms=self.expiry, next_preview_armed=self.armed,
                    preview_history=copy.deepcopy(list(self.proposed.values())))

    def observe(self, panel, index, acquired_ms, available_ms, *, epoch):
        """Both times are supplied by the synthetic schedule, independent of host timings."""
        if epoch != self.epoch:
            raise ValueError("retired replay epoch")
        self.tick(available_ms)
        try:
            if (type(index) is not int or index <= self.last_index or type(acquired_ms) is not int
                    or not 0 <= acquired_ms <= available_ms or acquired_ms <= self.last_acquired):
                raise ValueError("invalid frame order or time")
            self.last_index, self.last_acquired = index, acquired_ms
            if panel.size != SIZE or panel.mode != "RGB":
                raise ValueError("unsupported panel geometry or format")
            if available_ms >= acquired_ms + TTL_MS:
                self.clear("arrived expired")
                return self.snapshot()
            if self.armed and acquired_ms <= self.arm_after_ms:
                self.clear("acquired before preview setting took effect")
                return self.snapshot()
            start = perf_counter_ns()
            sha = hashlib.sha256(panel.tobytes()).hexdigest()
            before_ocr = perf_counter_ns()
            rows, _ = self.reader.read_regions(panel)
            after_ocr = perf_counter_ns()
            rows = copy.deepcopy(rows)
            kind, key, reason = interpret(rows, self.reader.panel_result)
            cite = dict(source="generated-panel", profile=PROFILE, epoch=self.epoch, index=index,
                        acquired_ms=acquired_ms, rgb_sha256=sha, size=SIZE, ocr_rows=rows,
                        reader_origin=getattr(self.reader, "reader_origin", "caller-supplied-reader"))
            first = self.first if key and key == self.key else None
            if first and available_ms >= first["acquired_ms"] + TTL_MS:
                first = None
            self.clear(reason)
            self.expiry = acquired_ms + TTL_MS
            self.state.update(state=kind, evidence=[cite])
            if key:
                self.first = first or cite
                self.key = key
                self.state["preview_gate"] = "waiting for matching observations"
                if first:
                    self.expiry = min(self.expiry, first["acquired_ms"] + TTL_MS)
                    self.state["evidence"] = [first, cite]
                if first and acquired_ms - first["acquired_ms"] >= CONFIRM_MS:
                    if key[0] != SENDER:
                        gate = "different fixture sender"
                    elif key in self.proposed:
                        gate = "same fixture sender and title already previewed"
                    elif not self.armed:
                        gate = "preview setting off"
                    elif len(self.proposed) >= 16:
                        gate = "epoch history full"
                    else:
                        gate = "preview emitted"
                        self.armed = False
                        preview = dict(intent="mission.accept", mode="preview_only",
                                       sender=key[0], title=key[1], epoch=self.epoch,
                                       issued_ms=available_ms, expires_ms=self.expiry,
                                       frames=[(c["index"], c["rgb_sha256"]) for c in (first, cite)])
                        self.proposed[key] = preview
                        self.state["proposal"] = preview
                    self.state["preview_gate"] = gate
            end = perf_counter_ns()
            return dict(**self.snapshot(), host_us=dict(pixel_hash=(before_ocr-start)//1000,
                        ocr=(after_ocr-before_ocr)//1000, decision=(end-after_ocr)//1000))
        except Exception:
            self.clear("observation failed")
            raise


def demo(reader):
    world = Replay(reader)
    world.arm_next_preview()
    trace = []
    for i, scene in enumerate(("mission", "mission", "party", "both", "empty")):
        ms = 200*i
        trace.append(world.observe(render(scene), i, ms, ms, epoch=world.epoch))
    world.tick(1300)
    trace.append(world.snapshot())
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocr-module", required=True, type=Path, help="trusted local scripts/prompt_ocr.py")
    module_path = parser.parse_args().ocr_module
    reader = load_reader(module_path)
    print(json.dumps(dict(profile=PROFILE, expected_sender=SENDER, confirmation_ms=CONFIRM_MS,
                          ttl_ms=TTL_MS, ocr_module_sha256=hashlib.sha256(module_path.read_bytes()).hexdigest(),
                          helper_sha256=hashlib.sha256(reader.HELPER.read_bytes()).hexdigest(),
                          trace=demo(reader)), indent=2))

"""Local English HUD readers for mission titles and the original 4K party layout."""
from io import BytesIO
from pathlib import Path
import re
import subprocess
import unicodedata

from PIL import Image, ImageOps

import numpy as np

HELPER = Path(__file__).resolve().parents[1] / "installer" / "PromptOcr.exe"
PANEL = (1450, 235, 2390, 545)
COMPASS = (1430, 20, 2410, 112)
BEARINGS = frozenset(str(n) for n in range(0, 360, 30))


def bmp_bytes(image):
    with BytesIO() as stream:
        image.save(stream, "BMP")
        return stream.getvalue()


def read_regions(image, compass=None):
    payload = bmp_bytes(image)
    args = [str(HELPER)]
    if compass is not None:
        args.append("--panel-and-compass")
        payload = len(payload).to_bytes(4, "little") + payload + bmp_bytes(compass)
    try:
        result = subprocess.run(args, input=payload, capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=2)
    except subprocess.TimeoutExpired as exc:
        raise OSError("Windows OCR timed out") from exc
    if result.returncode:
        raise OSError("Windows OCR failed: " + result.stderr.decode(errors="replace").strip())
    lines = result.stdout.decode("utf8").splitlines()
    compass_read = compass is not None and lines[:1] == ["compass"]
    if compass_read:
        image = compass
        lines = lines[1:]
    rows = []
    for line in lines:
        x, y, text = line.split("\t", 2)
        x, y = int(x), int(y)
        if not (0 <= x < image.width and 0 <= y < image.height and text.strip()):
            raise ValueError("Invalid Windows OCR result")
        rows.append((x, y, " ".join(text.casefold().split())))
    return ([], rows) if compass_read else (rows, [])


def panel_result(rows):
    headers = []
    accept = []
    decline = []
    for x, y, text in rows:
        if re.search(r"\b(party|invite|invitation|contract shared)\b", text):
            if (35 <= x <= 95 and 55 <= y <= 90 and
                    text == "party invite received: accept invitation?"):
                headers.append("party_invitation")
            elif (25 <= x <= 440 and 15 <= y <= 50 and
                  re.fullmatch(r"contract shared:(?: .+)?", text)):
                headers.append("shared_mission")
            else:
                return "uncertain", "unexpected_header"
        if 155 <= y <= 290:
            if 250 <= x <= 305 and re.fullmatch(r"accept(?: \[)?", text):
                accept.append(y)
            if 480 <= x <= 535 and re.fullmatch(r"decline(?: \])?", text):
                decline.append(y)
    for matches, reason in ((headers, "header_count"), (accept, "accept_count"),
                            (decline, "decline_count")):
        if len(matches) != 1:
            return "uncertain", reason
    if abs(accept[0] - decline[0]) > 8:
        return "uncertain", "button_alignment"
    return headers[0], "matched"


def match_panel(rows):
    return panel_result(rows)[0]


# WindowSample validates the full client geometry before returning this viewport.
VIEWPORT = (1430, 20, 2410, 545)
# Reference coordinates at 3840 x 2160. The mission region is center-anchored
# horizontally and scales with client height (including on ultrawide clients).
MISSION_VIEWPORT = (1248, 20, 2592, 545)
MISSION_TITLE_BOX = (1280, 190, 2560, 360)
MISSION_TITLE_SLOT = (1450, 245, 2390, 301)


def contract_heading(text):
    return text == "contract shared" or text.startswith("contract shared:")


def reads_contract_title(rows, scale=1):
    headings = [row for row in rows if contract_heading(row[2])]
    if len(headings) != 1:
        return False
    heading = headings[0]
    left, top, text = heading
    # "Contract Shared:" introduces the game's title; anything to its right
    # can be the contract name, reputation, or another wrapped detail. A
    # separate prefix on that same line could instead make this a quotation.
    for row in rows:
        if row is heading:
            continue
        x, y, _ = row
        if abs(y - top) <= 20 * scale and (x <= left or text == "contract shared"):
            return False
    return True


def mission_viewport_bounds(size):
    width, height = size
    left = (width * 1080 - height * 672) // 2160
    right = (width * 1080 + height * 672 + 2159) // 2160
    top = height * 20 // 2160
    bottom = (height * 545 + 2159) // 2160
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError("Unsupported mission client dimensions")
    return left, top, right, bottom


def _mission_crop(frame, bounds, box, scale=1):
    """Crop in reference coordinates, resampling only pixels needed by this read."""
    vx, vy, vr, vb = bounds
    left, top, right, bottom = box
    left, right = max(left, vx), min(right, vr)
    sx, sy = frame.width / (vr - vx), frame.height / (vb - vy)
    source = ((left-vx)*sx, (top-vy)*sy, (right-vx)*sx, (bottom-vy)*sy)
    if sx == sy == scale == 1:
        return frame.crop(source)
    return frame.resize((round((right-left)*scale), round((bottom-top)*scale)),
                        Image.Resampling.BILINEAR, box=source)


def clear_panel_obstruction(panel):
    # A missed OCR read alone is insufficient evidence that a prompt disappeared.
    for box, limit, reason in [((25, 15, 610, 95), 8, "title_edges"),
                               ((275, 155, 373, 290), 3, "button_edges"),
                               ((480, 155, 610, 290), 8, "button_edges")]:
        with panel.crop(box).convert("L") as area:
            edges = np.abs(np.diff(np.asarray(area, dtype=np.int16), axis=1))
            if (edges >= 32).sum(axis=1).max() >= limit:
                return reason
    return None


def plain_text(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def damaged_party(rows):
    # The riveted background can merge both buttons and obscure the first
    # three title words. Retry only this three-row layout on the full panel.
    if len(rows) != 3:
        return False
    sender, title, buttons = sorted(rows, key=lambda row: row[1])
    sx, sy, name = sender
    tx, ty, heading = title
    bx, by, actions = buttons
    return (25 <= sx <= 440 and 15 <= sy <= 50 and re.fullmatch(r"[\w-]+", name) is not None
            and not re.search(r"\b(party|invite|invitation|contract|shared|mission)\b", name)
            and 35 <= tx <= 95 and 55 <= ty <= 90
            and re.fullmatch(r"p[^\W\d_]{4} i[^\W\d_]{4,5} r[^\W\d_]{6,8}: accept invitation\?", heading) is not None
            and 250 <= bx <= 305 and 155 <= by <= 290
            and re.fullmatch(r"ac[a-z]{4} decline(?: \([a-z]\))?", actions) is not None)


def party_accept_keycap(rows, *, damaged_title=False):
    # Retry only the observed trailing "c" beside ACCEPT. Neither this first
    # pass nor a normalized version of its text can authorize a match.
    if len(rows) != 4:
        return False
    sender, heading, *buttons = sorted(rows, key=lambda row: row[1])
    accept, decline = sorted(buttons, key=lambda row: row[0])
    sx, sy, name = sender
    hx, hy, title = heading
    ax, ay, left = accept
    dx, dy, right = decline
    if damaged_title:
        # Both 19:57 frames retained this prefix and the right keycap. These
        # first-pass readings only select a mask; neither is an accepted title.
        title_ok = title in {"party invite received: accept",
                             "party invite received: accept invi€atlon"}
        if right != "decline ]" or re.search(r"\b(party|invite|invitation|contract|shared|mission)\b", name):
            return False
    else:
        title_ok = title == "party invite received: accept invitation?"
    return (25 <= sx <= 440 and 15 <= sy <= 50 and re.fullmatch(r"[\w-]+", name) is not None
            and 35 <= hx <= 95 and 55 <= hy <= 90 and title_ok
            and 250 <= ax <= 305 and 155 <= ay <= 290 and left == "accept c"
            and 480 <= dx <= 535 and 155 <= dy <= 290 and right in {"decline", "decline ]"}
            and abs(ay - dy) <= 8)


def damaged_mission(rows):
    # Corroborate the first pass before re-reading around superimposed graphics.
    headers = [text for x, y, text in rows if 25 <= x <= 440 and 15 <= y <= 50]
    return (len(headers) == 1 and re.fullmatch(r"c\S+ shared:", plain_text(headers[0])) is not None
            and any(50 <= y <= 115 and text.startswith("mission(") for _, y, text in rows)
            and not any(re.search(r"\b(party|invite|invitation)\b", text) for _, _, text in rows))


def mission_strips(panel):
    # Remove the overlapping HUD decoration above the letters. Preserve coordinates
    # so that both independently read button labels must still align.
    board = Image.new("L", panel.size, 255)
    strips = [((30, 29, 905, 65), "R"), ((30, 68, 905, 104), "R")]
    # Isolate the full DECLINE lettering from its keycap and amber signage.
    for y in (170, 210, 250):
        strips.extend([((275, y, 373, y + 19), "R"), ((501, y - 2, 608, y + 24), "G")])
    for box, channel in strips:
        with panel.crop(box).getchannel(channel) as letters:
            board.paste(ImageOps.invert(ImageOps.autocontrast(letters)), box)
    return board


class WindowsPromptOCR:
    def classify(self, frame):
        label, self.last_reason = self._classify(frame)
        return label

    def _classify(self, frame):
        if frame.size == (3840, 2160):
            with frame.crop(VIEWPORT) as viewport:
                return self._classify(viewport)
        if frame.size != (980, 525):
            raise ValueError("OCR requires the checked 3840 x 2160 client layout")
        with frame.crop((20, 215, 960, 525)) as panel:
            with frame.crop((0, 0, 980, 92)) as compass:
                rows, bearings_read = read_regions(panel, compass)
            if rows:
                label, reason = panel_result(rows)
                threshold = None
                retry_reason = "party_retry"
                if reason == "accept_count" and party_accept_keycap(rows):
                    threshold, retry_reason = 210, "party_keycap_retry"
                elif reason == "unexpected_header" and damaged_party(rows):
                    threshold = 230
                elif reason == "unexpected_header" and party_accept_keycap(rows, damaged_title=True):
                    threshold, retry_reason = 230, "party_title_retry"
                if threshold is not None:
                    # The bright red component of the white HUD glyphs survives
                    # over this background. Keep the whole panel and its geometry.
                    with panel.getchannel("R") as red, red.point(lambda v: 0 if v >= threshold else 255) as mask:
                        retry_rows, _ = read_regions(mask)
                    sender = min(rows, key=lambda row: row[1])[2]
                    same_sender = any(25 <= x <= 440 and 15 <= y <= 50 and text == sender
                                      for x, y, text in retry_rows)
                    if len(retry_rows) == 4 and same_sender and match_panel(retry_rows) == "party_invitation":
                        return "party_invitation", retry_reason + "_matched"
                    return "uncertain", retry_reason + "_unconfirmed"
                # Only retry a damaged mission header beside the game's visible
                # mission(...) placeholder. Never reinterpret an invitation.
                if label == "uncertain" and damaged_mission(rows):
                    with mission_strips(panel) as strips:
                        normalized = [(x, y, plain_text(text)) for x, y, text in read_regions(strips)[0]]
                    retry_label, retry_reason = panel_result(normalized)
                    if retry_label == "shared_mission":
                        return "shared_mission", "retry_matched"
                    return "uncertain", "retry_" + (retry_reason if retry_label == "uncertain" else "other_header")
                # The native reader skips the compass whenever it sees any panel
                # text. Only peripheral rows may proceed to disappearance checks.
                if reason != "header_count" or any(
                    (x < 650 and 0 <= y <= 115) or (x < 650 and 140 <= y <= 300)
                    or re.search(r"accept|declin|contract|shared|party|invit|mission", text)
                    for x, y, text in rows
                ):
                    return label, reason
            # A few isolated background edges can occur on a clear HUD. Require
            # sparse title edges AND a quiet accept-button column before rearming.
            obstruction = clear_panel_obstruction(panel)
            if obstruction:
                return "uncertain", obstruction
            if rows:
                with frame.crop((0, 0, 980, 92)) as compass:
                    bearings_read, _ = read_regions(compass)
        if any(text in BEARINGS for _, _, text in bearings_read):
            return "no_prompt", "clear_hud"
        return "uncertain", "bearing_missing"


class LivePromptOCR(WindowsPromptOCR):
    """Exact mission title for live actions; retain the existing party reader."""

    def __init__(self, title_reader=None):
        if title_reader is None:
            from mission_title_ocr import MissionTitleOCR
            title_reader = MissionTitleOCR()
        self.title_reader = title_reader

    def close(self):
        self.title_reader.close()

    def classify_enabled(self, frame, enabled, waiting_for_clear, *, mission_cleared=False):
        if "shared_mission" not in enabled:
            return self.classify(frame)
        client = frame.info.get("mission_client_size")
        if client is None and frame.size == (980, 525):
            # Existing callers can still supply the original cropped 4K viewport.
            return self._mission_region(frame, VIEWPORT, enabled, waiting_for_clear, (3840, 2160), mission_cleared)
        if client is None:
            client = frame.size
            with frame.crop(mission_viewport_bounds(client)) as region:
                return self._mission_viewport(region, client, enabled, waiting_for_clear, mission_cleared)
        return self._mission_viewport(frame, client, enabled, waiting_for_clear, mission_cleared)

    def _mission_viewport(self, frame, client, enabled, waiting_for_clear, mission_cleared):
        left, top, right, bottom = mission_viewport_bounds(client)
        if frame.size != (right-left, bottom-top):
            raise ValueError("Mission capture dimensions disagree with client")
        return self._mission_region(frame, MISSION_VIEWPORT, enabled, waiting_for_clear, client, mission_cleared)

    def _mission_region(self, frame, bounds, enabled, waiting_for_clear, client, mission_cleared):
        title_scale = .75 if client[1] <= 1440 else 1
        with _mission_crop(frame, bounds, MISSION_TITLE_BOX, title_scale) as title:
            rows = self.title_reader.read(title)
            if reads_contract_title(rows, title_scale):
                self.last_reason = "mission_title"
                return "shared_mission"
            busy_title = False
            if waiting_for_clear and not rows:
                with title.convert("L") as gray:
                    edges = np.abs(np.diff(np.asarray(gray, dtype=np.int16), axis=1))
                    busy_title = (edges >= 32).sum(axis=1).max() >= 8
                    if busy_title and not mission_cleared:
                        self.last_reason = "title_edges"
                        return "uncertain"

        # The older HUD can draw decoration across the title. Reuse its narrow
        # strip retry only for the known damaged-header and mission-marker pair.
        panel_rows = [(max(bounds[0], MISSION_TITLE_BOX[0]) - PANEL[0] + x / title_scale,
                       MISSION_TITLE_BOX[1] - PANEL[1] + y / title_scale, text)
                      for x, y, text in rows]
        if damaged_mission(panel_rows):
            with _mission_crop(frame, bounds, PANEL) as panel, panel.convert("RGB") as rgb, mission_strips(rgb) as strips:
                retry = [(x, y, plain_text(text)) for x, y, text in self.title_reader.read(strips)]
            if match_panel(retry) == "shared_mission":
                self.last_reason = "mission_title_retry"
                return "shared_mission"
            self.last_reason = "mission_retry_unconfirmed"
            return "uncertain"

        reason = "mission_band_empty" if not rows else "mission_other_text"
        headings = sum(contract_heading(text) for _, _, text in rows)
        if headings:
            reason = "mission_duplicate_title" if headings > 1 else "mission_conflicting_text"
        elif any("contract shared" in text or re.search(r"\b(party|invitation|invite)\b", text)
                 for _, _, text in rows):
            # Do not crop a conflicting invitation, chat prefix or near match
            # down to a seemingly valid heading.
            reason = "mission_conflicting_text"
        elif not waiting_for_clear or mission_cleared:
            # A busy background can make the wide pass return no usable line.
            # Read the original slot independently, on the same captured frame.
            with _mission_crop(frame, bounds, MISSION_TITLE_SLOT) as slot, slot.convert("L") as gray:
                low, high = gray.getextrema()
                if high - low >= 32:
                    narrow = self.title_reader.read(slot)
                    if reads_contract_title(narrow):
                        self.last_reason = "mission_title_slot"
                        return "shared_mission"
                    reason = "mission_slot_unconfirmed"

        if busy_title:
            self.last_reason = "title_edges"
            return "uncertain"
        if "party_invitation" in enabled and client == (3840, 2160):
            with _mission_crop(frame, bounds, VIEWPORT) as party_view:
                label = self.classify(party_view)
            if label == "shared_mission" or (label == "no_prompt" and rows):
                # The mission rule has already evaluated this frame.
                self.last_reason = "mission_title_missing"
                return "uncertain"
            return label

        self.last_reason = reason
        if rows or not waiting_for_clear:
            return "uncertain"
        with _mission_crop(frame, bounds, PANEL) as panel:
            obstruction = clear_panel_obstruction(panel)
        if obstruction:
            self.last_reason = obstruction
            return "uncertain"
        with _mission_crop(frame, bounds, COMPASS) as compass:
            bearings = self.title_reader.read(compass)
        if any(text in BEARINGS for _, _, text in bearings):
            self.last_reason = "clear_hud"
            return "no_prompt"
        self.last_reason = "bearing_missing"
        return "uncertain"

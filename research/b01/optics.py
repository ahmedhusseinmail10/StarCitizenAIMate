import cv2
import numpy as np
TARGET = 'RSI PERSEUS'

def crop(im, box):
    x, y, right, bottom = box
    return im[y:bottom, x:right]


def mask(im, p):
    b, g, r = cv2.split(im.astype(np.int16))
    c = p["cyan"]
    return (((b-r > c["b_minus_r"]) & (g-r > c["g_minus_r"]) &
             (b > c["b_min"]) & (g > c["g_min"])) * 255).astype(np.uint8)


def peaks(im, template, minimum, limit=12):
    if any(a < b for a, b in zip(im.shape, template.shape)):
        return []
    scores = cv2.matchTemplate(im, template, cv2.TM_CCOEFF_NORMED)
    h, w = template.shape
    found = []
    for _ in range(limit):
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < minimum:
            break
        found.append(([x, y, x+w, y+h], round(score, 4)))
        # Suppress duplicate responses from the same anchor.
        scores[max(0,y-h//2):y+h//2+1, max(0,x-w//2):x+w//2+1] = -1
    return found


def cells(x, y, p):
    edges = p["range_cells"]
    top, bottom = p["range_y"]
    return [[x+a,y+top,x+b,y+bottom] for a,b in zip(edges,edges[1:])]


class Reader:
    def __init__(self, source, p):
        self.p = p
        self.bank = {}
        self.calibration_hashes = {}
        for index, x, y, transcription in p["calibration"]:
            im, meta = source.frame(index)
            self.calibration_hashes[str(index)] = meta["image_sha256"]
            ink = mask(im,p)
            if index == p["template_index"]:
                self.name = crop(ink,p["name_box"]).copy()
                self.chevron = crop(ink,p["chevron_box"]).copy()
            for char, box in zip(transcription,cells(x,y,p),strict=True):
                tile = cv2.resize(crop(ink,box),(18,24),interpolation=cv2.INTER_NEAREST)
                self.bank.setdefault(char,[]).append(tile)

    def read_range(self, ink, boxes):
        chars = []
        for pos, box in enumerate(boxes):
            tile = crop(ink,box)
            if tile.shape != (box[3]-box[1],box[2]-box[0]) or not tile.any():
                return None
            tile = cv2.resize(tile,(18,24),interpolation=cv2.INTER_NEAREST)
            n = self.p["glyph_shift"]
            padded = cv2.copyMakeBorder(tile,n,n,n,n,cv2.BORDER_CONSTANT,value=0)
            scores = sorted(((max(float(cv2.matchTemplate(padded,t,cv2.TM_CCORR_NORMED).max())
                                  for t in samples), char) for char,samples in self.bank.items()),reverse=True)
            (score,char),(second,_) = scores[:2]
            if score < self.p["glyph_min"] or score-second < self.p["glyph_margin"]:
                return None
            expected = {3: ".", 5: "m"}.get(pos)
            if (expected is None and not char.isdigit()) or (expected is not None and char != expected):
                return None
            chars.append(char)
        return "".join(chars)

    def observe(self, im):
        p = self.p
        ink = mask(im,p)
        names = peaks(ink,self.name,p["name_min"])
        obs = dict(state="unknown", reason="name_missing", name_hits=names,
                   range_text=None, marker_hits=[], marker_point=None)
        if len(names) != 1:
            if names:
                obs.update(state="conflict",reason="multiple_name_anchors")
            return obs
        (x,y,right,_),_ = names[0]
        boxes = cells(x,y,p)
        obs["name_text"] = TARGET
        obs["range_box"] = [boxes[0][0],boxes[0][1],boxes[-1][2],boxes[-1][3]]
        obs["range_text"] = self.read_range(ink,boxes)
        cx = (x+right)//2
        left,top = max(0,cx-p["marker_dx"]),max(0,y-p["marker_above"][1])
        roi = ink[top:max(0,y-p["marker_above"][0]),left:cx+p["marker_dx"]]
        for (a,b,c,d),score in peaks(roi,self.chevron,p["chevron_min"]):
            obs["marker_hits"].append(([left+a,top+b,left+c,top+d],score))
        return obs

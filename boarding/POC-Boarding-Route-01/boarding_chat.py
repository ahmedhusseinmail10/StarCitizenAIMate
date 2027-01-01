"""One-shot F12 for visible Star Citizen chat messages at the start of boarding."""
from functools import lru_cache
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def global_tag():
    with Image.open(Path(__file__).with_name("global-chat-tag.png")) as im:
        return np.asarray(im.convert("L")).copy()


def chat_rows(image):
    """Locate multiple cyan [GLOBAL] tags with adjacent sender/message lettering."""
    w, h = image.size
    scale = 960 / w
    top = round(h * .16)
    crop = image.crop((0,top,round(w*.31),round(h*.84)))
    crop = crop.resize((round(crop.width*scale),round(crop.height*scale)), Image.Resampling.LANCZOS)
    rgb = np.asarray(crop.convert("RGB"),dtype=np.int16)
    gray = np.asarray(crop.convert("L"))
    matches = []
    for zoom in (.88,1.,1.12):
        tag = cv2.resize(global_tag(),None,fx=zoom,fy=zoom)
        th, tw = tag.shape
        scores = cv2.matchTemplate(gray[:,:112],tag,cv2.TM_CCOEFF_NORMED)
        peaks = cv2.dilate(scores,np.ones((7,7),np.uint8))
        for y,x in zip(*np.where((scores==peaks) & (scores>=.78))):
            red, green, blue = rgb[y:y+th,x:x+tw].transpose(2,0,1)
            cyan = (blue>red+18) & (green>red+14) & (green>86)
            letters = gray[y:y+th,x+tw:x+tw+60]
            if cyan.mean() < .17 or np.percentile(letters,90)-float(np.percentile(letters,20)) < 35:
                continue
            matches.append((int(x),int(y)))
    # Multiple zoom levels can identify the same tag. Require separate
    # left-aligned message rows, as in the retained hangar recording.
    return sorted({(x,y) for x,y in matches if any(
        abs(x-other_x)<=3 and 8<=abs(y-other_y)<=105 for other_x,other_y in matches)})


def hide_open_chat(run, stream, image):
    """Return True if F12 was sent. The caller must then acquire a new scene."""
    from route import live
    first = chat_rows(image)
    if not first:
        return False
    stamp, second_image = live(run,stream)
    second = chat_rows(second_image)
    if not second:
        return False
    # Both captures must have the chat at the same screen location.
    if not any(abs(x-xx)<=3 and abs(y-yy)<=3 for x,y in first for xx,yy in second):
        return False
    if time.monotonic() - stamp >= .30:
        return False
    run.port.pulse("F12",stamp)
    blank = 0
    for _ in range(4):
        if run.port.cancel.wait(.18):
            run.port.check()
        _, after = live(run,stream)
        blank = 0 if chat_rows(after) else blank+1
        if blank>=2:
            run.log("CHAT","F12 sent once; chat messages are no longer visible")
            return True
    run.log("CHAT","F12 sent once; chat messages may still be visible")
    return True

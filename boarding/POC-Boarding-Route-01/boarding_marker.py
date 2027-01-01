from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps
from marker20 import Reader, match, meters


def color_distance(image, box, ocr):
    left, top, right, bottom = box
    # OCR sometimes returns the letters without their outer glow.
    missing_height=max(0,round(image.width*28/3840)-(bottom-top))
    bottom+=missing_height//2
    top-=missing_height-missing_height//2
    patch = image.crop((max(0,left-16), bottom-1, min(image.width,right+16),
                        min(image.height,bottom+max(48,round(1.6*(bottom-top))))))
    rgb = np.asarray(patch.convert("RGB"), dtype=np.int16)
    def read_channel(channel):
        gray = Image.fromarray(channel.clip(0,255).astype(np.uint8))
        gray = ImageOps.invert(ImageOps.autocontrast(gray))
        scaled = gray.resize((gray.width*3, gray.height*3), Image.Resampling.BICUBIC)
        return meters(ocr.words(scaled), *scaled.size)

    def threshold(ink):
        return (ink > .34 * ink.max()).astype(np.uint8) * 255

    green_ink = (rgb[:,:,1] - rgb[:,:,0]).clip(0,255).astype(np.uint8)
    green = read_channel(green_ink)
    if green is None:
        green = read_channel(threshold(green_ink))
    if green is None:
        return None

    blue = read_channel(rgb[:,:,2])
    if blue is None:
        # A white stripe through the range merges with the glyphs in raw blue.
        # Subtract the neutral background before reading the blue HUD lettering.
        blue_ink = (rgb[:,:,2] - rgb[:,:,0]).clip(0,255).astype(np.uint8)
        blue = read_channel(blue_ink)
        if blue is None:
            blue = read_channel(cv2.GaussianBlur(blue_ink,(3,3),.7))
        if blue is None:
            blue = read_channel(threshold(blue_ink))
    return green if green == blue else None


class BoardingMarkerReader(Reader):
    def read(self, image, ret, ocr):
        # Fast path still re-identifies the ship name in every fresh frame.
        if self.box is not None and self.template is not None:
            l,t,r,b = self.box
            region = (max(0,l-145),max(0,t-100),min(image.width,r+145),min(image.height,b+100))
            if region[2]-region[0]>=self.template.shape[1] and region[3]-region[1]>=self.template.shape[0]:
                box = match(region,image.convert("L"),self.template)
                if box is not None:
                    result = self.color_read(image,box,ocr)
                    if result is not None:return result
        original = super().read(image,ret,ocr)
        if self.box is not None and self.reason.startswith(("named OCR;", "fresh name-template match;")):
            result = self.color_read(image,self.box,ocr)
            if result is not None:return result
        if original is None and (self.box is None or "0 exact names" in self.reason):
            box = saved_name_box(image)
            if box is not None:
                result = self.color_read(image, box, ocr)
                if result is not None:
                    self.template = np.array(image.convert("L").crop(box))
                    self.reason = f"RSI Perseus name matched reference; two colour reads: {result[2]:.1f} m"
                    return result
        return original

    def color_read(self,image,box,ocr):
        value = color_distance(image,box,ocr)
        if value is None:return None
        self.box = box
        self.reason = f"fresh ship name and two colour reads: {value:.1f} m"
        l,t,r,b = box
        return (l+r)/(2*image.width),(t+b)/(2*image.height),value


@lru_cache(1)
def reference_name():
    with Image.open(Path(__file__).with_name("AIMate-boarding-rm7fju2m-range.png")) as ref:
        return cyan_letters(ref.crop((2301,866,2451,894)))


def cyan_letters(im):
    rgb = np.asarray(im.convert("RGB"), dtype=np.int16)
    return np.minimum(rgb[:,:,1]-rgb[:,:,0], rgb[:,:,2]-rgb[:,:,0]).clip(0,255).astype(np.uint8)


def saved_name_box(im):
    # Match the whole ship name, independently of OCR. A blue waypoint alone
    # is insufficient. The caller still requires the distance below the name.
    w, h = im.size
    left, top, right, bottom = round(.16*w), round(.04*h), round(.84*w), round(.92*h)
    ink = cyan_letters(im.crop((left,top,right,bottom)))
    ref = reference_name()
    scale = w / 3840
    size = (max(1,round(ref.shape[1]*scale)), max(1,round(ref.shape[0]*scale)))
    if min(size)<5 or ink.shape[0]<size[1] or ink.shape[1]<size[0]:return None
    ref = cv2.resize(ref,size,interpolation=cv2.INTER_AREA)
    scores = cv2.matchTemplate(ink,ref,cv2.TM_CCOEFF_NORMED)
    _, peak, _, (x,y) = cv2.minMaxLoc(scores)
    if peak < .80:return None
    scores[max(0,y-size[1]//2):y+size[1]//2+1,max(0,x-size[0]//2):x+size[0]//2+1] = -1
    if peak-float(scores.max()) < .07:return None
    return left+x, top+y, left+x+size[0], top+y+size[1]

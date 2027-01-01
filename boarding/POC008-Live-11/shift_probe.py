"""A stateless fallback for a single platform. Coordinates always refer to the input image."""
from PIL import Image

PLATFORM="elevator_platform"

def overlap(a,b):
    def area(r):
        return max(0,r[2]-r[0])*max(0,r[3]-r[1])
    joint=area((max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])))
    return joint/(area(a)+area(b)-joint) if joint else 0.

def shifted_hit(infer,image,dx,dy):
    w,h=image.size
    view=Image.new("RGB",(w,h))
    view.paste(image,(dx,dy))
    hits=[row for row in infer(view) if row["label"]==PLATFORM]
    if len(hits)!=1:return None
    hit=hits[0]
    a,b,c,d=hit["xyxy"]
    # Reject boxes touching either clipped border or artificial padding.
    box=[a-dx/w,b-dy/h,c-dx/w,d-dy/h]
    if not (0<a<c<1 and 0<b<d<1 and 0<box[0]<box[2]<1 and 0<box[1]<box[3]<1):
        return None
    return dict(hit,xyxy=box)

def with_shift_consensus(infer):
    def detect(image):
        first=infer(image)
        if any(d["label"]==PLATFORM for d in first):
            return first
        unit=max(image.size)/320
        dx,dy=max(1,round(4*unit)),max(1,round(2*unit))
        a=shifted_hit(infer,image,dx,dy)
        if a is None:return first
        b=shifted_hit(infer,image,-dx,-dy)
        if b is None or overlap(a["xyxy"],b["xyxy"])<.60:return first
        return first+[max((a,b),key=lambda row:row["score"])]
    return detect

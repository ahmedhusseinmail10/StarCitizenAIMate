"""Supply optical evidence to the abstaining sequence contract."""
import cv2
import numpy as np


def observe(sequence, reader, optics, image, **clock):
    try:
        return _observe(sequence, reader, optics, image, **clock)
    except BaseException:
        # Clear both prior and partially published evidence before propagating failure.
        sequence.invalidate("adapter_failure")
        raise


def _observe(sequence, reader, optics, image, **clock):
    h,w = image.shape[:2]
    if image.dtype != np.uint8 or image.shape != (h,w,3):
        raise ValueError("expected decoded uint8 BGR")
    evidence = reader.observe(image)
    names = evidence["name_hits"]
    hits = None
    rivals = []
    region = None
    omitted = 0
    if len(names)==1:
        (x,y,right,_),_ = names[0]
        center = (x+right)//2
        p = reader.p
        region = [max(0,center-p["marker_dx"]),max(0,y-p["marker_above"][1]),
                  min(w,center+p["marker_dx"]),max(0,y-p["marker_above"][0])]
        a,b,c,d = region
        if c-a>=reader.chevron.shape[1] and d-b>=reader.chevron.shape[0]:
            hits = [box for box,_ in evidence["marker_hits"]]
            # Preserve other cyan components as possible distractors. Thresholds are
            # diagnostic bounds only; dropped fragments and NMS preclude completeness.
            ink = optics.mask(image[b:d,a:c],p)
            _,_,stats,_ = cv2.connectedComponentsWithStats(ink)
            for dx,dy,bw,bh,area in stats[1:]:
                if area<4:
                    continue
                box = [a+int(dx),b+int(dy),a+int(dx+bw),b+int(dy+bh)]
                if any(left<=box[0] and top<=box[1] and right>=box[2] and bottom>=box[3]
                       for left,top,right,bottom in hits):
                    continue
                if len(rivals)<64:
                    rivals.append(box)
                else:
                    omitted += 1
    out = sequence.step(**clock, pixels=image.tobytes(),size=(w,h),
                        name=evidence.get("name_text"),distance=evidence.get("range_text"),
                        chevrons=hits,rivals=rivals)
    details = dict(name_hits=names, range_box=evidence.get("range_box"),search_region=region,
                   chevron_hits=evidence["marker_hits"],other_components_omitted=omitted,
                   name_scan_ambiguous=len(names)>1)
    if len(names)>1:
        out.update(state="conflict",reason="multiple_name_anchors")
    sequence.diagnostic.update(details)
    out["diagnostics"].update(details)
    return out

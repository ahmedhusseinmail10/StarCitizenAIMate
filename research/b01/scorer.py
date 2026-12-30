"""Score ordered predictions against caller-supplied custody pins."""
from collections import Counter
import hashlib
import json
import math


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def checked(data, pin):
    require(hashlib.sha256(data).hexdigest()==pin,"unsealed custody input")
    return json.loads(data.decode("utf-8-sig"))


def valid_box(box):
    x,y,r,b = box
    return all(type(v) is int for v in box) and 0<=x<r<=3840 and 0<=y<b<=2160


def overlap(a,b):
    return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]


def score(inventory_bytes, key_bytes, predictions, *, inventory_pin, key_pin, release_pin):
    inv = checked(inventory_bytes, inventory_pin)
    key = checked(key_bytes, key_pin)
    require(key["inventory_sha256"]==inventory_pin and key["kind"]=="synthetic-adjudicated",
            "key inventory binding")
    stream = inv["ordered_frames"]
    require(len(stream)>0 and len(stream)==len(predictions),"incomplete run")
    seen = set()
    previous = {}
    for ref,row in zip(stream,predictions,strict=True):
        sid,i,h = ref
        require(type(i) is int and i>previous.get(sid,-1) and (sid,i) not in seen,"inventory order")
        previous[sid] = i
        seen.add((sid,i))
        require([row["source_sha256"],row["frame_index"],row["image_sha256"]]==ref
                and type(row["frame_index"]) is int and row["freeze_sha256"]==release_pin,
                "wrong frame, order, provenance or freeze")
        state,point = row["state"],row["marker_point"]
        require(state in ("candidate","unknown","conflict") and (state=="candidate")==(point is not None),
                "invalid decision")
        if point is not None:
            require(len(point)==2 and all(type(v) in (int,float) and math.isfinite(v) for v in point)
                    and 0<=point[0]<3840 and 0<=point[1]<2160, "invalid marker point")

    counts = Counter()
    cursor = 0
    ids = set()
    for e in key["encounters"]:
        a,b = e["first_ordinal"],e["last_ordinal"]
        require(e["id"] not in ids and a==cursor and a<=b<len(stream) and
                all(row[0]==stream[a][0] for row in stream[a:b+1]),"bad encounter partition")
        ids.add(e["id"])
        anchor = min(a+1,b)
        require(e["anchor"]==stream[anchor],"anchor mismatch")
        cursor = b+1
        row = predictions[anchor]
        state,point,truth = row["state"],row["marker_point"],e["truth"]
        require(truth in ("match","no_match","unresolvable"),"bad truth")
        rivals = e["unresolved_rivals"]
        require(all(valid_box(box) for box in rivals),"invalid rival boxes")
        if truth=="match":
            box = e["correct_box"]
            require(valid_box(box),"invalid correct box")
            if any(overlap(box,rival) for rival in rivals):
                truth = "unresolvable"
                counts["overlap_unresolved"] += 1
        counts[truth] += 1
        counts[state] += 1
        if truth=="match":
            if point is None:
                counts["miss_abstained"] += 1
            else:
                x,y = point
                inside = box[0]<=x<box[2] and box[1]<=y<box[3]
                name_ok = row.get("name_text")==e["name"]
                counts["correct" if inside and name_ok else "miss_assigned"] += 1
                counts["wrong_object"] += int(not inside)
                counts["exact_name_range_marker"] += int(inside and name_ok and row.get("range_text")==e["range"])
        elif truth=="no_match":
            counts["false_association" if point is not None else "no_match_abstained"] += 1
        else:
            counts["unresolvable_assigned" if point is not None else "unresolvable_abstained"] += 1
    require(cursor==len(stream),"missing encounter coverage")
    return dict(counts)

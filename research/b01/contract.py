"""Synthetic sequence and diagnostic lifetime."""
from copy import deepcopy
import hashlib
import math
import re


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Sequence:
    """Events carry decoded BGR bytes, never an untrusted claimed content hash."""
    TTL = 0.8

    def __init__(self):
        self.epoch = 0
        self.context = None
        self.last = None
        self.pending = None
        self.diagnostic = None
        self.reason = "start"

    def reset(self, reason):
        self.epoch += 1
        self.last = self.pending = self.diagnostic = None
        self.reason = reason

    def invalidate(self, reason):
        """Discard current evidence immediately, retaining the sample-order watermark."""
        watermark = self.last
        self.reset(reason)
        self.last = watermark

    def stop(self):
        """Stop the current epoch even if the replay clock is paused."""
        self.invalidate("stop")

    def at(self, source, profile, t):
        if self.context != (source,profile):
            self.reset("source_or_profile_change")
            self.context = (source,profile)
        try:
            valid = math.isfinite(t) and t >= 0
        except (TypeError, ValueError, OverflowError):
            self.invalidate("bad_time")
            raise
        if not valid:
            self.reset("bad_time")
            raise ValueError("bad clock")
        if self.last:
            if t < self.last[2]:
                watermark = self.last
                self.reset("clock_rewind")
                self.last = watermark
                raise ValueError("explicit seek required")
            if t >= self.last[2] + self.TTL:
                # Preserve ordering watermarks even after evidence expires.
                watermark = self.last
                if self.diagnostic is not None or self.pending is not None:
                    self.reset("expiry")
                    self.last = watermark
        return deepcopy(self.diagnostic)

    def step(self, *, source, profile, ordinal, frame, t, pixels, size, name, distance,
             chevrons, rivals, seek=False):
        if seek:
            self.reset("explicit_seek")
        self.at(source,profile,t)
        try:
            require(type(ordinal) is int and type(frame) is int and min(ordinal,frame)>=0,
                    "invalid index")
            if self.last:
                i,f,old_t = self.last
                require(ordinal>i and frame>f and t>old_t,"duplicate or out-of-order sample")
                if ordinal != i+1:
                    self.reset("gap")
            width,height = size
            require(type(pixels) is bytes and min(width,height)>0 and
                    len(pixels)==width*height*3, "decoded BGR pixels required")
            digest = hashlib.sha256(pixels).hexdigest()
            def valid_box(box):
                x,y,right,bottom = box
                return all(type(v) is int for v in box) and 0<=x<right<=width and 0<=y<bottom<=height
            if distance is not None:
                require(isinstance(distance,str) and re.fullmatch(r"[0-9]{3}\.[0-9]m",distance),
                        "invalid range transcription")
            for box in ([] if chevrons is None else chevrons) + rivals:
                require(valid_box(box),"invalid hypothesis box")
        except (ValueError, TypeError, OverflowError):
            watermark = self.last
            self.reset("rejected_sample")
            self.last = watermark
            raise
        search = ("skipped" if chevrons is None else "hits" if chevrons else "searched_empty")
        hits = chevrons or []
        point = None
        stable = False
        conflict = len(hits)>1 or bool(rivals)
        reason = "rivals_present" if conflict else "unresolved_ownership"
        if not conflict and name=="RSI PERSEUS" and distance and len(hits)==1:
            a,b,c,d = hits[0]
            point = ((a+c)//2,(b+d)//2)
            prev = self.pending
            if prev:
                old_digest,old_point,old_range,old_size = prev
                stable = (old_digest!=digest and old_size==size and math.dist(point,old_point)<=15
                          and abs(float(distance[:-1])-old_range)<=10)
                if old_digest==digest:
                    reason = "repeated_decoded_pixels"
            self.pending = (digest,point,float(distance[:-1]),size)
        else:
            self.pending = None
        self.last = ordinal,frame,t
        self.diagnostic = dict(source=source, profile=profile, ordinal=ordinal, frame=frame,
                               seconds=t, epoch=self.epoch, reset=self.reason, size=size,
                               pixels_sha256=digest, name=name, range_text=distance,
                               chevron_search=search, chevron_boxes=deepcopy(hits),
                               rival_boxes=deepcopy(rivals), rival_coverage="unverified",
                               raw_point=point, repeated_geometry=stable, expires=t+self.TTL)
        self.reason = None
        return dict(state="conflict" if conflict else "unknown",reason=reason,marker_point=None,
                    diagnostics=deepcopy(self.diagnostic))

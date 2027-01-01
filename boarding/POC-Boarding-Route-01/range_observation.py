"""OCR adapter for a named range after a measured forward hold."""
import re

DISTANCE = re.compile(r"(?P<prefix>\u2014-?|\*-?)?(?P<number>[0-9]{1,3}[.,][0-9])[mM]")

def maximum_range_change(held_ms, measured_rate=None):
    # Allow the initial maximum-speed calibration, then narrow the envelope
    # with the most recent measured closure. Account for HUD rounding/latency.
    rate = 9.0 if measured_rate is None else min(10.0,max(6.0,measured_rate*1.4+1))
    return 1 + rate * held_ms / 1000


class StepRangeOCR:
    def __init__(self, reader, previous, held_ms, measured_rate=None):
        self.reader = reader
        self.previous = previous
        self.max_change = maximum_range_change(held_ms,measured_rate)
        self.raw = []

    def words(self, image):
        rows = self.reader.words(image)
        result = []
        for row in rows:
            token = row["word"].strip()
            match = DISTANCE.fullmatch(token)
            if match:
                value = float(match["number"].replace(",", "."))
                self.raw.append(token)
                # Reject truncated readings here so the original reader can still
                # try its other image treatments on this frame.
                if not -.35 <= round(self.previous-value, 8) <= self.max_change:
                    continue
                row = dict(row, word=match["number"]+"m")
            result.append(row)
        return result


class RangeConsensus:
    """Two independently captured, stationary named-range readings before dispatch."""
    def __init__(self):
        self.anchor=None

    def clear(self):
        self.anchor=None

    def feed(self,seq,stamp,received,position,value,pixels):
        from consensus30 import stationary
        previous=self.anchor
        self.anchor=None
        if position is None or value is None or not 0<=received-stamp<.35:
            return None
        self.anchor=(seq,stamp,position,value,pixels)
        if previous is None:return None
        old_seq,old_stamp,old_position,old_value,old_pixels=previous
        if (seq>old_seq and 0<stamp-old_stamp<=6 and abs(value-old_value)<=.15
                and max(abs(a-b) for a,b in zip(position,old_position))<=.009
                and stationary(old_pixels,pixels)):
            return (value+old_value)/2
        return None

"""Keep the guarded window stream current while looking around the upper landing."""
from contextlib import contextmanager

from game_reference import WindowReference
from policy import Halt
from vision import Capture, bounds, client_rect


class TurnCapture(Capture):
    def read(self, cancel):
        if cancel.is_set():
            raise Halt("Stopped during upper-landing capture")
        if self.ref is None:
            rect, _ = bounds(self.source, self.hud)
            width, height = rect[2:]
            sample_width = min(width, 1920)
            size = (sample_width, round(height * sample_width / width))
            self.ref = WindowReference(self.source.hwnd, client_rect(self.source.hwnd),
                                       rect, output_size=size)
        frame = super().read(cancel)
        if cancel.is_set():
            raise Halt("Stopped during upper-landing capture")
        return frame


@contextmanager
def for_turn(stream):
    if type(stream) is not Capture:
        # Replays supply their own recorded stream.
        yield stream
        return
    # Release the large raw screenshot pipe before opening the smaller one.
    # The original reader can reacquire a native-size stream on its next read.
    stream.close()
    stream.ref = None
    upper = TurnCapture(stream.source, stream.hud)
    try:
        yield upper
    finally:
        upper.close()

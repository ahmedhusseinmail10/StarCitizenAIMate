"""Exercise the English OCR transport with generated pixels and a process double."""
from io import BytesIO
from pathlib import Path
import sys
import threading

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mission_title_ocr as ocr


def reply(data):
    return len(data).to_bytes(4, "little") + data


class Helper:
    def __init__(self, responses):
        self.stdin = BytesIO()
        self.stdout = responses
        self.returncode = None
        self.waited = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = 1

    def wait(self, timeout):
        assert self.returncode is not None
        self.waited = True


def test_reuse_empty_response_and_reopen(monkeypatch):
    children = []

    def spawn(args, **kwargs):
        assert args == [str(ocr.HELPER), "--title-stream"]
        child = Helper(BytesIO(reply(b"4\t3\t  Mission   Sharing \r\n") + reply(b"")))
        children.append(child)
        return child

    monkeypatch.setattr(ocr.subprocess, "Popen", spawn)
    reader = ocr.MissionTitleOCR()
    reader.close()
    assert not children
    with Image.new("RGB", (100, 20)) as crop:
        assert reader.read(crop) == [(4, 3, "mission sharing")]
        assert reader.read(crop) == []
        assert len(children) == 1
        image = ocr.bmp_bytes(crop)
        assert children[0].stdin.getvalue() == reply(image) * 2
        reader.close()
        reader.close()
        assert reader.read(crop) == [(4, 3, "mission sharing")]
        reader.close()
    assert len(children) == 2
    assert all(c.waited and c.stdin.closed and c.stdout.closed for c in children)


@pytest.mark.parametrize("wire", [
    b"", b"\x02\x00", b"\x02\x00\x00\x00x", (256 * 1024 + 1).to_bytes(4, "little"),
    reply(b"0\t0\t\xff"), reply(b"10\t0\tmission sharing"), reply(b"0\t-1\ttext"),
    reply(b"0\t0\t   "), reply(b"oops"), reply(b"x\t3\ttext"),
])
def test_invalid_reply_retires_owned_child(monkeypatch, wire):
    child = Helper(BytesIO(wire))
    monkeypatch.setattr(ocr.subprocess, "Popen", lambda *args, **kwargs: child)
    reader = ocr.MissionTitleOCR()
    with Image.new("RGB", (10, 10)) as crop, pytest.raises((OSError, ValueError)):
        reader.read(crop)
    reader.close()
    assert child.waited and child.stdin.closed and child.stdout.closed


def test_timeout_releases_blocked_exchange(monkeypatch):
    ended = threading.Event()

    class Stalled(BytesIO):
        def read(self, size):
            assert ended.wait(5)
            return b""

    child = Helper(Stalled())
    monkeypatch.setattr(ocr.subprocess, "Popen", lambda *args, **kwargs: child)
    original_kill = child.kill

    def kill():
        original_kill()
        ended.set()

    monkeypatch.setattr(child, "kill", kill)
    reader = ocr.MissionTitleOCR()
    with Image.new("RGB", (10, 10)) as crop, pytest.raises(OSError, match="timed out"):
        reader.read(crop)
    reader.close()
    assert child.waited and child.stdin.closed and child.stdout.closed


def test_unconfirmed_exit_keeps_exact_child_until_close_succeeds(monkeypatch):
    child = Helper(BytesIO(reply(b"")))
    children = []

    def spawn(*args, **kwargs):
        children.append(child)
        return child

    monkeypatch.setattr(ocr.subprocess, "Popen", spawn)
    reader = ocr.MissionTitleOCR()
    with Image.new("RGB", (10, 10)) as crop:
        assert reader.read(crop) == []
        with monkeypatch.context() as m:
            def no_kill():
                raise OSError("termination failed")
            def no_exit(timeout):
                raise ocr.subprocess.TimeoutExpired("helper", timeout)
            m.setattr(child, "kill", no_kill)
            m.setattr(child, "wait", no_exit)
            with pytest.raises(OSError, match="confirm"):
                reader.close()
            with pytest.raises(OSError, match="unconfirmed"):
                reader.read(crop)
        reader.close()
    assert children == [child]
    assert child.waited and child.stdin.closed and child.stdout.closed


@pytest.mark.parametrize("fault", ["shutdown", "reader_close", "broken_writer"])
def test_stream_and_executor_cleanup(monkeypatch, fault):
    class CloseFails(BytesIO):
        def close(self):
            super().close()
            if fault == "broken_writer":
                raise BrokenPipeError()
            raise OSError("cleanup failed")

    child = Helper(CloseFails(reply(b"")) if fault == "reader_close" else BytesIO(reply(b"")))
    if fault == "broken_writer":
        child.stdin = CloseFails()
    monkeypatch.setattr(ocr.subprocess, "Popen", lambda *args, **kwargs: child)
    reader = ocr.MissionTitleOCR()
    with Image.new("RGB", (10, 10)) as crop:
        assert reader.read(crop) == []
    with monkeypatch.context() as m:
        if fault == "shutdown":
            def failed_shutdown(wait):
                raise RuntimeError("shutdown failed")
            m.setattr(reader._io, "shutdown", failed_shutdown)
        if fault == "broken_writer":
            reader.close()  # Known exit and already closed writer.
        else:
            with pytest.raises(OSError, match="finish"):
                reader.close()
    assert child.waited and child.stdin.closed and child.stdout.closed
    reader.close()

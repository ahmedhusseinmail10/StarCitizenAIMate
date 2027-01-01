"""No test uses a real input emitter, foreground window or game."""
import ctypes as C
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from runtime_game_actions import GameActions, WindowsGamePort, MouseInput

GAME = (55,71,90,1.5)


class Port:
    def __init__(self):
        self.target = GAME
        self.keys = set()
        self.events = []
        self.idle = 60000

    def foreground(self): return self.target
    def held(self,k): return k in self.keys
    def idle_ms(self): return self.idle
    def capture_example(self,target,label): self.events.append(("sample",target,label))
    def move(self,target,dx): self.events.append(("move",target,dx))


@pytest.fixture
def host():
    port = Port()
    clock = [0.]
    actions = GameActions(port,lambda:clock[0])
    def at(t):
        clock[0] = t
        actions.tick()
    return actions,port,at


def test_activity_idle_focus_rebase_and_stop(host):
    a,p,at = host
    at(0); at(90); assert not p.events
    a.keep_active(True); at(91); at(150.9); assert not p.events
    p.target=None; at(151); assert "Paused" in a.activity_status
    p.target=GAME; at(152); at(211.9); assert not p.events
    p.idle=59999; at(212); assert not p.events
    p.idle=60000; at(213); at(213.1); at(273)
    assert p.events==[("move",GAME,1),("move",GAME,-1)]
    a.stop(); at(900); assert len(p.events)==2


def test_f8_capture_requires_new_edge_and_explicit_training(host):
    a,p,at = host
    p.keys.add(0x77)
    at(0)
    p.target = None
    a.train_party("shared_mission")
    at(1)
    p.target = GAME
    at(2)
    assert not p.events
    p.keys.clear()
    at(3)
    p.keys.add(0x77)
    at(4)
    at(5)
    assert p.events == [("sample", GAME, "shared_mission")]


@pytest.mark.parametrize("reason", ["stop", "cancel", "focus", "replaced", "escape"])
def test_training_stops_without_capture(host,reason):
    a,p,at = host
    a.train_party("party_invitation")
    at(0)
    if reason == "stop": a.stop()
    elif reason == "cancel": a.train_party("party_invitation")
    elif reason == "escape": p.keys.add(27)
    else: p.target = None if reason == "focus" else (55,99,85,1.6)
    at(1)
    p.target = GAME
    p.keys = {0x77}
    at(2)
    assert a.capture_label is None and not p.events


def test_capture_failure_preserves_activity(host):
    a,p,at = host
    def fail(target,label): raise OSError("capture unavailable")
    p.capture_example = fail
    a.keep_active(True)
    a.train_party("no_prompt")
    at(0)
    p.keys.add(0x77)
    at(1)
    at(60)
    assert a.capture_label is None and a.activity and "capture unavailable" in a.party_status
    assert p.events == [("move",GAME,1)]


def native_double():
    port=WindowsGamePort.__new__(WindowsGamePort)
    port.held=lambda k: False
    port.foreground=lambda: GAME
    port.identity=lambda hwnd: GAME
    return port


@pytest.mark.parametrize("condition, reason", [
    ("identity", "identity"), ("hidden", "hidden"), ("minimized", "minimized"),
    ("thread", "thread state"), ("keyboard", "keyboard focus"),
    ("caret", "caret"), ("switch", "foreground changed"), ("valid", None),
])
def test_focus_reason_preserves_target_checks(condition, reason):
    from runtime_game_actions import GuiInfo
    port = WindowsGamePort.__new__(WindowsGamePort)
    handles = iter([GAME[0], 99 if condition == "switch" else GAME[0]])
    port.front = lambda: next(handles)
    port.identity = lambda hwnd: None if condition == "identity" else GAME
    port.visible = lambda hwnd: condition != "hidden"
    port.minimized = lambda hwnd: condition == "minimized"
    def gui(tid, ptr):
        info = C.cast(ptr, C.POINTER(GuiInfo)).contents
        info.active = GAME[0]
        info.focus = 99 if condition == "keyboard" else GAME[0]
        info.caret = GAME[0] if condition == "caret" else None
        return condition != "thread"
    port.gui = gui
    assert port.foreground() == (None if reason else GAME)
    if reason:
        assert reason in port.focus_reason


def test_native_mouse_packet_and_last_focus_guard():
    port=native_double()
    seen=[]
    def send(count,ptr,size):
        event=C.cast(ptr,C.POINTER(MouseInput)).contents
        seen.append((count,event.kind,event.mouse.dx,event.mouse.dy,event.mouse.flags,size))
        return 1
    port.send=send
    port.move(GAME,-1)
    assert seen==[(1,0,-1,0,1,C.sizeof(MouseInput))]
    port.foreground=lambda: None
    with pytest.raises(OSError): port.move(GAME,1)
    assert len(seen)==1


@pytest.mark.parametrize("lose_focus", [False, True])
def test_capture_saves_only_focused_window(monkeypatch,tmp_path,lose_focus):
    import io
    import subprocess
    from PIL import Image
    port = native_double()
    port.capture_session = "test-session"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    def capture(args, **kwargs):
        assert Path(args[0]).name == "WindowSample.exe"
        assert args[1:] == [str(GAME[0]), str(GAME[1])]
        assert kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW
        with Image.new("RGB", (32,24)) as img, io.BytesIO() as pipe:
            img.putpixel((4,5),(255,255,255))
            img.save(pipe, format="BMP")
            if lose_focus:
                port.foreground = lambda: None
            return subprocess.CompletedProcess(args, 0, stdout=pipe.getvalue(), stderr=b"")
    monkeypatch.setattr(subprocess, "run", capture)
    if lose_focus:
        with pytest.raises(OSError): port.capture_example(GAME,"shared_mission")
        assert not list(tmp_path.iterdir())
    else:
        port.capture_example(GAME,"shared_mission")
        png, = tmp_path.rglob("*.png")
        assert png.parent.name == "shared_mission"
        with Image.open(png) as img:
            assert img.size == (32,24) and img.getpixel((4,5)) == (255,255,255)


@pytest.mark.parametrize("outcome", ["uniform", "denied", "timeout", "invalid-bitmap", "escape", "bad-label", "lost-at-save"])
def test_training_frame_fails_closed(monkeypatch, tmp_path, outcome):
    import io
    import subprocess
    from types import SimpleNamespace
    from PIL import Image, ImageGrab
    port = native_double()
    port.capture_session = "mock-run"
    port.listener = SimpleNamespace(escape=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ImageGrab, "grab", lambda **kwargs: pytest.fail("Unexpected secondary backend"))
    with io.BytesIO() as pipe, Image.new("RGB", (12, 8)) as img:
        if outcome != "uniform":
            img.putpixel((5, 4), (255, 255, 255))
        img.save(pipe, format="BMP")
        payload = pipe.getvalue()

    def capture(args, **kwargs):
        assert outcome != "bad-label"
        if outcome == "denied":
            return subprocess.CompletedProcess(args, 1, stdout=b"", stderr=b"Access denied")
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(args, 7)
        if outcome == "escape":
            port.listener.escape = True
        return subprocess.CompletedProcess(args, 0, stdout=b"broken" if outcome == "invalid-bitmap" else payload,
                                           stderr=b"")
    monkeypatch.setattr(subprocess, "run", capture)
    if outcome == "lost-at-save":
        save = Image.Image.save
        def switch_after_encode(img, *args, **kwargs):
            save(img, *args, **kwargs)
            port.foreground = lambda: None
        monkeypatch.setattr(Image.Image, "save", switch_after_encode)
    with pytest.raises((ValueError, OSError)) as error:
        port.capture_example(GAME, "wrong" if outcome == "bad-label" else "no_prompt")
    if outcome == "uniform":
        assert "12×8" in str(error.value) and "(0, 0)" in str(error.value)
    assert not any(path.is_file() for path in tmp_path.rglob("*"))


def test_mock_studio_controls(tmp_path):
    import tkinter as tk
    from aimate_boarding_runtime import build_ui
    root=tk.Tk(); root.withdraw(); port=Port()
    try:
        rt,tabs,scale,canvas,buttons,_=build_ui(root,tmp_path/"runtime-ui.json",port)
        panel=canvas.winfo_children()[0]; root.update()
        active=panel.nametowidget("general.!frame2.activity.switch")
        party=panel.nametowidget("party_missions.!frame2.party.trigger")
        mission=panel.nametowidget("party_missions.!frame2.mission.switch")
        assert active.instate(["!disabled","!selected"]) and mission.instate(["disabled"])
        assert party.instate(["disabled"])
        assert party.master.children["add"].instate(["!disabled"])
        active.invoke(); root.update()
        assert active.instate(["selected"])
        root._aimate_emergency.invoke(); root.update()
        assert active.instate(["!selected"])
        assert not port.events and not list(tmp_path.iterdir())
    finally:
        root.destroy()

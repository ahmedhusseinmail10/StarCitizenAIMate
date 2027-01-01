import json
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
from tkinter import font
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from aimate_boarding_runtime import build_ui, preference_path, State
from runtime_game_actions import GameActions
from runtime_settings import restore_enabled_features, save_enabled_features, wake_name


@pytest.mark.parametrize("enabled", [
    set(), {"activity"}, {"mission"}, {"mission", "activity"},
])
def test_enabled_features_round_trip_and_consume(tmp_path, enabled):
    path = tmp_path / "runtime-ui.mission-sharing.json"

    def listen():
        assert not path.exists()
        return SimpleNamespace(close=lambda: None)

    port = SimpleNamespace(detector=object(), listen=listen)
    actions = GameActions(port)
    save_enabled_features(path, "window_closed", enabled)
    if enabled:
        assert json.loads(path.read_text(encoding="utf-8")) == sorted(enabled)
    else:
        assert not path.exists()
    restore_enabled_features(path, actions)
    expected_auto = set()
    if "mission" in enabled:
        expected_auto.add("shared_mission")
    assert actions.activity == ("activity" in enabled)
    assert actions.auto == expected_auto
    assert not path.exists()

    # A restart after interruption cannot reuse the already consumed selection.
    next_actions = GameActions(port)
    restore_enabled_features(path, next_actions)
    assert not next_actions.running


@pytest.mark.parametrize("reason", ["escape", "manual_stop"])
def test_enabled_features_stop_clears_selection(tmp_path, reason):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    enabled = {"activity", "mission"}
    save_enabled_features(path, "window_closed", enabled)
    save_enabled_features(path, reason, enabled)
    actions = GameActions(SimpleNamespace(detector=object()))
    restore_enabled_features(path, actions)
    assert not actions.running
    assert not path.exists()


def test_enabled_features_off_switches_do_not_return(tmp_path):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    save_enabled_features(path, "window_closed", {"activity", "mission"})
    save_enabled_features(path, "window_closed", {"mission"})
    actions = GameActions(SimpleNamespace(detector=object()))
    restore_enabled_features(path, actions)
    assert not actions.activity
    assert actions.auto == {"shared_mission"}
    save_enabled_features(path, "window_closed", {"mission"})
    save_enabled_features(path, "window_closed", set())
    assert not path.exists()


@pytest.mark.parametrize("other", [[], ["mission"], ["activity"], ["activity", "mission"]])
def test_legacy_party_switch_never_arms_a_command(tmp_path, other):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    path.write_text(json.dumps(["party", *other]), encoding="utf-8")
    actions = GameActions(SimpleNamespace(detector=object()))
    restore_enabled_features(path, actions)
    assert actions.running == bool(other)
    assert actions.activity == ("activity" in other)
    assert actions.auto == ({"shared_mission"} if "mission" in other else set())
    assert not path.exists()


@pytest.mark.parametrize("legacy", [True, False])
def test_enabled_features_migrate_old_mission_preference(tmp_path, legacy):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    path.write_text(json.dumps(legacy), encoding="utf-8")
    actions = GameActions(SimpleNamespace(detector=object()))
    restore_enabled_features(path, actions)
    assert not actions.activity
    assert actions.auto == ({"shared_mission"} if legacy else set())
    assert not path.exists()


@pytest.mark.parametrize("raw", ['"true"', "1", "{}", "{", '["activity", "voice"]',
                                 '["party", null]', '["mission", ["party"]]'])
def test_enabled_features_reject_whole_malformed_selection(tmp_path, raw):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    path.write_text(raw, encoding="utf-8")
    actions = GameActions(SimpleNamespace(detector=object()))
    with pytest.raises(ValueError):
        restore_enabled_features(path, actions)
    assert not actions.running


def test_enabled_features_duplicate_entries_arm_once(tmp_path):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    path.write_text('["mission", "mission"]', encoding="utf-8")
    actions = GameActions(SimpleNamespace(detector=object()))
    restore_enabled_features(path, actions)
    assert actions.auto == {"shared_mission"}


@pytest.mark.parametrize("operation", ["read_text", "unlink"])
def test_enabled_features_inaccessible_preference_withholds_all(operation):
    path = Mock()
    path.read_text.return_value = '["activity", "party", "mission"]'
    getattr(path, operation).side_effect = PermissionError()
    actions = GameActions(SimpleNamespace(detector=object()))
    with pytest.raises(PermissionError):
        restore_enabled_features(path, actions)
    assert not actions.running


def test_enabled_features_write_failure_keeps_previous_selection(tmp_path, monkeypatch):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    save_enabled_features(path, "window_closed", {"activity"})
    monkeypatch.setattr(Path, "replace", Mock(side_effect=PermissionError()))
    with pytest.raises(PermissionError):
        save_enabled_features(path, "window_closed", {"mission"})
    assert json.loads(path.read_text(encoding="utf-8")) == ["activity"]
    assert list(tmp_path.iterdir()) == [path]


def test_enabled_features_unavailable_ocr_keeps_activity(tmp_path):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    save_enabled_features(path, "window_closed", {"mission", "activity"})
    actions = GameActions(SimpleNamespace(detector=None))
    restore_enabled_features(path, actions)
    assert actions.activity
    assert not actions.auto


@pytest.mark.parametrize("enabled", [{"mission"}, {"activity", "mission"}])
def test_enabled_features_listener_failure_keeps_all_off(tmp_path, enabled):
    path = tmp_path / "runtime-ui.mission-sharing.json"
    save_enabled_features(path, "window_closed", enabled)
    listener = Mock(side_effect=OSError("test listener failure"))
    actions = GameActions(SimpleNamespace(detector=object(), listen=listener))
    restore_enabled_features(path, actions)
    assert not actions.running
    listener.assert_called_once_with()
    assert not path.exists()


@pytest.mark.parametrize("value", ["", "   ", "---", "a\nb", "a\x00b", "x"*41, None])
def test_invalid_wake_name(value):
    with pytest.raises(ValueError):
        wake_name(value)


def open_fixture(size, game_port=None):
    root = tk.Tk()
    try:
        runtime,page,scale,canvas,buttons,font = build_ui(root, game_port=game_port)
        root.geometry(size)
        root.update()
        panel = next(w for w in canvas.winfo_children() if isinstance(w,ttk.Frame))
        return root,runtime,page,scale,canvas,panel,buttons
    except BaseException:
        root.destroy()
        raise


def launch(action, local):
    result = subprocess.run([sys.executable,"-B",__file__,action], capture_output=True,
                            text=True, timeout=60, env=dict(os.environ, LOCALAPPDATA=str(local)))
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr


def test_native_settings_round_trip_and_behavior(tmp_path):
    launch("edit", tmp_path)
    launch("reopen", tmp_path)


def edit():
    prefs = preference_path()
    prefs.parent.mkdir()
    prefs.write_text('{"scale": 125}')
    root,rt,page,scale,canvas,panel,buttons = open_fixture("800x600")
    try:
        entry = panel.nametowidget("voice.name_setting.wake_name")
        save = panel.nametowidget("voice.name_setting.save_name")
        message = panel.nametowidget("voice.name_setting.name_feedback")
        assert entry.get() == "AIMate" and scale.get() == 125
        assert all(b.instate(["disabled"]) for b in buttons)
        scale.focus_force(); root.update()
        scale.event_generate("<Right>"); root.update()
        assert scale.get() == 150 and json.loads(prefs.read_text())["scale"] == 150
        entry.delete(0,"end"); entry.insert(0,"  Nova Crew  ")
        entry.focus_force(); root.update(); entry.event_generate("<Return>"); root.update()
        assert entry.get() == "Nova Crew"
        entry.delete(0,"end"); entry.insert(0,"---"); save.invoke()
        assert "letter or number" in root.getvar(message.cget("textvariable"))
        assert "offline_demo" not in panel.children
        root._aimate_emergency.invoke()
        assert rt.state == State.STOPPED
        scale.set("250"); root.update()
        assert page.winfo_ismapped() and not isinstance(page,ttk.Notebook)
        from runtime_settings import GROUPS
        keys = [key for rows in GROUPS.values() for key,_,_ in rows]
        assert len(keys) == len(set(keys)) == len(buttons) == 30
        for b in buttons:
            canvas.yview_moveto(max(0,b.winfo_rooty()-panel.winfo_rooty()-8)/panel.winfo_height())
            root.update()
            assert b.winfo_ismapped() and str(b.cget("takefocus")) == "0"
            if isinstance(b,ttk.Checkbutton):
                assert b.cget("image") and str(b.cget("text")).strip()=="Off"
                assert "add" not in b.master.children
            elif b.master.winfo_name() == "party":
                assert_icon_pair(b.master)
                assert b.master.children["add"].instate(["!disabled"])
            else:
                assert str(b.cget("text")).startswith("Run ") and not b.cget("image") and b.master.children["add"].instate(["!disabled"])
            b.event_generate("<ButtonPress-1>",x=4,y=4); b.event_generate("<ButtonRelease-1>",x=4,y=4)
            b.focus_force(); b.event_generate("<space>"); b.event_generate("<Return>")
            b.invoke(); root.update()
            assert rt.state == State.STOPPED and not rt.boarding_running
        assert all(b.instate(["disabled", "!selected"]) for b in buttons)
        assert all(b.winfo_reqwidth() <= panel.winfo_width() for b in buttons if b.winfo_ismapped())
        assert entry.winfo_width() <= canvas.winfo_width()
        canvas.yview_moveto(1); root.update()
        assert canvas.yview()[1] > .99 and root._aimate_emergency.winfo_ismapped()
    finally:
        root.destroy()


def test_phrase_validation_and_rollback(tmp_path):
    from runtime_phrases import save_phrases, read_phrases
    path = tmp_path/"preferences.sqlite3"
    save_phrases(path,"laser_on",[],"Start beam, Laser on")
    save_phrases(path,"laser_off",[],"Cool down")
    before = read_phrases(path)
    for invalid in ("Cool down, COOL DOWN","Start BEAM","bad\nwords","a"*81,"one,,two","---"):
        with pytest.raises(ValueError):
            save_phrases(path,"laser_off",["Cool down"],invalid)
        assert read_phrases(path) == before
    with pytest.raises(ValueError):
        save_phrases(path,"laser_on",[],"Stale edit")
    assert read_phrases(path) == before

def test_voice_phrase_configuration(tmp_path):
    launch("phrases",tmp_path)
    launch("saved_phrases",tmp_path)


def phrases():
    root,rt,page,scale,canvas,panel,buttons = open_fixture("800x600")
    try:
        def change(key, value, *, invalid=False):
            add = panel.nametowidget("mining.!frame2."+key+".add")
            add.focus_force(); root.update(); add.event_generate("<space>"); root.update()
            win = panel.children["phrases_"+key]
            field = win.nametowidget("!frame.phrases")
            field.delete(0,"end"); field.insert(0,value)
            field.event_generate("<Return>"); root.update()
            if invalid:
                assert win.winfo_exists() and field.get()==value
                win.nametowidget("!frame.!button2").invoke()
            else:
                assert not win.winfo_exists()
        add = panel.nametowidget("mining.!frame2.laser_on.add")
        add.focus_force(); root.update(); root.after(470); root.update()
        tip = add.children["hint"]
        assert tip.winfo_ismapped() and tip.winfo_children()[0].cget("text")=="Add voice phrase for Laser On"
        if sys.platform=="win32":
            import ctypes
            name = ctypes.create_unicode_buffer(100)
            ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(add.winfo_id()),name,len(name))
            assert name.value == "Add voice phrase for Laser On"
        add.event_generate("<Leave>"); root.update()
        assert "hint" not in add.children
        add.event_generate("<Enter>"); root.update(); root.after(470); root.update()
        assert add.children["hint"].winfo_ismapped()
        change("laser_on","Light laser, Start beam")
        change("laser_off","light LASER",invalid=True)
        change("laser_on","Fire laser")
        change("laser_off","Cool down")
        flow = panel.nametowidget("mining.!frame2.slot_laser_on.phrases")
        text,cross,comma = flow.winfo_children()[:3]
        assert text.cget("text")=="Light laser" and cross.cget("text")=="×" and comma.cget("text")==","
        cross.focus_force(); root.update(); cross.event_generate("<space>"); root.update()
        off_flow = panel.nametowidget("mining.!frame2.slot_laser_off.phrases")
        off_text,off_remove,_ = off_flow.winfo_children()
        assert off_text.cget("text")=="Cool down" and off_remove.cget("text")=="×"
        off_remove.invoke(); root.update()
        assert not panel.nametowidget("mining.!frame2.slot_laser_off.phrases").winfo_ismapped()
        party = panel.nametowidget("party_missions.!frame2.party")
        assert_icon_pair(party)
        party.children["add"].invoke()
        dialog = panel.children["phrases_party"]
        dialog.nametowidget("!frame.phrases").insert(0, "Join the party, Accept invite")
        dialog.nametowidget("!frame.!button").invoke()
        root.update()
        summary = panel.nametowidget("party_missions.!frame2.slot_party.phrases")
        assert [w.cget("text") for w in summary.winfo_children()] == [
            "Join the party", "×", ",", "Accept invite", "×", ""]
        assert summary.winfo_ismapped() and bounds(summary)[1] >= bounds(party)[3]
        assert party.children["trigger"].instate(["disabled"])
        assert rt.state == State.IDLE
    finally:
        root.destroy()


def saved_phrases():
    root,rt,page,scale,canvas,panel,buttons = open_fixture("640x480")
    try:
        flow = panel.nametowidget("mining.!frame2.slot_laser_on.phrases")
        assert flow.winfo_ismapped()
        assert [w.cget("text") for w in flow.winfo_children()] == ["Start beam","×",",","Fire laser","×",""]
        assert panel.nametowidget("mining.!frame2.laser_on.trigger").instate(["disabled"])
        party_phrases = panel.nametowidget("party_missions.!frame2.slot_party.phrases")
        assert party_phrases.winfo_ismapped()
        assert [w.cget("text") for w in party_phrases.winfo_children()] == [
            "Join the party", "×", ",", "Accept invite", "×", ""]
        party_phrases.winfo_children()[1].invoke()
        assert [w.cget("text") for w in party_phrases.winfo_children()] == ["Accept invite", "×", ""]
        assert rt.state == State.IDLE
    finally:
        root.destroy()

def reopen():
    prefs = preference_path()
    root,rt,page,scale,canvas,panel,buttons = open_fixture("1216x684")
    try:
        assert panel.nametowidget("voice.name_setting.wake_name").get() == "Nova Crew"
        assert scale.get() == 250 and rt.state == State.IDLE
        assert "offline_demo" not in panel.children
        assert all(b.instate(["disabled"]) for b in buttons)
        root._aimate_emergency.invoke()
        assert rt.state == State.STOPPED
        assert not prefs.with_suffix(".boarding-enabled.json").exists()
    finally:
        root.destroy()


def test_play_button_keyboard_and_accessibility(tmp_path):
    launch("play",tmp_path)


def play():
    from test_runtime_game_actions import Port
    port = Port()
    port.target = None
    port.detector = object()
    root,rt,page,slider,canvas,panel,buttons = open_fixture("800x600", game_port=port)
    try:
        start = panel.nametowidget("party_missions.!frame2.party.trigger")
        style = ttk.Style(root)
        assert start.cget("text") == "Run Accept Party Invitation" and start.cget("image")
        assert_icon_pair(start.master)
        idle_icon = start.cget("image")
        if sys.platform=="win32":
            import ctypes
            text = ctypes.create_unicode_buffer(64)
            ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(start.winfo_id()),text,len(text))
            assert text.value == "Run Accept Party Invitation"
        laser = panel.nametowidget("mining.!frame2.laser_on.trigger")
        laser.event_generate("<Enter>"); root.update(); root.after(450); root.update()
        assert laser.children["hint"].winfo_children()[0].cget("text")=="Run Laser On · Unavailable"
        laser.event_generate("<Leave>")
        canvas.yview_moveto(max(0, start.winfo_rooty()-panel.winfo_rooty()-20) / panel.winfo_height())
        root.update()
        start.master.children["add"].focus_force(); root.update()
        start.master.children["add"].event_generate("<Tab>"); root.update()
        assert root.focus_get() is start and start.instate(["focus","!disabled"])
        assert style.lookup("PartyAction.TButton","background",("focus",)) != style.lookup("PartyAction.TButton","background")
        # Deliver a focus event after the scroll-to-control geometry has settled.
        start.event_generate("<FocusIn>"); root.update()
        root.after(450); root.update()
        assert start.children["hint"].winfo_children()[0].cget("text")=="Run Accept Party Invitation"
        start.event_generate("<space>"); root.update()
        assert start.instate(["!disabled"])
        assert start.cget("text")=="Cancel Accept Party Invitation" and str(start.cget("style"))=="Active.PartyAction.TButton"
        assert start.cget("image") != idle_icon
        # Editing a phrase keeps the invitation request armed.
        add = panel.nametowidget("mining.!frame2.laser_on.add")
        add.invoke(); root.update()
        field = panel.nametowidget("phrases_laser_on.!frame.phrases")
        field.insert(0,"fixture beam"); field.focus_force();root.update()
        field.event_generate("<Return>");root.update()
        assert start.cget("text").startswith("Cancel Accept Party Invitation") and not panel.children.get("phrases_laser_on")
        start.focus_force(); root.update(); start.event_generate("<space>");root.update()
        assert start.cget("text")=="Run Accept Party Invitation" and start.cget("image")==idle_icon
        start.invoke()
        root.event_generate("<Escape>"); root.update()
        assert start.cget("text")=="Run Accept Party Invitation" and start.cget("image")==idle_icon
    finally:
        root.destroy()

def test_settings_fallback_and_no_writes_on_open(tmp_path):
    launch("fallback",tmp_path)


def test_settled_native_layout_at_every_scale(tmp_path):
    launch("layout",tmp_path)


def bounds(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x, y, x + widget.winfo_width(), y + widget.winfo_height()


def assert_icon_pair(row, name_text="Accept Party Invitation"):
    assert "switch" not in row.children
    for name in ("trigger", "add"):
        button = row.children[name]
        assert isinstance(button, ttk.Button)
        assert button.cget("image") and str(button.cget("compound")) == "image"
    assert row.children["trigger"].cget("image") != row.children["add"].cget("image")
    assert row.children["add"].cget("text") == f"Add voice phrase for {name_text}"


def test_party_play_cancels_completes_and_updates_its_color(tmp_path, monkeypatch):
    from PIL import Image
    from test_runtime_game_actions import GAME, Port
    port = Port()
    port.detector = SimpleNamespace(classify=lambda frame: "party_invitation")
    port.grab = lambda target: Image.new("L", (320, 160))
    def accept(target, keys, check_fresh):
        check_fresh()
        port.events.append(target)
    port.accept = accept
    now = [10.]
    actions = GameActions(port, lambda: now[0])
    monkeypatch.setattr("runtime_game_actions.GameActions", lambda port: actions)
    root = tk.Tk()
    try:
        root.attributes("-alpha", 0)
        _,_,_,canvas,_,_ = build_ui(root, tmp_path / "ui.json", game_port=port)
        root.update()
        row = canvas.winfo_children()[0].nametowidget("party_missions.!frame2.party")
        assert_icon_pair(row)
        play = row.children["trigger"]
        style = ttk.Style(root)
        def color():
            return root.winfo_rgb(style.lookup(play.cget("style"), "background"))
        idle = color()
        assert not actions.running
        play.invoke()
        r, g, b = color()
        assert actions.party_pending and r > g and r > b and color() != idle
        play.invoke()
        assert not actions.party_pending and color() == idle and not port.events
        play.invoke()
        root._aimate_emergency.invoke()
        assert not actions.running and color() == idle and not port.events

        play.invoke()
        for _ in range(5):
            now[0] += .25
            root.after(90)
            root.update()
        assert port.events == [GAME]
        assert not actions.running and not actions.party_pending
        assert play.cget("text") == "Run Accept Party Invitation" and color() == idle
    finally:
        root.destroy()


def assert_no_overlap(widgets):
    for index, first in enumerate(widgets):
        x1, y1, x2, y2 = bounds(first)
        for second in widgets[index+1:]:
            a1, b1, a2, b2 = bounds(second)
            assert x2 <= a1 or a2 <= x1 or y2 <= b1 or b2 <= y1, (first, second)


def assert_square_brand(brand):
    from PIL import Image
    with Image.open(Path(__file__).resolve().parents[1] / "assets" / "StarCitizen-AIMate.png") as source:
        logo_aspect = source.height / source.width
    side = brand.winfo_width()
    assert side == brand.winfo_height()
    logo, = [child for child in brand.winfo_children() if "image" in child.keys() and child.cget("image")]
    assert not any("text" in child.keys() and child.cget("text") for child in brand.winfo_children())
    image, = logo.tk.splitlist(logo.cget("image"))
    width = int(logo.tk.call("image", "width", image))
    height = int(logo.tk.call("image", "height", image))
    assert abs(height - width * logo_aspect) <= 1
    assert .62 * side <= width <= .84 * side
    assert width <= logo.winfo_width() and height <= logo.winfo_height()
    assert str(logo.cget("anchor")) == "center"
    assert abs(2 * logo.winfo_x() + logo.winfo_width() - side) <= 2
    assert abs(2 * logo.winfo_y() + logo.winfo_height() - side) <= 2
    return side


def test_compact_brand_and_dashboard_layout_reflow(tmp_path):
    from test_runtime_game_actions import Port
    port = Port()
    port.target = None
    port.detector = object()
    root = tk.Tk()
    try:
        root.attributes("-alpha", 0)
        root.maxsize(5000, 2000)
        _, _, selector, canvas, _, _ = build_ui(root, tmp_path/"ui.json", game_port=port)
        selector.set("100")
        panel = canvas.winfo_children()[0]
        brand, general, party, voice = (panel.children[key] for key in
            ("brand", "general", "party_missions", "voice"))
        assert "offline_demo" not in panel.children
        assert root.title() == "SC AIMate"
        mission, invite, progress = (party.nametowidget(f"!frame2.slot_{key}") for key in
            ("mission", "party", "mission_track"))
        mission_switch = party.nametowidget("!frame2.mission.switch")
        party_row = party.nametowidget("!frame2.party")
        assert_icon_pair(party_row)
        activity = general.nametowidget("!frame2.slot_activity")
        display = selector.master
        party_play, add_phrase = (party_row.children[key] for key in ("trigger", "add"))

        def measure(width):
            root.geometry(f"{width}x700")
            root.update()
            assert bounds(canvas)[0] <= bounds(brand)[0] < bounds(brand)[2] <= bounds(canvas)[2]
            return assert_square_brand(brand)

        def check_equal_top():
            assert len({bounds(w)[1] for w in (brand, general)}) == 1

        def check_three_across():
            bx, by, br, bb = bounds(brand)
            gx, gy, gr, gb = bounds(general)
            px, py, pr, _ = bounds(party)
            vx, vy, vr, _ = bounds(voice)
            check_equal_top()
            assert by == gy and br <= gx
            assert py == vy and py >= max(bb, gb)
            assert px <= bx and pr <= vx and abs(vr-gr) <= 1
            assert bounds(mission)[1] == bounds(invite)[1]
            assert bounds(mission)[2] <= bounds(invite)[0]
            assert bounds(progress)[1] >= max(bounds(mission)[3], bounds(invite)[3])
            assert bounds(activity)[2] <= bounds(display)[0]

        wide = measure(4000)
        check_three_across()
        party_play.invoke()
        root.update()
        assert bounds(party_play)[1] <= bounds(add_phrase)[1] < bounds(party_play)[3]
        assert bounds(party_play)[2] <= bounds(add_phrase)[0]
        party_play.invoke()
        mission_switch.invoke()
        measure(2000)
        check_three_across()
        add_phrase.invoke()
        editor = panel.children["phrases_party"]
        aliases = ", ".join(f"Accept the invitation number {number}" for number in range(12))
        editor.nametowidget("!frame.phrases").insert(0, aliases)
        editor.nametowidget("!frame.!button").invoke()
        root.update()
        assert party.nametowidget("!frame2.slot_party.phrases").winfo_ismapped()
        check_equal_top()
        narrow = measure(640)
        assert narrow <= wide
        assert bounds(general)[1] >= bounds(brand)[3]
        assert bounds(display)[1] >= bounds(activity)[3]
        assert bounds(party_play)[1] <= bounds(add_phrase)[1] < bounds(party_play)[3]
        assert bounds(party_play)[2] <= bounds(add_phrase)[0]
        assert bounds(invite)[1] >= bounds(mission)[3]
        assert bounds(progress)[1] >= bounds(invite)[3]
        assert measure(4000) == wide
        check_three_across()
        # At larger text sizes, either a split or a stack must fit its labels.
        for zoom in (175, 250):
            selector.set(zoom)
            measure(4000)
            check_equal_top()
            measure(2000)
            if int(general.grid_info()["row"]) == 0:
                check_equal_top()
            for cell in (activity, mission, invite, progress):
                row = cell.master.children[cell.winfo_name().removeprefix("slot_")]
                for container in row.winfo_children():
                    for item in container.winfo_children():
                        if isinstance(item, ttk.Label):
                            assert item.winfo_reqwidth() <= item.winfo_width() + 2, item
                            assert bounds(cell)[0] <= bounds(item)[0] < bounds(item)[2] <= bounds(cell)[2]
        assert mission_switch.instate(["selected", "!disabled"])
        assert party_row.children["trigger"].instate(["!disabled"])
        stop = root._aimate_emergency
        stop_bounds = bounds(stop)
        canvas.yview_moveto(1)
        root.update()
        assert bounds(stop) == stop_bounds and stop.winfo_ismapped()
        stop.invoke()
        assert mission_switch.instate(["!selected"])
        assert party_row.children["trigger"].cget("text") == "Run Accept Party Invitation"
        assert not port.events
    finally:
        root.destroy()


def layout():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Match the normal runtime entry point.
    from runtime_phrases import save_phrases
    save_phrases(preference_path().with_suffix(".voice-phrases.sqlite3"),"laser_on",[],"Start beam, "+"A"*80+", Fire")
    root,rt,page,selector,canvas,panel,buttons = open_fixture("640x480")
    try:
        style = ttk.Style(root)
        def children(widget):
            for child in widget.winfo_children():
                yield child
                yield from children(child)
        for width,height in ((640,480),(800,600),(1216,684)):
            root.geometry(f"{width}x{height}")
            previous = 0
            for value in range(100,251,25):
                selector.set(str(value))
                root.update(); root.after(50); root.update()
                body = font.nametofont(str(style.lookup("TLabel","font")),root=root)
                control = font.nametofont(str(style.lookup("Scaled.TCheckbutton","font")),root=root)
                line = body.metrics("linespace")
                assert line > previous and body.actual() == control.actual()
                order = ("general","party_missions","voice","mining","flight","crew_boarding","turrets_combat")
                groups = [panel.children[key] for key in order]
                cards = [panel.children["brand"], *groups]
                assert_no_overlap(cards)
                for card in cards:
                    assert card.winfo_ismapped()
                    assert bounds(canvas)[0] <= bounds(card)[0] < bounds(card)[2] <= bounds(canvas)[2], (
                        width, value, card.winfo_name(), bounds(card), bounds(canvas))
                for group in groups:
                    body = group.children["!frame2"]
                    slots = [item for item in body.winfo_children() if item.winfo_name().startswith("slot_")]
                    assert_no_overlap(slots)
                    for slot in slots:
                        assert slot.winfo_ismapped()
                        feature = body.children[slot.winfo_name().removeprefix("slot_")]
                        assert feature.winfo_height() >= feature.winfo_reqheight()
                        phrases = slot.children.get("phrases")
                        if phrases and phrases.winfo_ismapped():
                            assert phrases.winfo_y() >= feature.winfo_height()
                            assert phrases.winfo_y()+phrases.winfo_height() <= slot.winfo_height()
                flow = panel.nametowidget("mining.!frame2.slot_laser_on.phrases")
                tile = panel.nametowidget("mining.!frame2.laser_on")
                assert flow.winfo_rooty() >= tile.winfo_rooty()+tile.winfo_height()
                assert tile.winfo_rootx() <= flow.winfo_rootx() < tile.winfo_rootx()+tile.winfo_width()
                caption = flow.winfo_children()[0]
                phrase_font = font.nametofont(str(caption.cget("font")),root=root)
                assert 12 <= phrase_font.metrics("linespace") < line
                for w in flow.winfo_children():
                    assert 0 <= w.winfo_x() and w.winfo_x()+w.winfo_width() <= flow.winfo_width()
                    assert w.winfo_y()+w.winfo_height() <= flow.winfo_height()
                for trigger in [b for b in buttons if b.winfo_name()=="trigger"]:
                    add = trigger.master.children["add"]
                    assert add.cget("text").startswith("Add voice phrase for ")
                    assert trigger.cget("text").startswith("Run ")
                    if trigger.master.winfo_name() == "party":
                        assert_icon_pair(trigger.master,trigger.cget("text").removeprefix("Run "))
                        assert_no_overlap([add, trigger])
                        assert trigger.winfo_rootx()+trigger.winfo_width() <= add.winfo_rootx()
                    else:
                        assert add.winfo_rooty() >= trigger.winfo_rooty()+trigger.winfo_height()
                    for button in (trigger,add):
                        assert button.winfo_height() >= button.winfo_reqheight()
                        assert button.winfo_rootx()+button.winfo_width() <= button.master.winfo_rootx()+button.master.winfo_width()
                previous = line
                assert root._aimate_indicators[0][0].height() == max(24,line)
                assert canvas.winfo_height() >= height//2
                for item in children(panel):
                    if item.winfo_ismapped() and isinstance(item,(ttk.Label,ttk.Button,ttk.Checkbutton)):
                        assert item.winfo_reqwidth() <= item.winfo_width()+2, (width,value,item.cget("text"))
                assert not any(isinstance(w,ttk.Combobox) for w in children(root))
                assert selector.get() == value and selector.winfo_width() >= 4*line
                check = buttons[0]
                top = check.winfo_rooty() - panel.winfo_rooty()
                canvas.yview_moveto(max(0,top-4)/panel.winfo_height())
                root.update()
                assert canvas.winfo_rooty() <= check.winfo_rooty()
                assert check.winfo_rooty()+check.winfo_height() <= canvas.winfo_rooty()+canvas.winfo_height()
                assert root._aimate_emergency.winfo_reqwidth() <= root._aimate_emergency.winfo_width()
                assert page.winfo_ismapped() and not isinstance(page,ttk.Notebook)
    finally:
        root.destroy()


def native_dpi():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)


def test_saved_200_matches_live_metrics_in_fresh_process(tmp_path):
    launch("live_size",tmp_path)
    launch("cold_size",tmp_path)


def compare_size(cold):
    native_dpi()
    root,rt,page,slider,canvas,panel,buttons = open_fixture("1216x684")
    try:
        body = font.nametofont(str(ttk.Style(root).lookup("TLabel","font")),root=root)
        heading = panel.children["general"].winfo_children()[0].winfo_children()[0]
        title = font.nametofont(str(heading.cget("font")),root=root)
        def metrics():
            return [body.metrics("linespace"),body.measure("Keep Active"),title.metrics("linespace"),
                    root._aimate_indicators[0][0].height(),buttons[0].winfo_reqheight()]
        path = preference_path().with_name("fixture-metrics.json")
        if cold:
            assert slider.get() == 200
            expected = json.loads(path.read_text())
        else:
            slider.set(100); root.update()
            small = metrics()
            slider.set(200); root.update()
            expected = metrics()
            assert all(a>b for a,b in zip(expected,small))
            path.write_text(json.dumps(expected))
        for size in ("1216x684","640x480","1200x850"):
            root.geometry(size); root.update(); root.after(60); root.update()
            assert slider.get()==200 and metrics()==expected, (size,metrics(),expected)
    finally:
        root.destroy()


def test_duplicate_dialog_geometry_at_every_scale(tmp_path):
    launch("dialog_layout",tmp_path)


def dialog_layout():
    from runtime_phrases import save_phrases
    native_dpi()
    root,rt,page,slider,canvas,panel,buttons = open_fixture("640x480")
    try:
        save_phrases(preference_path().with_suffix(".voice-phrases.sqlite3"),"laser_on",[],"Start beam")
        for value in range(100,251,25):
            slider.set(value); root.update()
            panel.nametowidget("mining.!frame2.laser_off.add").invoke(); root.update()
            win = panel.children["phrases_laser_off"]
            win.geometry(f"{win.winfo_width()}x{win.winfo_height()}")
            field = win.nametowidget("!frame.phrases")
            field.insert(0,"Start BEAM"); field.focus_force(); root.update()
            field.event_generate("<Return>"); root.update(); root.after(60); root.update()
            error = field.master.children["validation"]
            assert error.cget("text") == "A phrase already belongs to another feature."
            assert error.winfo_height() >= error.winfo_reqheight()
            assert error.winfo_width() >= error.winfo_reqwidth()
            for btn in ("!button","!button2"):
                w = field.master.children[btn]
                assert w.winfo_rooty() >= error.winfo_rooty()+error.winfo_height()+6
                assert w.winfo_height() >= w.winfo_reqheight()
                assert w.winfo_rooty()+w.winfo_height() <= win.winfo_rooty()+win.winfo_height()
            field.master.children["!button2"].invoke()
    finally:
        root.destroy()

def fallback():
    prefs = preference_path()
    prefs.parent.mkdir()
    name = prefs.with_suffix(".wake-name.json")
    name.write_text("null")
    root,rt,page,scale,canvas,panel,buttons = open_fixture("800x600")
    try:
        assert panel.nametowidget("voice.name_setting.wake_name").get() == "AIMate"
        assert name.read_text() == "null" and not prefs.exists()
        assert not prefs.with_suffix(".boarding-enabled.json").exists()
    finally:
        root.destroy()


@pytest.mark.parametrize("saved",[False,True])
@pytest.mark.parametrize("ocr",[False,True])
def test_workbench_inventory_and_readiness(tmp_path,saved,ocr):
    from runtime_phrases import save_phrases
    settings = tmp_path/"StarCitizenAIMate"
    settings.mkdir()
    legacy = settings/"runtime-ui.boarding-enabled.json"
    legacy.write_text(json.dumps(saved))
    phrase_file = settings/"runtime-ui.voice-phrases.sqlite3"
    save_phrases(phrase_file,"next_mission",[],"Retired alias")
    save_phrases(phrase_file,"follow",[],"Retained alias")
    prior = (legacy.read_bytes(),phrase_file.read_bytes())
    launch("inventory_ocr" if ocr else "inventory_no_ocr",tmp_path)
    assert (legacy.read_bytes(),phrase_file.read_bytes()) == prior


def inventory(ocr):
    from runtime_settings import GROUPS, READY_OUTLINE
    from test_runtime_game_actions import Port
    expected = {
        'General': ('activity',),
        'Party & Missions': ('mission', 'party', 'mission_track'),
        'Voice': ('voice', 'voice_commands'),
        'Mining': ('laser_on', 'laser_off', 'power_up', 'power_down', 'mining_seat', 'mining_exit'),
        'Crew & Boarding': ('follow', 'hold_position', 'hangar', 'approach', 'board_ship', 'board_lower_turret', 'board_upper_turret', 'exit_ship'),
        'Turrets & Combat': ('turret_seat', 'enter_turret', 'exit_turret', 'turret', 'engage', 'cease', 'track', 'weapons'),
        'Flight': ('pilot_seat', 'travel'),
    }
    assert {g:tuple(k for k,_,_ in rows) for g,rows in GROUPS.items()} == expected
    port = Port()
    port.target = None
    port.detector = object() if ocr else None
    root=tk.Tk()
    try:
        rt,page,scale,canvas,_,body_font=build_ui(root,game_port=port)
        panel=canvas.winfo_children()[0]
        cells, controls = {}, {}
        def visit(w):
            for child in w.winfo_children():
                yield child
                yield from visit(child)
        for rows in GROUPS.values():
            for key,title,_ in rows:
                slot, = (w for w in visit(panel) if w.winfo_name()=="slot_"+key)
                row = slot.master.children[key]
                assert title in [w.cget("text") for w in visit(row) if isinstance(w,ttk.Label)]
                cells[key] = slot
                controls[key] = row.children.get("switch") or row.children["trigger"]
                assert ("add" in row.children) == (controls[key].winfo_name()=="trigger")
        assert {w.winfo_name()[5:] for w in visit(panel) if w.winfo_name().startswith("slot_")} == set(cells)
        assert "offline_demo" not in panel.children
        assert "integrations" not in panel.children
        assert sum(w.winfo_name()=="add" for w in visit(panel)) == 25
        assert_icon_pair(controls["party"].master)
        assert not any(isinstance(w,ttk.Label) and w.cget("text")=="Retired alias" for w in visit(panel))
        assert any(isinstance(w,ttk.Label) and w.cget("text")=="Retained alias" for w in visit(panel))
        expected_ready={"activity"}
        if ocr:
            expected_ready.update(("party","mission"))
        brand = panel.children["brand"]
        categories = [w for w in panel.winfo_children() if isinstance(w,tk.Frame) and w != brand]
        supported = {"general","party_missions"} if ocr else {"general"}
        def marked():
            assert all(c.cget("highlightbackground") != READY_OUTLINE for c in cells.values())
            return {c.winfo_name() for c in categories if c.cget("highlightbackground")==READY_OUTLINE}
        for value in (225,100):
            scale.set(value);root.update()
            for size in ("1200x750","640x480"):
                root.geometry(size);root.update()
                assert marked()==supported and len(categories)==7
                assert {k for k,w in controls.items() if w.instate(["!disabled"])}==expected_ready
                for category in categories:
                    edge = int(category.cget("highlightthickness"))
                    assert edge == (round(6*value/100) if category.winfo_name() in supported else 1)
                    for child in category.pack_slaves():
                        assert child.winfo_rootx() >= category.winfo_rootx()+edge
                        assert child.winfo_rootx()+child.winfo_width() <= category.winfo_rootx()+category.winfo_width()-edge
                    for widget in visit(category):
                        if isinstance(widget,(ttk.Checkbutton,ttk.Label,ttk.Button)):
                            assert widget.winfo_width()+2 >= widget.winfo_reqwidth(),widget
                            assert widget.winfo_height()+2 >= widget.winfo_reqheight(),widget
                assert root.title() == "SC AIMate"
                assert assert_square_brand(brand) <= canvas.winfo_width()
                canvas.yview_moveto(1);root.update()
                assert canvas.yview()[1]>.99 and root._aimate_emergency.winfo_ismapped()
                canvas.yview_moveto(0);root.update()
                for k in ("activity","mission"):
                    assert controls[k].instate(["!selected"]) and controls[k].cget("text").strip()=="Off"
                assert controls["party"].cget("text") == "Run Accept Party Invitation"
                assert rt.state==State.IDLE
        controls["activity"].invoke()
        assert controls["activity"].instate(["selected"]) and marked()==supported
        if ocr:
            controls["party"].invoke()
            assert controls["party"].cget("text") == "Cancel Accept Party Invitation"
            assert controls["mission"].instate(["!selected"])
            controls["mission"].invoke()
            assert all(controls[k].instate(["selected"]) for k in ("activity","mission"))
            assert marked()==supported
        root._aimate_emergency.invoke()
        assert controls["party"].cget("text") == "Run Accept Party Invitation"
        assert all(controls[k].instate(["!selected"]) for k in ("activity","mission"))
        assert marked()==supported
        assert not port.events
    finally:
        root.destroy()


@pytest.mark.parametrize("offline",[False,True])
def test_live_outline_availability_transitions(tmp_path,offline):
    launch("outline_offline" if offline else "outline_live",tmp_path)


def outline_transitions(offline):
    from unittest.mock import patch
    from runtime_game_actions import GameActions
    from runtime_settings import READY_OUTLINE
    from test_runtime_game_actions import Port
    port = Port()
    port.target = None
    port.detector = object()
    actions = GameActions(port)
    root = tk.Tk()
    try:
        with patch("runtime_game_actions.GameActions",return_value=actions):
            rt,_,_,canvas,buttons,_ = build_ui(root,game_port=None if offline else port)
        root.update()
        controls = {b.master.winfo_name():b for b in buttons}
        def marked():
            panel=canvas.winfo_children()[0]
            return {box.winfo_name() for box in panel.winfo_children()
                    if isinstance(box,tk.Frame) and box.cget("highlightbackground")==READY_OUTLINE}
        live = set() if offline else {"general","party_missions"}
        assert marked()==live
        if not offline:
            for detector,pending,expected in ((None,None,{"general"}),(port.detector,"fixture",live),
                                               (port.detector,None,live)):
                actions.detector,actions.capture_label = detector,pending
                controls["activity"].invoke()
                assert marked()==expected
                for key in ("mission","party"):
                    assert controls[key].instate(["disabled"]) == (detector is None or pending is not None)
                assert controls["activity"].instate(["!disabled"])
            actions.capture_label=None
        root._aimate_emergency.invoke()
        assert marked()==live
        assert all(controls[k].instate(["!selected"]) for k in ("activity","mission"))
        assert controls["party"].cget("text") == "Run Accept Party Invitation"
        assert not port.events
    finally:
        root.destroy()


if __name__ == "__main__":
    {"outline_live":lambda:outline_transitions(False),"outline_offline":lambda:outline_transitions(True),"inventory_ocr":lambda:inventory(True),"inventory_no_ocr":lambda:inventory(False),"play":play,"live_size":lambda:compare_size(False),"cold_size":lambda:compare_size(True),"dialog_layout":dialog_layout,"phrases":phrases,"saved_phrases":saved_phrases,"edit":edit, "reopen":reopen, "fallback":fallback, "layout":layout}[sys.argv[1]]()

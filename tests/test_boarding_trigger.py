import json
import sys
from pathlib import Path
from unittest.mock import Mock,patch
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from runtime_boarding import BoardingSession, ExitTurretSession, LowerTurretSession, UpperTurretSession

def test_boarding_package_prefers_checkout_and_respects_explicit_location(tmp_path, monkeypatch):
    import runtime_boarding as boarding

    bundled = tmp_path / "checkout" / "boarding"
    installed = tmp_path / "installed"
    monkeypatch.setattr(boarding, "BUNDLED_ROOT", bundled)
    monkeypatch.setattr(boarding, "INSTALLED_ROOT", installed)
    monkeypatch.delenv("AIMATE_BOARDING_ROOT", raising=False)
    for root in (bundled, installed):
        package = root / boarding.ROUTE_FOLDER
        package.mkdir(parents=True)
        (package / "approach_demo.py").touch()
    assert boarding.boarding_package() == bundled / boarding.ROUTE_FOLDER
    assert not BoardingSession().available
    (installed / boarding.ROUTE_FOLDER / "room-inside.jpg").touch()
    assert boarding.boarding_package() == installed / boarding.ROUTE_FOLDER
    (bundled / boarding.ROUTE_FOLDER / "room-inside.jpg").touch()
    assert boarding.boarding_package() == bundled / boarding.ROUTE_FOLDER
    assert BoardingSession().available
    override = tmp_path / "alternate"
    monkeypatch.setenv("AIMATE_BOARDING_ROOT", str(override))
    assert boarding.boarding_package() == override / boarding.ROUTE_FOLDER
    assert not BoardingSession().available

@pytest.mark.parametrize("second_started",[False,True])
def test_retry_of_unconfirmed_first_interior_step(tmp_path, second_started):
    (tmp_path/"approach_demo.py").touch()
    (tmp_path/"room-inside.jpg").touch()
    previous=tmp_path/"previous"
    previous.mkdir()
    (previous/"before-interior-step-1.jpg").touch()
    if second_started:(previous/"before-interior-step-2.jpg").touch()
    runner=BoardingSession(tmp_path)
    runner.directory=previous
    runner.status="Stopped · Halt: Forward travel inside the ship was not visible"
    with patch("runtime_boarding.time.monotonic",return_value=5), \
         patch("runtime_boarding.subprocess.Popen") as launch:
        runner.resume_until=20
        runner.start()
    args=launch.call_args.args[0]
    if second_started:
        assert "--resume-first-interior-step" not in args
    else:
        assert args[-2:]==["--resume-first-interior-step",str(previous)]

def test_explicit_single_start_stop(tmp_path):
    (tmp_path/"approach_demo.py").touch()
    (tmp_path/"room-inside.jpg").touch()
    proc=Mock()
    proc.poll.return_value=None
    runner=BoardingSession(tmp_path)
    with patch("runtime_boarding.subprocess.Popen",return_value=proc) as launch:
        assert not runner.running
        runner.start()
        runner.start()
        assert launch.call_count==1 and runner.running
        runner.stop();runner.stop()
        proc.stdin.close.assert_called_once()
        proc.poll.return_value=0
        runner.poll()
        assert not runner.running and runner.status=="Stopped"

@pytest.mark.parametrize("turret_available",[False,True])
def test_gui_trigger_is_manual(tmp_path,turret_available):
    import tkinter as tk
    from aimate_boarding_runtime import build_ui
    from runtime_game_actions import WindowsGamePort
    root=tk.Tk();root.withdraw()
    runner=Mock(available=True,running=False,status="Ready",boarded=False,completed=False)
    runner.start.side_effect=lambda:setattr(runner,"running",True)
    runner.stop.side_effect=lambda:setattr(runner,"running",False)
    turret_runner=Mock(available=turret_available,running=False,status="Ready",boarded=False,completed=False)
    turret_runner.start.side_effect=lambda:setattr(turret_runner,"running",True)
    turret_runner.stop.side_effect=lambda:setattr(turret_runner,"running",False)
    port=Mock(spec=WindowsGamePort)
    port.detector=None
    port.held.return_value=False
    try:
        with patch("runtime_boarding.BoardingSession",return_value=runner), \
             patch("runtime_boarding.LowerTurretSession",return_value=turret_runner):
            build_ui(root,tmp_path/"prefs.json",port)
        def all_children(parent):
            for widget in parent.winfo_children():
                yield widget
                yield from all_children(widget)
        button=next(w for w in all_children(root) if str(w).endswith(".board_ship.trigger"))
        turret=next(w for w in all_children(root) if str(w).endswith(".board_lower_turret.trigger"))
        assert turret.instate(["disabled"])==(not turret_available) and turret.cget("image")
        assert turret.master.children["add"].instate(["!disabled"])
        assert turret.master.children["add"].cget("text")=="Add voice phrase for Board Lower Turret"
        assert all(not session.start.called for session in (runner,turret_runner))
        assert not button.instate(["disabled"])
        runner.start.assert_not_called()
        button.invoke()
        runner.start.assert_called_once()
        assert turret.instate(["disabled"]) == (not turret_available)
        turret.invoke()
        turret_runner.start.assert_not_called()
        if turret_available:
            assert turret.instate(["disabled"]) and "queued" in turret.cget("text").lower()
        button.invoke()
        runner.stop.assert_called_once()
        assert turret.instate(["disabled"])==(not turret_available)
        runner.boarded=True
        if turret_available:
            turret.invoke()
            turret_runner.start.assert_called_once()
            assert button.instate(["!disabled"])
            assert turret.cget("text")=="Stop Board Lower Turret"
            activity=next(w for w in all_children(root) if str(w).endswith(".activity.switch"))
            assert activity.instate(["disabled"])
            root._aimate_emergency.invoke()
            turret_runner.stop.assert_called_once()
            assert not button.instate(["disabled"]) and turret.cget("text")=="Run Board Lower Turret"
    finally:root.destroy()


@pytest.mark.parametrize("turret_name", ["lower", "upper"])
def test_dashboard_advances_after_arrival_and_resumes_idle_timer(tmp_path, turret_name):
    import subprocess
    result = subprocess.run([sys.executable, "-B", __file__, str(tmp_path), turret_name],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr


def exercise_boarding_dashboard(tmp_path, turret_name):
    import tkinter as tk
    from aimate_boarding_runtime import build_ui
    from runtime_game_actions import GameActions, WindowsGamePort

    root = tk.Tk()
    root.withdraw()
    port = Mock(spec=WindowsGamePort)
    port.detector = None
    port.foreground.return_value = (1, 2, 3, 4)
    port.listen.return_value = Mock(escape=False)
    port.listen.return_value.take.return_value = (False, [])
    port.held.return_value = False
    port.idle_ms.return_value = 600_000
    clock = Mock(return_value=10)
    actions = GameActions(port, clock)
    ship, lower, upper, exit_turret = [Mock(available=True, running=False, boarded=False, completed=False, status="Ready")
                                      for _ in range(4)]
    turret = {"lower": lower, "upper": upper}[turret_name]
    turret_key = f"board_{turret_name}_turret"
    arrival = f"Seated in the {turret_name} turret"
    for session in (ship, lower, upper, exit_turret):
        session.start.side_effect = lambda s=session: setattr(s, "running", True)

    def poll_ui():
        root.after(100)
        root.update()

    def complete(session, message):
        session.completed = session.boarded = True
        session.running = False
        session.status = message
        poll_ui()

    try:
        with patch("runtime_boarding.BoardingSession",return_value=ship), \
             patch("runtime_boarding.LowerTurretSession",return_value=lower), \
             patch("runtime_boarding.UpperTurretSession",return_value=upper), \
             patch("runtime_boarding.ExitTurretSession",return_value=exit_turret), \
             patch("runtime_game_actions.GameActions",return_value=actions):
            _, page, _, _, buttons, _ = build_ui(root,tmp_path/"ui.json",port)
        controls = {button.master.winfo_name():button for button in buttons}
        controls["activity"].invoke()
        poll_ui()
        assert actions.due == 70
        controls["board_ship"].invoke()
        assert controls[turret_key].master.children["add"].cget("text") == f"Add voice phrase for Board {turret_name.title()} Turret"
        controls[turret_key].invoke()
        controls["exit_turret"].invoke()
        assert controls["exit_turret"].instate(["disabled"])
        assert controls["exit_turret"].cget("text") == "Exit Turret is queued"
        assert controls["exit_turret"].master.children["add"].cget("text") == "Add voice phrase for Exit Turret"
        ship.start.assert_called_once()
        turret.start.assert_not_called()
        assert controls["activity"].instate(["selected", "disabled"])
        clock.return_value = 300
        poll_ui()
        port.move.assert_not_called()
        complete(ship, "Inside the RSI Perseus")
        turret.start.assert_called_once()
        exit_turret.start.assert_not_called()
        complete(turret, arrival)
        exit_turret.start.assert_called_once()
        assert controls["exit_turret"].cget("text") == "Stop Exit Turret"
        assert controls["activity"].instate(["selected", "disabled"])
        port.move.assert_not_called()
        complete(exit_turret, "Back on foot")
        assert controls["activity"].instate(["selected", "!disabled"])
        def labels(parent):
            for widget in parent.winfo_children():
                if isinstance(widget,tk.Label):
                    yield widget.cget("text")
                yield from labels(widget)
        displayed = list(labels(page.children["triggered_actions"]))
        assert displayed.count("✓  Complete") == 3
        assert "Inside the RSI Perseus" in displayed and arrival in displayed and "Back on foot" in displayed
        (lower if turret is upper else upper).start.assert_not_called()
        poll_ui()
        assert actions.due == 360
        clock.return_value = 359
        poll_ui()
        port.move.assert_not_called()
        clock.return_value = 360
        poll_ui()
        port.move.assert_called_once_with(port.foreground.return_value, 1)
        root._aimate_emergency.invoke()
        assert not actions.running
    finally:
        root.destroy()


def test_lower_turret_requires_its_assets_and_runs_only_the_interior_worker(tmp_path):
    package=tmp_path/"POC-Boarding-Route-01"
    package.mkdir()
    for filename in ("approach_demo.py","lower_turret_route.py","cargo_door.py"):
        (package/filename).write_text("# test module")
    doorway=package/"room-inside.jpg"
    doorway.write_bytes(b"cargo doorway reference")
    (package/"network-error-30028.png").write_bytes(b"inactivity dialog reference")
    training=tmp_path/"Perseus-Lower-Turret-Training"
    references=training/"checkpoint-references"
    references.mkdir(parents=True)
    (training/"turret_checkpoints.py").write_text("# test module")
    runner=LowerTurretSession(package)
    (references/"required.txt").write_text("lower-turret.png\nlower-seated.png\n",encoding="utf-8")
    (references/"lower-turret.png").write_bytes(b"test image")
    with patch("runtime_boarding.subprocess.Popen") as launch, \
         patch("runtime_boarding.tempfile.mkdtemp",return_value=str(tmp_path)):
        assert not runner.available
        runner.start()
        launch.assert_not_called()
        (references/"lower-seated.png").write_bytes(b"test image")
        assert runner.available
        doorway.unlink()
        assert not runner.available
        doorway.write_bytes(b"cargo doorway reference")
        (package/"cargo_door.py").unlink()
        assert not runner.available
        (package/"cargo_door.py").write_text("# test module")
        assert runner.available
        doorway.write_bytes(b"")
        runner.start()
        launch.assert_not_called()
        doorway.write_bytes(b"cargo doorway reference")
        runner.resume_until=float("inf")
        runner.start()
        command=launch.call_args.args[0]
        assert command==[sys.executable,"-B",str(package/"approach_demo.py"),str(tmp_path),"--lower-turret"]
        assert runner.running and not runner.boarded
        (tmp_path/"attempts.jsonl").write_text(json.dumps({"event":"COMPLETE","detail":"Seated in the lower turret."})+"\n")
        launch.return_value.poll.return_value=0
        runner.poll()
        assert runner.boarded and runner.status=="Seated in the lower turret." and not runner.running


def test_upper_turret_requires_both_reference_sets_and_dispatches_its_own_worker(tmp_path):
    package = tmp_path / "POC-Boarding-Route-01"
    package.mkdir()
    for filename in UpperTurretSession.required_files:
        (package / filename).parent.mkdir(parents=True, exist_ok=True)
        (package / filename).write_text("fixture")
    for folder, module in UpperTurretSession.training_modules:
        training = tmp_path / folder
        references = training / "checkpoint-references"
        references.mkdir(parents=True)
        (training / module).write_text("fixture")
        (references / "required.txt").write_text("station.png")
        (references / "station.png").write_bytes(b"station")
    upper_refs = tmp_path / "Perseus-Upper-Turret-Training" / "checkpoint-references"
    upper_panel = upper_refs / "station.png"
    upper_panel.unlink()
    runner = UpperTurretSession(package, wait_for_game=True)
    assert LowerTurretSession(package).available and not runner.available
    upper_panel.write_bytes(b"upper station")
    disconnect = package / "network-error-30013.png"
    disconnect.unlink()
    assert LowerTurretSession(package).available and not runner.available
    disconnect.write_bytes(b"network dialog")
    lower_panel = tmp_path / "Perseus-Lower-Turret-Training" / "checkpoint-references" / "station.png"
    lower_panel.write_bytes(b"")
    assert not runner.available
    lower_panel.write_bytes(b"shared seat and prompt")
    assert runner.available
    with patch("runtime_boarding.subprocess.Popen") as launch, \
         patch("runtime_boarding.tempfile.gettempdir", return_value=str(tmp_path)), \
         patch("runtime_boarding.tempfile.mkdtemp", return_value=str(tmp_path)) as directory:
        runner.start()
        directory.assert_called_once_with(prefix="AIMate-upper-turret-")
        assert launch.call_args.args[0] == [sys.executable, "-B", str(package / "approach_demo.py"),
                                            str(tmp_path), "--wait-for-game", "--upper-turret"]


def test_exit_turret_session_runs_its_worker_and_waits_for_on_foot_confirmation(tmp_path):
    package = tmp_path / "POC-Boarding-Route-01"
    package.mkdir()
    for name in LowerTurretSession.required_files:
        (package / name).write_text("fixture")
    training = tmp_path / "Perseus-Lower-Turret-Training"
    references = training / "checkpoint-references"
    references.mkdir(parents=True)
    (training / "turret_checkpoints.py").write_text("# fixture")
    (references / "required.txt").write_text("lower-seated.png")
    (references / "lower-seated.png").write_bytes(b"fixture")
    runner = ExitTurretSession(package, wait_for_game=True)
    assert not runner.available
    for name in ("exit_turret_route.py", "turret-exit-seat-y.png", "on-foot-interact-mode.png", "on-foot-pit-menu.png"):
        (package / name).write_bytes(b"fixture")
    assert runner.available
    with patch("runtime_boarding.subprocess.Popen") as launch, \
         patch("runtime_boarding.tempfile.mkdtemp", return_value=str(tmp_path)):
        runner.start()
        assert launch.call_args.args[0] == [sys.executable, "-B", str(package / "approach_demo.py"),
                                           str(tmp_path), "--wait-for-game", "--exit-turret"]
        def record(event, detail):
            with (tmp_path / "attempts.jsonl").open("a", encoding="utf8") as log:
                log.write(json.dumps({"event":event, "detail":detail}) + "\n")
        record("STAGE", "Released Y")
        launch.return_value.poll.return_value = None
        runner.poll()
        assert runner.running and not runner.completed
        record("COMPLETE", "Back on foot")
        record("END", "Inputs released")
        launch.return_value.poll.return_value = 0
        runner.poll()
        assert runner.completed and runner.status == "Back on foot" and not runner.running


def test_boarding_feedback_distinguishes_arrival_from_a_stop(tmp_path):
    (tmp_path/"approach_demo.py").touch()
    (tmp_path/"room-inside.jpg").touch()
    runner = BoardingSession(tmp_path)
    for event, message in (
        ("COMPLETE", "You are inside the RSI Perseus."),
        ("HALTED", "Elevator did not lower."),
    ):
        proc = Mock()
        proc.poll.return_value = 0
        with patch("runtime_boarding.subprocess.Popen", return_value=proc):
            runner.start()
        assert not runner.boarded
        with (runner.directory/"attempts.jsonl").open("w", encoding="utf8") as log:
            for kind, detail in (("STAGE", "Call the lift"), (event, message), ("END", "Inputs released")):
                log.write(json.dumps({"event":kind, "detail":detail}) + "\n")
        runner.poll()
        assert not runner.running
        assert runner.boarded == (event == "COMPLETE")
        assert message in runner.status
        if event == "HALTED":
            assert "Call the lift" in runner.status


def test_recent_named_approach_can_resume_but_new_or_completed_route_cannot(tmp_path):
    (tmp_path/"approach_demo.py").touch()
    (tmp_path/"room-inside.jpg").touch()
    runner = BoardingSession(tmp_path)
    proc = Mock()
    proc.poll.return_value = 0
    with patch("runtime_boarding.subprocess.Popen", return_value=proc) as launch:
        for event, resume in (("HALTED",False),("SETTLED",False),("COMPLETE",True),("HALTED",False)):
            runner.start()
            assert ("--resume-recognized" in launch.call_args.args[0]) == resume
            with (runner.directory/"attempts.jsonl").open("w",encoding="utf8") as out:
                out.write(json.dumps({"event":event,"detail":"fixture"}) + "\n")
            runner.poll()


if __name__ == "__main__":
    exercise_boarding_dashboard(Path(sys.argv[1]), sys.argv[2])

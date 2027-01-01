import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from runtime_action_queue import ActionQueue
from runtime_boarding import BoardingSession, LowerTurretSession, UpperTurretSession


def runner():
    session = Mock(running=False, available=True, completed=False, status="Ready")

    def start():
        session.running = True
        session.completed = False
        session.status = "Starting"

    session.start.side_effect = start
    return session


def test_fifo_waits_for_verified_arrival_and_worker_exit():
    ship, turret, invitation = runner(), runner(), runner()
    queue = ActionQueue({"ship": ship, "turret": turret, "invitation": invitation})
    assert queue.enqueue("ship") and queue.enqueue("turret") and queue.enqueue("invitation")
    assert queue.pending("turret") and not queue.pending("ship")
    assert not queue.enqueue("ship") and not queue.enqueue("turret")
    assert [row.state for row in queue.rows] == ["Running", "Queued", "Queued"]
    ship.completed, ship.status = True, "Inside the Perseus"
    queue.poll()
    assert queue.rows[0].detail == "Inside the Perseus"
    turret.start.assert_not_called()
    ship.running = False
    queue.poll()
    assert [row.state for row in queue.rows] == ["Complete", "Running", "Queued"]
    turret.start.assert_called_once_with()
    invitation.start.assert_not_called()
    turret.running, turret.completed, turret.status = False, True, "In the lower turret"
    queue.poll()
    assert queue.active_key == "invitation"
    invitation.running, invitation.completed = False, True
    queue.poll()
    queue.poll()
    assert queue.active_key is None and all(row.state == "Complete" for row in queue.rows)
    invitation.start.assert_called_once_with()
    assert queue.enqueue("ship") and len(queue.rows) == 1


def test_halt_cancels_dependents_and_keeps_reason():
    ship, turret = runner(), runner()
    queue = ActionQueue({"ship": ship, "turret": turret})
    queue.enqueue("ship")
    queue.enqueue("turret")
    ship.running, ship.status = False, "The lift did not descend"
    queue.poll()
    assert [row.state for row in queue.rows] == ["Failed", "Cancelled"]
    assert queue.rows[0].detail == ship.status and not queue.pending("turret")
    turret.start.assert_not_called()
    assert queue.active_key is None


def test_retry_keeps_successful_predecessor_and_runs_only_selected_row():
    ship, turret, invitation = runner(), runner(), runner()
    queue = ActionQueue({"ship": ship, "turret": turret, "invitation": invitation})
    for key in ("ship", "turret", "invitation"):
        queue.enqueue(key)
    ship.running, ship.completed, ship.status = False, True, "Inside the ship"
    queue.poll()
    turret.running, turret.status = False, "Lost the turret seat"
    queue.poll()
    assert [r.state for r in queue.rows] == ["Complete", "Failed", "Cancelled"]
    assert not queue.retry(0)
    assert queue.retry(1) and not queue.retry(1)
    assert [r.state for r in queue.rows] == ["Complete", "Running"]
    ship.start.assert_called_once()
    assert turret.start.call_count == 2
    invitation.start.assert_not_called()


def test_stop_drains_active_worker_and_blocks_racing_success():
    ship, turret = runner(), runner()
    queue = ActionQueue({"ship": ship, "turret": turret})
    queue.enqueue("ship")
    queue.enqueue("turret")
    queue.stop()
    queue.stop()
    ship.stop.assert_called_once_with()
    assert queue.active_key == "ship" and not queue.enqueue("turret")
    assert [row.state for row in queue.rows] == ["Stopped", "Cancelled"]
    ship.completed = True
    queue.poll()
    ship.running = False
    queue.poll()
    assert queue.active_key is None and queue.rows[0].state == "Stopped"
    turret.start.assert_not_called()
    assert queue.enqueue("turret")
    turret.start.assert_called_once_with()


@pytest.mark.parametrize("failure", ["unavailable", "start error", "silent start failure"])
def test_handoff_can_fail_after_first_action_succeeds(failure):
    ship, turret, last = runner(), runner(), runner()
    queue = ActionQueue({"ship": ship, "turret": turret, "last": last})
    for key in ("ship", "turret", "last"):
        queue.enqueue(key)
    if failure == "unavailable":
        turret.available = False
    elif failure == "start error":
        turret.start.side_effect = OSError("Worker unavailable")
    else:
        turret.start.side_effect = None
    ship.running, ship.completed = False, True
    queue.poll()
    assert [row.state for row in queue.rows] == ["Complete", "Failed", "Cancelled"]
    assert queue.rows[1].detail and queue.active_key is None
    last.start.assert_not_called()


def test_poll_error_releases_worker_before_another_request():
    ship, turret = runner(), runner()
    queue = ActionQueue({"ship": ship, "turret": turret})
    queue.enqueue("ship")
    queue.enqueue("turret")
    ship.poll.side_effect = ValueError("Invalid observation")
    queue.poll()
    queue.poll()
    ship.stop.assert_called_once_with()
    assert "Invalid observation" in queue.rows[0].detail
    assert not queue.enqueue("turret") and not queue.pending("turret")
    ship.running = False
    queue.poll()
    assert queue.active_key is None
    turret.start.assert_not_called()


@pytest.mark.parametrize("route, route_args", [(BoardingSession, []), (LowerTurretSession, ["--lower-turret"]),
                                                (UpperTurretSession, ["--upper-turret"])])
@pytest.mark.parametrize("dashboard", [False, True])
def test_focus_option_keeps_worker_directory_and_route_arguments(tmp_path, route, route_args, dashboard):
    options = {"wait_for_game": True} if dashboard else {}
    session = route(tmp_path, **options)
    with patch.object(route, "available", True), patch("runtime_boarding.subprocess.Popen") as launch, \
            patch("runtime_boarding.tempfile.gettempdir",return_value=str(tmp_path)), \
            patch("runtime_boarding.tempfile.mkdtemp", return_value=str(tmp_path)):
        session.start()
    command = launch.call_args.args[0]
    expected = (["--wait-for-game"] if dashboard else []) + route_args
    assert command == [sys.executable, "-B", str(tmp_path / "approach_demo.py"), str(tmp_path), *expected]


@pytest.mark.parametrize("session, station, frame", [
    (LowerTurretSession, "lower", "turret-landmark-lost.jpg"),
    (UpperTurretSession, "upper", "upper-turret-landmark-lost.jpg"),
])
def test_reopened_dashboard_can_retry_chair_after_focus_timeout(tmp_path, session, station, frame):
    import json
    import os
    seat = session(tmp_path, wait_for_game=True)
    previous = tmp_path / (seat.attempt_prefix + "original")
    previous.mkdir()
    (previous / frame).touch()
    halt = f"Halt: Lost the visual landmark during {station} station"
    (previous / "attempts.jsonl").write_text(
        json.dumps({"event": "HALTED", "detail": halt}) + '\n{"event":"END"}\n')
    waiting = tmp_path / (seat.attempt_prefix + "recent00")
    waiting.mkdir()
    log = waiting / "attempts.jsonl"
    log.write_text("\n".join(json.dumps({"event": name}) for name in
                             ("WAITING FOR GAME","START","HALTED","END")), encoding="utf8")
    os.utime(previous, (100,100))
    os.utime(waiting, (200,200))
    base = [f"--{station}-turret"]
    retry = base + [f"--resume-{station}-station", str(previous)]
    with patch("runtime_boarding.tempfile.gettempdir",return_value=str(tmp_path)):
        assert seat.worker_options(None) == retry
        manual = session(tmp_path)
        manual.status = halt
        assert manual.worker_options(previous) == retry
        (waiting / frame).touch()
        log.write_text('{"event":"CROP"}\n{"event":"STAGE"}\n'
                       '{"event":"HALTED","detail":"Halt: Lost the visual landmark during start"}\n'
                       '{"event":"END"}\n', encoding="utf8")
        assert seat.worker_options(None) == retry
        log.write_text('{"event":"CROP"}\n{"event":"W"}\n{"event":"HALTED"}\n', encoding="utf8")
        assert seat.worker_options(None) == base


def test_unreadable_final_log_releases_exited_worker_and_cancels_handoff(tmp_path):
    ship, turret = BoardingSession(tmp_path), runner()
    (tmp_path / "approach_demo.py").touch()
    (tmp_path / "room-inside.jpg").touch()
    queue = ActionQueue({"ship": ship, "turret": turret})
    with patch("runtime_boarding.subprocess.Popen") as launch, \
            patch("runtime_boarding.tempfile.mkdtemp", return_value=str(tmp_path)):
        queue.enqueue("ship")
    queue.enqueue("turret")
    # An inaccessible log path must not keep an already-exited process active.
    (tmp_path / "attempts.jsonl").mkdir()
    launch.return_value.poll.return_value = 0
    ship.boarded = True
    queue.poll()
    assert not ship.running and not ship.completed and queue.active_key is None
    assert [row.state for row in queue.rows] == ["Failed", "Cancelled"]
    launch.return_value.stdin.close.assert_called_once()
    turret.start.assert_not_called()


def test_retry_can_verify_previous_seat_entry_but_a_completed_run_supersedes_it(tmp_path):
    import json
    import os

    session = LowerTurretSession(tmp_path, wait_for_game=True)
    previous = tmp_path / (session.attempt_prefix + "atseat01")
    previous.mkdir()
    (previous / "turret-enter-prompt.jpg").touch()
    log = previous / "attempts.jsonl"
    station = {"event": "STAGE", "detail": "TURRET 02 LOWER confirmed. Approach its automatic door"}
    tapped = {"event": "STAGE", "detail": "Sent F once. Checking the view from the lower turret seat"}
    halted = {"event": "HALTED", "detail": "Game focus or source lost"}
    end = {"event": "END"}
    for stages, recover in (([station], False), ([tapped], False), ([station, tapped], True)):
        log.write_text("\n".join(map(json.dumps, [*stages, halted, end])), encoding="utf8")
        with patch("runtime_boarding.tempfile.gettempdir", return_value=str(tmp_path)):
            expected = ["--lower-turret"]
            if recover:
                expected.extend(("--resume-lower-station", str(previous)))
            assert session.worker_options(None) == expected
    finished = tmp_path / (session.attempt_prefix + "finished")
    finished.mkdir()
    (finished / "attempts.jsonl").write_text('{"event":"COMPLETE"}\n{"event":"END"}\n')
    os.utime(previous, (100, 100))
    os.utime(finished, (200, 200))
    with patch("runtime_boarding.tempfile.gettempdir", return_value=str(tmp_path)):
        assert session.worker_options(None) == ["--lower-turret"]


def test_dismiss_removes_only_selected_row_and_waits_for_release_before_handoff():
    ship, seat, exit_seat, party = (runner() for _ in range(4))
    queue = ActionQueue({"ship": ship, "seat": seat, "exit": exit_seat, "party": party})
    for key in ("ship", "seat", "exit", "party"):
        assert queue.enqueue(key)
    ids = {row.key: row.id for row in queue.rows}
    ship.completed, ship.running = True, False
    queue.poll()
    assert queue.dismiss(1) and queue.releasing
    assert not queue.dismiss(1)
    seat.stop.assert_called_once_with()
    queue.poll()
    exit_seat.start.assert_not_called()
    assert queue.dismiss(0) and queue.active_key == "seat"
    assert queue.dismiss(2)
    assert [(r.id, r.state) for r in queue.rows] == [(ids["seat"], "Stopping"), (ids["exit"], "Queued")]
    seat.running, seat.completed = False, True  # A late completion cannot override removal.
    queue.poll()
    assert [(r.id, r.state) for r in queue.rows] == [(ids["exit"], "Running")]
    party.start.assert_not_called()
    exit_seat.running = False
    queue.poll()
    assert queue.rows[0].state == "Failed" and queue.dismiss(0)
    assert not queue.rows and not queue.dismiss(0)
    assert queue.enqueue("seat") and queue.rows[0].id != ids["seat"]


def test_global_stop_during_dismissal_also_stops_successors():
    ship, seat = runner(), runner()
    queue = ActionQueue({"ship": ship, "seat": seat})
    queue.enqueue("ship")
    queue.enqueue("seat")
    assert queue.dismiss(0)
    queue.stop()
    ship.running = False
    queue.poll()
    ship.stop.assert_called_once_with()
    seat.start.assert_not_called()
    assert [r.state for r in queue.rows] == ["Stopped", "Cancelled"]
    assert queue.dismiss(1) and queue.dismiss(0)


def test_dismiss_immediately_hands_off_if_input_is_already_released():
    party, seat = runner(), runner()
    party.stop.side_effect = lambda: setattr(party, "running", False)
    queue = ActionQueue({"party": party, "seat": seat})
    queue.enqueue("party")
    queue.enqueue("seat")
    assert queue.dismiss(0) and queue.active_key == "seat"
    assert [r.key for r in queue.rows] == ["seat"]


def test_dismiss_stalled_worker_exits_only_after_acknowledging_input_release(tmp_path):
    import time

    # Exercise the real process and pipe used by the dashboard. This worker stays
    # alive even after receiving Stop, as a hung capture or HUD would.
    worker = tmp_path / "approach_demo.py"
    worker.write_text(
        "import sys, time\nfrom pathlib import Path\n"
        "directory = Path(sys.argv[1])\n"
        "sys.stdin.buffer.read()\n(directory/'stopped').touch()\n"
        "while True: time.sleep(1)\n", encoding="utf-8")
    (tmp_path / "room-inside.jpg").touch()
    session, next_action = BoardingSession(tmp_path), runner()
    queue = ActionQueue({"ship": session, "seat": next_action})
    with patch("runtime_boarding.tempfile.mkdtemp", return_value=str(tmp_path)):
        assert queue.enqueue("ship")
    process = session.process
    try:
        assert queue.enqueue("seat") and queue.dismiss(0)
        session.stop_deadline = 0
        deadline = time.monotonic() + 5
        while not (tmp_path / "stopped").is_file() and time.monotonic() < deadline:
            time.sleep(.01)
        assert (tmp_path / "stopped").is_file()
        queue.poll()
        assert session.running and queue.active_key == "ship"
        (tmp_path / "attempts.jsonl").write_text('{"event":"INPUTS RELEASED","detail":"Released"}\n')
        queue.poll()
        process.wait(timeout=5)
        queue.poll()
        assert not session.running and queue.active_key == "seat"
        next_action.start.assert_called_once_with()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)

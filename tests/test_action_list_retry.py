import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def test_failed_ship_releases_controls_and_cancelled_turret_can_run_in_same_window(tmp_path):
    result = subprocess.run([sys.executable, "-B", __file__, str(tmp_path / "prefs.json")],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr


def test_dismiss_controls_remove_intended_rows_and_wait_for_input_release(tmp_path):
    result = subprocess.run([sys.executable, "-B", __file__, str(tmp_path / "prefs.json"), "dismiss"],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr


def exercise_dismiss(prefs):
    import tkinter as tk
    from aimate_boarding_runtime import build_ui
    from runtime_action_list import ActionList
    from runtime_game_actions import WindowsGamePort

    root = tk.Tk()
    root.withdraw()
    ship, turret, leave = [Mock(available=True, running=False, completed=False, boarded=False,
                                status="Ready") for _ in range(3)]
    for route in (ship, turret, leave):
        route.start.side_effect = lambda r=route: setattr(r, "running", True)
    port = Mock(spec=WindowsGamePort)
    port.detector = None
    port.held.return_value = False
    def poll():
        root.after(100)
        root.update()

    lists = []
    def capture_list(*args):
        lists.append(ActionList(*args))
        return lists[-1]

    try:
        with patch("runtime_boarding.BoardingSession", return_value=ship), \
             patch("runtime_boarding.LowerTurretSession", return_value=turret), \
             patch("runtime_boarding.ExitTurretSession", return_value=leave), \
             patch("runtime_action_list.ActionList", side_effect=capture_list):
            _, _, _, _, buttons, _ = build_ui(root, prefs, port)
        controls = {b.master.winfo_name(): b for b in buttons}
        panel, = lists
        def cross(index):
            return panel.cards[index][0].children["dismiss"]

        for key in ("board_ship", "board_lower_turret", "exit_turret"):
            controls[key].invoke()
        original_ship = panel.rows[0]
        assert all(cross(i).cget("text") == "×" for i in range(3))
        cross(0).invoke()
        ship.stop.assert_called_once()
        assert panel.rows[0].state == "Stopping" and cross(0).instate(["disabled"])
        assert cross(2).instate(["!disabled"])
        cross(2).invoke()
        turret.start.assert_not_called()
        leave.start.assert_not_called()
        assert len(panel.rows) == 2

        ship.running = False
        poll()
        turret.start.assert_called_once()
        assert len(panel.rows) == 1 and panel.rows[0].key == "board_lower_turret"
        turret.running = False
        turret.completed = True
        poll()
        assert panel.rows[0].state == "Complete"
        cross(0).invoke()
        assert not panel.rows and panel.empty.winfo_manager()

        controls["board_ship"].invoke()
        panel.dismiss(0, original_ship)
        assert panel.rows[0].state == "Running" and ship.stop.call_count == 1
        ship.running = False
        ship.status = "Could not reach the ship"
        poll()
        assert panel.rows[0].state == "Failed"
        cross(0).invoke()
        assert not panel.rows
    finally:
        root.destroy()


def exercise(prefs):
    import tkinter as tk
    from aimate_boarding_runtime import build_ui
    from runtime_game_actions import WindowsGamePort

    root = tk.Tk()
    root.withdraw()
    ship, turret = [Mock(available=True, running=False, completed=False, boarded=False,
                         status="Ready") for _ in range(2)]
    for route in (ship, turret):
        route.start.side_effect = lambda r=route: setattr(r, "running", True)
    port = Mock(spec=WindowsGamePort)
    port.detector = None
    port.held.return_value = False

    def poll():
        root.after(100)
        root.update()

    def retry_buttons(widget):
        buttons = []
        for child in widget.winfo_children():
            if child.winfo_name() == "retry":
                buttons.append(child)
            buttons.extend(retry_buttons(child))
        return buttons

    try:
        with patch("runtime_boarding.BoardingSession", return_value=ship), \
             patch("runtime_boarding.LowerTurretSession", return_value=turret):
            _, page, _, _, buttons, _ = build_ui(root, prefs, port)
        controls = {b.master.winfo_name(): b for b in buttons}
        rail = page.children["triggered_actions"]
        controls["board_ship"].invoke()
        controls["board_lower_turret"].invoke()
        ship.poll.side_effect = OSError("Could not verify the final ship interior")
        poll()
        assert ship.stop.called and not retry_buttons(rail)
        assert controls["board_lower_turret"].instate(["disabled"])
        ship.running = False
        poll()
        retry_ship, run_turret = retry_buttons(rail)
        assert retry_ship.cget("text") == "Retry" and run_turret.cget("text") == "Run now"
        assert controls["board_lower_turret"].instate(["!disabled"])
        run_turret.invoke()
        turret.start.assert_called_once()
        assert not retry_buttons(rail)
        turret.running, turret.status = False, "Lost the visual landmark during lower station"
        poll()
        retry_turret, = retry_buttons(rail)
        retry_turret.invoke()
        assert turret.start.call_count == 2 and ship.start.call_count == 1
    finally:
        root.destroy()


if __name__ == "__main__":
    (exercise_dismiss if sys.argv[2:] == ["dismiss"] else exercise)(Path(sys.argv[1]))

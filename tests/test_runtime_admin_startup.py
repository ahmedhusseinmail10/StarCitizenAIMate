"""Check live startup ordering with a generated shell API; never elevate or send input."""
import ctypes
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import aimate_boarding_runtime as runtime


@pytest.mark.parametrize("admin", [False, True, None])
def test_windows_startup_checks_active_administrator_first(monkeypatch, admin):
    calls = []

    def membership():
        calls.append("administrator")
        if admin is None:
            raise OSError("token unavailable")
        return admin

    def set_app_id(value):
        calls.append("app_id")
        raise StopIteration

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "argv", ["aimate_boarding_runtime.py"])
    shell = SimpleNamespace(IsUserAnAdmin=membership, SetCurrentProcessExplicitAppUserModelID=set_app_id)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=shell), raising=False)
    if admin:
        with pytest.raises(StopIteration):
            runtime.main()
        assert calls == ["administrator", "app_id"]
    else:
        with pytest.raises(SystemExit, match="administrator privileges"):
            runtime.main()
        assert calls == ["administrator"]


def test_replay_needs_no_live_windows_initialization(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "argv", ["aimate_boarding_runtime.py", "--replay-missions", "fixture"])
    monkeypatch.setitem(sys.modules, "mission_replay", SimpleNamespace(main=lambda args: tuple(args)))
    assert runtime.main() == ("fixture",)

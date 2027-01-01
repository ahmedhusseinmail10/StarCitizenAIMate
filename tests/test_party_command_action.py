"""One deliberate party command, with generated observations and an in-memory sender."""
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from runtime_game_actions import GameActions
from test_runtime_game_actions import GAME, Port


@pytest.fixture
def session():
    port = Port()
    state = SimpleNamespace(now=0., label="party_invitation", frame_size=(8, 8), reads=0,
                            closes=0, sent=[])
    def close():
        state.closes += 1
    keys = SimpleNamespace(escape=False, take=lambda: (False, []), close=close)
    port.listen = lambda: keys
    port.grab = lambda target: Image.new("L", state.frame_size)
    def read(frame):
        state.reads += 1
        return state.label
    port.detector = SimpleNamespace(classify=read)
    def accept(target, listener, check_fresh):
        check_fresh()
        state.sent.append(target)
    port.accept = accept
    actions = GameActions(port, lambda: state.now)
    def tick(at):
        state.now = at
        actions.tick()
    return actions, port, state, tick


def test_explicit_request_once_after_qualifying_focus(session):
    actions, port, state, tick = session
    actions.toggle_auto("party_invitation")  # An obsolete automatic enable cannot arm input.
    tick(1)
    assert not actions.running and state.reads == 0
    port.target = None
    actions.request_party_invitation()
    tick(2)
    assert actions.party_pending and not actions.auto and state.reads == 0
    port.target = GAME
    tick(2.25)
    assert not state.sent
    tick(2.5)
    assert state.sent == [GAME] and not actions.running and state.closes == 1
    state.label = "no_prompt"
    tick(3)
    state.label = "party_invitation"
    tick(4)
    assert state.sent == [GAME] and state.reads == 2
    actions.request_party_invitation()
    tick(4.25)
    tick(4.5)
    assert state.sent == [GAME, GAME] and state.closes == 2


@pytest.mark.parametrize("reason", ["cancel", "stop", "escape", "focus", "replaced", "timeout"])
def test_request_cannot_dispatch_after_disarm(session, reason):
    actions, port, state, tick = session
    actions.request_party_invitation()
    tick(.1)
    if reason == "cancel":
        actions.cancel_party_invitation()
    elif reason == "stop":
        actions.stop()
    elif reason == "escape":
        port.keys.add(27)
    elif reason == "focus":
        port.target = None
    elif reason == "replaced":
        port.target = (*GAME, 2)
    else:
        state.now = 4.75
        actions.request_party_invitation()  # Duplicate delivery must not extend the deadline.
    tick(5 if reason == "timeout" else .4)
    port.target = GAME
    tick(6)
    assert not state.sent and not actions.running and state.closes == 1


@pytest.mark.parametrize("stage", ["ocr", "before_input", "new_request_before_input"])
def test_deadline_and_request_identity_checked_at_dispatch(session, stage):
    actions, port, state, tick = session
    actions.request_party_invitation()
    tick(4.6)
    if stage == "ocr":
        def read(frame):
            state.now = 5.
            return state.label
        port.detector.classify = read
    else:
        insert = port.accept
        def interrupt(target, listener, check_fresh):
            if stage == "before_input":
                state.now = 5.
            else:
                actions.cancel_party_invitation()
                actions.request_party_invitation()
            insert(target, listener, check_fresh)
        port.accept = interrupt
    tick(4.85)
    assert not state.sent and actions.party_pending == (stage == "new_request_before_input")


def test_requires_new_matching_frames_and_preserves_other_features(session):
    actions, port, state, tick = session
    actions.toggle_auto("shared_mission")
    actions.keep_active(True)
    tick(0.)
    tick(.25)
    actions.request_party_invitation()
    tick(.5)
    assert not state.sent
    state.label = "uncertain"
    tick(.75)
    state.label = "party_invitation"
    tick(1.)
    state.frame_size = (9, 9)
    tick(1.25)
    assert not state.sent
    tick(1.5)
    assert state.sent == [GAME] and not actions.party_pending
    assert actions.auto == {"shared_mission"} and actions.activity and state.closes == 0
    actions.stop()
    assert state.closes == 1

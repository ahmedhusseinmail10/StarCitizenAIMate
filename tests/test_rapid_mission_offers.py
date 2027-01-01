"""Generated same-title offers, controlled time, and an in-memory input sink."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prompt_events import PromptEvents
from prompt_ocr import LivePromptOCR
from runtime_game_actions import GameActions
from test_mission_slot_recovery import SlotReader, viewport
from test_runtime_game_actions import GAME, Port


@pytest.mark.parametrize("party_enabled", [False, True])
def test_two_identical_missions_with_short_clear(monkeypatch, party_enabled):
    title = "contract shared: generated offer"
    reader = SlotReader()
    port = Port()
    port.detector = LivePromptOCR(reader)
    port.grab_mission = lambda target: viewport(bool(reader.wide))
    # The combined rules consult the party reader when the mission title clears.
    monkeypatch.setattr("prompt_ocr.read_regions", lambda *args: ([], [(200, 50, "330")]))
    def accept(target, keys, check_fresh):
        check_fresh()
        port.events.append(target)
    port.accept = accept
    now = [0.]
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    if party_enabled:
        actions.request_party_invitation()

    def show(visible, ticks):
        reader.wide = reader.slot = (title,) if visible else ()
        for _ in range(ticks):
            now[0] += .25
            actions.tick()

    show(True, 8)
    assert port.events == [GAME]
    show(False, 1)
    show(True, 8)
    assert port.events == [GAME, GAME]


def test_single_verified_clear_only_qualifies_the_next_exact_mission():
    events = PromptEvents()
    events.mark_dispatched("shared_mission")
    events.observe("no_prompt", 0.)
    assert events.observe("party_invitation", .25) is None
    assert events.observe("party_invitation", .5) is None
    assert events.observe("shared_mission", .75, exact_mission_title=True) is None


@pytest.mark.parametrize("slot_recognizes", [True, False])
def test_textured_return_after_one_clear_requires_slot_confirmation(slot_recognizes):
    title = ("contract shared: generated offer",)
    reader = SlotReader(title)
    port = Port()
    port.detector = LivePromptOCR(reader)
    textured = True
    port.grab_mission = lambda target: viewport(textured)
    now = [0.]
    def accept(target, keys, check_fresh):
        check_fresh()
        port.events.append(target)
    port.accept = accept
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    def sample():
        now[0] += .25
        actions.tick()
    sample()
    assert port.events == [GAME]
    reader.wide = reader.slot = ()
    textured = False
    sample()
    # The new banner or background has visible edges; its first broad OCR pass is empty.
    textured = True
    reader.slot = title if slot_recognizes else ()
    sample()
    assert (940, 56) in reader.calls
    expected = [GAME, GAME] if slot_recognizes else [GAME]
    assert port.events == expected
    # Failed corroboration is an uncertain observation, not another clear HUD.
    reader.wide = title
    sample()
    assert port.events == expected


@pytest.mark.parametrize("interruption", ["uncertain", "other_notification", "gap", "reset"])
def test_interrupted_clear_cannot_arm(interruption):
    events = PromptEvents()
    events.mark_dispatched("shared_mission")
    events.observe("no_prompt", 0.)
    if interruption == "gap":
        when = events.max_gap + .25
    elif interruption == "reset":
        # The controller calls this on focus/geometry changes and stale frames.
        events.reset_continuity()
        when = .25
    else:
        events.observe(interruption, .25)
        when = .5
    assert events.observe("shared_mission", when, exact_mission_title=True) is None


def test_nonexact_mission_cannot_use_single_clear():
    events = PromptEvents()
    events.mark_dispatched("shared_mission")
    events.observe("no_prompt", 0.)
    for when in (.25, .5, .75, 1.):
        assert events.observe("shared_mission", when) is None


@pytest.mark.parametrize("previous", ["party_invitation", None])
def test_single_clear_does_not_shorten_other_origin_dispatch(previous):
    events = PromptEvents()
    if previous is None:
        events.mark_dispatched()
    else:
        events.mark_dispatched(previous)
    events.observe("no_prompt", 0.)
    assert events.observe("shared_mission", .25, exact_mission_title=True) is None


@pytest.mark.parametrize("previous", ["party_invitation", None])
def test_party_and_unspecified_dispatch_still_need_full_clear(previous):
    events = PromptEvents()
    if previous is None:
        events.mark_dispatched()
    else:
        events.mark_dispatched(previous)
    for timestamp in (0., .25, .5, .75):
        events.observe("no_prompt", timestamp)
        assert not events.ready
    events.observe("no_prompt", 1.)
    assert events.ready

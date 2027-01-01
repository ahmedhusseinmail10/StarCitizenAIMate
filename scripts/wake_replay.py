"""Gate authored transcripts on a provisional fixture turn clock, without audio.

Each call starts closed. A matching, fresh wake opens its own ID for the next
timeout_turns consecutive sequence positions (last position inclusive). The
next command attempt consumes the window. Delivery must equal origin_seq for
either event to be fresh. Both numbers and the phrase are fixture assertions.
Reset and cancel_wake retire only the window; deduplication lasts the session.
Previously enabled mission authority can still process observations while this
command gate is closed. Only an authorized transcript can change mission mode.
This one-session replay writes no state and has no real-time expiry mechanism.
Reported gate and next_turn_eligible describe the next sequence position.
The complete fixture is checked before private synthetic task evaluation.
There is no dispatcher hook. Do not substitute a side-effecting executor:
atomic publication alone would not roll back previously executed actions.
"""
import sys

from mission_replay import identifier, main as fixture_cli, validate_event
from transcript_replay import PHRASES, replay_transcripts


def fields(obj, names):
    if not isinstance(obj, dict) or set(obj) != set(names):
        raise ValueError("Missing or unexpected wake replay fields")


def first_delivery(history, key, payload):
    identifier(key)
    if key in history:
        if history[key] != payload:
            raise ValueError("Conflicting reuse of a wake or request ID")
        return False
    history[key] = payload
    return True


def validate_observation(event, seq, lifetimes, types):
    kind = event["kind"]
    if kind == "absent":
        validate_event(event, seq, set())
        return
    _, issued, expires = validate_event(event, seq, {"party","offer_id","issued_seq","expires_seq"})
    key = (event["party"], event["offer_id"])
    if lifetimes.setdefault(key, (issued, expires)) != (issued, expires):
        raise ValueError("Conflicting lifetime for an offer identity")
    # Uncertain observations carry timing but do not establish an offer type.
    if kind != "uncertain" and types.setdefault(key, kind) != kind:
        raise ValueError("Conflicting type for an offer identity")


def replay_wake(doc):
    fields(doc, ("party", "wake_phrase", "timeout_turns", "events"))
    party = identifier(doc["party"])
    phrase = identifier(doc["wake_phrase"])
    timeout = doc["timeout_turns"]
    if type(timeout) is not int or timeout < 1 or not isinstance(doc["events"], list):
        raise ValueError("Expected positive integer timeout_turns and an event list")
    wake_id = last_valid = None
    wakes, requests = {}, {}
    lifetimes, types = {}, {}
    turns, trace = [], []
    for seq, e in enumerate(doc["events"], 1):
        if not isinstance(e, dict) or type(e.get("seq")) is not int or e["seq"] != seq:
            raise ValueError("Expected consecutive integer turn numbers starting at 1")
        kind = e.get("kind")
        expired = last_valid is not None and seq > last_valid
        if expired:
            wake_id = last_valid = None
        before = wake_id
        cancellation = None
        turn = {"seq":seq, "kind":"absent"}
        if kind in ("wake", "command"):
            origin = e.get("origin_seq")
            if type(origin) is not int or not 1 <= origin <= seq:
                raise ValueError("Expected an original turn at or before delivery")
            token = identifier(e.get("wake_id"))
        if kind == "wake":
            fields(e, ("seq","kind","wake_id","origin_seq","text"))
            text = identifier(e["text"])
            new = first_delivery(wakes, token, (origin, text))
            wake_id = last_valid = None
            if not new:
                reason = "duplicate_wake"
            elif origin != seq:
                reason = "stale_wake"
            elif text != phrase:
                reason = "phrase_mismatch"
            else:
                wake_id, last_valid = token, seq + timeout
                reason = "opened"
        elif kind == "command":
            selection = ("party","offer_id","observed_seq")
            has_selection = any(k in e for k in selection)
            fields(e, ("seq","kind","wake_id","origin_seq","text","request_id") +
                   (selection if has_selection else ()))
            text = identifier(e["text"])
            normalized = " ".join(text.casefold().split()).removesuffix(".")
            binding = {}
            if has_selection:
                if type(e["observed_seq"]) is not int or not 1 <= e["observed_seq"] < seq:
                    raise ValueError("Expected a prior invitation observation turn")
                binding = dict(party=identifier(e["party"]), offer_id=identifier(e["offer_id"]),
                               observed_seq=e["observed_seq"])
            new = first_delivery(requests, e["request_id"], (origin,token,normalized,tuple(binding.items())))
            wake_id = last_valid = None  # Every command attempt spends or invalidates the window.
            if not new:
                reason = "duplicate_request"
            elif origin != seq:
                reason = "stale_command"
            elif before is None:
                reason = "expired" if expired else "closed"
            elif token != before:
                reason = "wrong_wake"
            elif normalized not in PHRASES:
                reason = "unsupported_phrase"
            else:
                command, action = PHRASES[normalized]
                if (command.key == "party" and not binding) or (command.key == "mission" and binding and action != "cancel"):
                    reason = "invalid_command_context"
                else:
                    reason = "forwarded"
                    turn = dict(seq=seq, kind="transcript", text=text, request_id=e["request_id"], **binding)
            if PHRASES.get(normalized, (None, None))[1] == "cancel":
                cancellation = "forwarded" if reason == "forwarded" else "not_forwarded"
        elif kind in ("reset", "cancel_wake"):
            fields(e, ("seq","kind"))
            wake_id = last_valid = None
            reason = kind
        elif kind in ("party_mission","party_invitation","uncertain","absent"):
            turn = dict(e)
            validate_observation(turn, seq, lifetimes, types)
            reason = "observation"
        else:
            raise ValueError("Unknown wake replay event kind")
        turns.append(turn)
        eligible = last_valid is not None and seq < last_valid
        trace.append(dict(seq=seq, kind=kind, reason=reason, expired=expired, dispatched=turn["kind"]=="transcript",
                          gate="open" if eligible else "closed", next_turn_eligible=eligible,
                          wake_id=wake_id if eligible else None, last_valid_seq=last_valid))
        if cancellation is not None or kind in ("reset", "cancel_wake"):
            trace[-1]["mission_cancellation"] = cancellation or "not_forwarded"

    # Everything above is validation/translation, with no calls into the tasks.
    task = replay_transcripts({"party":party, "events":turns})
    mode, request = "off", None
    for row, outcome in zip(trace, task["outcomes"]):
        if "active_mode" in outcome:  # Actual post-transcript authority, including a successful cancel.
            mode, request = outcome["active_mode"], outcome["active_request"]
        elif mode == "next" and outcome.get("mission", {}).get("outcome") == "would_accept":
            mode, request = "off", None  # Existing task consumed the one-shot request on this observation.
        row.update(active_mode=mode, active_request=request)
    ready = bool(trace and trace[-1]["next_turn_eligible"])
    return dict(mode="synthetic_wake_replay", gate="open" if ready else "closed", next_turn_eligible=ready,
                dispatch_count=sum(row["dispatched"] for row in trace), turns=trace, task=task)


if __name__ == "__main__":
    fixture_cli(sys.argv[1:], replay_wake)

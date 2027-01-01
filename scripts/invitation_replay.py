"""Offline decisions about a specifically requested, currently visible party invitation."""
from mission_replay import validate_event


def replay_invitation(document):
    """Replay one synthetic session. Requests never arm acceptance of a future invitation."""
    if not isinstance(document, dict) or set(document) != {"events"} or not isinstance(document["events"], list):
        raise ValueError("Expected an invitation replay with an events list")
    visible = None
    requests, accepted = set(), set()
    identities = {}
    outcomes = []
    for index, event in enumerate(document["events"], 1):
        if not isinstance(event, dict):
            raise ValueError("Expected an event object")
        kind = event.get("kind")
        if kind in ("party_invitation", "party_mission"):
            fields = {"party", "offer_id", "issued_seq", "expires_seq"}
        elif kind == "request_invitation":
            fields = {"party", "offer_id", "request_id", "observed_seq"}
        elif kind in ("uncertain", "absent", "cancel"):
            fields = set()
        else:
            raise ValueError("Unknown invitation replay event")
        seq, issued, expires = validate_event(event, index, fields)
        previous, visible = visible, None
        result = {"seq": seq, "kind": kind}
        if kind in ("party_invitation", "party_mission"):
            key = (event["party"], event["offer_id"])
            identity = (kind, issued, expires)
            if identities.setdefault(key, identity) != identity:
                raise ValueError("Conflicting type or lifetime for an offer identity")
            result["outcome"] = "ineligible"
            if kind == "party_invitation" and seq < expires and key not in accepted:
                visible = event
                result["outcome"] = "visible"
        elif kind == "request_invitation":
            observed = event["observed_seq"]
            if type(observed) is not int or not 1 <= observed < seq:
                raise ValueError("Expected a prior observation sequence")
            key = (event["party"], event["offer_id"])
            request = event["request_id"]
            result["outcome"] = "no_current_match"
            if request in requests or key in accepted:
                result["outcome"] = "duplicate"
            elif (previous and observed == previous["seq"] and key == (previous["party"], previous["offer_id"])
                  and seq < previous["expires_seq"]):
                accepted.add(key)
                result.update(outcome="would_accept_invitation", request_id=request, party=key[0],
                              offer_id=key[1], observed_seq=observed, issued_seq=previous["issued_seq"],
                              expires_seq=previous["expires_seq"])
            requests.add(request)
        else:
            result["outcome"] = "cleared"
        outcomes.append(result)
    return {"mode": "synthetic_replay", "command": "party", "outcomes": outcomes}


def replay_auto_invitation(document):
    """Exercise persistent Accept Party using labeled offline observations."""
    if not isinstance(document, dict) or set(document) != {"events"} or not isinstance(document["events"], list):
        raise ValueError("Expected an events list")
    enabled = focused = False
    previous = None
    identities = {}
    consumed = set()
    outcomes = []
    for index, event in enumerate(document["events"], 1):
        if not isinstance(event, dict):
            raise ValueError("Expected an event object")
        kind = event.get("kind")
        current = None
        if kind in ("party_invitation", "party_mission"):
            seq, issued, expires = validate_event(event, index, {"party", "offer_id", "issued_seq", "expires_seq"})
            key = (event["party"], event["offer_id"])
            identity = (kind, issued, expires)
            if identities.setdefault(key, identity) != identity:
                raise ValueError("Conflicting invitation identity")
            outcome = "withheld"
            if enabled and focused and kind == "party_invitation" and seq < expires and key not in consumed:
                current = key
                outcome = "await_confirmation"
                if current == previous:
                    consumed.add(key)
                    outcome = "would_accept_invitation"
        else:
            validate_event(event, index, set())
            if kind == "enable":
                enabled = True
            elif kind == "focus_game":
                focused = True
            elif kind == "focus_lost":
                enabled = focused = False
            elif kind == "stop":
                enabled = False
            elif kind not in ("uncertain", "absent", "other_notification"):
                raise ValueError("Unknown auto invitation event")
            outcome = kind
        previous = current
        outcomes.append({"seq": index, "outcome": outcome})
    return {"mode": "synthetic_replay", "command": "auto_party_invitation", "enabled": enabled,
            "outcomes": outcomes}

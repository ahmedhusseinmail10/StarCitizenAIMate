"""Party mission modes over ordered synthetic observations. No game I/O backend."""
import argparse
import json
from pathlib import Path


def identifier(value):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("Expected a nonempty identifier without surrounding whitespace")
    return value


def validate_event(event, expected_seq, fields, *, default_issue=None):
    if set(event) != {"seq", "kind"} | fields:
        raise ValueError(f"Unexpected or missing fields for {event.get('kind')}")
    seq = event["seq"]
    if type(seq) is not int or seq != expected_seq:
        raise ValueError("Expected consecutive sequence numbers starting at 1")
    for name in fields - {"issued_seq", "expires_seq", "observed_seq"}:
        identifier(event[name])
    issued = event.get("issued_seq", seq if default_issue is None else default_issue)
    expires = event.get("expires_seq")
    if type(issued) is not int or not 1 <= issued <= seq:
        raise ValueError("Invalid offer issue sequence")
    if "expires_seq" in event and (type(expires) is not int or expires <= issued):
        raise ValueError("Invalid offer expiry sequence")
    return seq, issued, expires


class PartyMissionTask:
    """One party and one session per instance; all state is local to this replay."""

    def __init__(self, party):
        self.party = identifier(party)
        self.sequence = 0
        self.mode = "off"
        self.request = None
        self.armed_at = 0
        self.requests = set()
        self.offers = {}

    @property
    def pending(self):
        return self.request if self.mode == "next" else None

    def skip(self, seq):
        """Advance past an unrelated replay event without changing mission authority."""
        validate_event({"kind": "skip", "seq": seq}, self.sequence + 1, set())
        self.sequence = seq

    def apply(self, event):
        if not isinstance(event, dict):
            raise ValueError("Expected an event object")
        kind = event.get("kind")
        fields = set()
        if kind in ("request_next", "request_auto"):
            fields.add("request_id")
        elif kind in ("party_mission", "party_invitation", "uncertain"):
            fields.update(("party", "offer_id"))
            fields.update(event.keys() & {"issued_seq", "expires_seq"})
        elif kind != "cancel":
            raise ValueError("Unknown event kind")
        default_issue = None
        if "offer_id" in fields:
            key = (identifier(event.get("party")), identifier(event.get("offer_id")))
            previously_seen = key in self.offers
            first_seen, default_issue, known_expiry = self.offers.get(key, (self.sequence + 1, None, None))
        seq, issued, expires = validate_event(event, self.sequence + 1, fields, default_issue=default_issue)
        if "offer_id" in fields:
            # Pin the issue sequence used for the first decision. A repeat cannot
            # retrospectively change its freshness or expire it at first sight.
            if previously_seen and (issued != default_issue or
                    (expires is not None and known_expiry is not None and expires != known_expiry) or
                    (expires is not None and known_expiry is None and expires <= first_seen)):
                raise ValueError("Conflicting lifetime for an offer identity")
            self.offers[key] = (first_seen, issued, event.get("expires_seq", known_expiry))
        self.sequence = seq
        result = {"seq": seq, "kind": kind}
        if kind == "cancel":
            self.mode, self.request = "off", None
            result["outcome"] = "cancelled"
        elif kind in ("request_next", "request_auto"):
            request = event["request_id"]
            mode = "next" if kind == "request_next" else "auto"
            if request in self.requests or self.mode == mode:
                result["outcome"] = "no_new_request"
            else:
                self.mode, self.request, self.armed_at = mode, request, seq
                result["outcome"] = "armed" if mode == "next" else "auto_enabled"
            self.requests.add(request)
        else:
            party, offer = event["party"], event["offer_id"]
            if kind != "party_mission" or party != self.party:
                result["outcome"] = "ineligible"
            elif previously_seen:
                result["outcome"] = "previously_seen"
            elif self.mode == "off":
                result["outcome"] = "no_request"
            elif issued <= self.armed_at or (expires is not None and seq >= expires):
                result["outcome"] = "stale_offer"
            else:
                result.update(outcome="would_accept", request_id=self.request, party=party, offer_id=offer)
                if self.mode == "next":
                    self.mode, self.request = "off", None
        return result


class NextMission(PartyMissionTask):
    """One-shot entry point: automatic mode is outside its contract."""

    def apply(self, event):
        if isinstance(event, dict) and event.get("kind") == "request_auto":
            raise ValueError("request_auto is unavailable in next-only replay")
        return super().apply(event)


def replay(document, task_type=PartyMissionTask):
    if not isinstance(document, dict) or set(document) != {"party", "events"}:
        raise ValueError("Expected party and events")
    if not isinstance(document["events"], list):
        raise ValueError("Expected a list of events")
    task = task_type(document["party"])
    outcomes = [task.apply(event) for event in document["events"]]
    return {"mode": "synthetic_replay", "command": "mission", "outcomes": outcomes,
            "pending_request": task.pending,
            "active_mode": task.mode, "active_request": task.request}


def replay_next(document):
    return replay(document, NextMission)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def main(argv, run_replay=replay):
    parser = argparse.ArgumentParser(description=run_replay.__doc__ or __doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args(argv)
    try:
        document = json.loads(args.fixture.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        report = run_replay(document)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Invalid replay: {error}\n")
    print(json.dumps(report, indent=2))

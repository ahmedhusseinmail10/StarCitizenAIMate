"""Route exact command transcripts in one synthetic, ordered, offline party session."""
from aimate_boarding_runtime import COMMANDS
from invitation_replay import replay_invitation
from mission_replay import PartyMissionTask, identifier, validate_event


# These entries dispatch only to replay tasks. GUI availability is unchanged.
REGISTERED = {command.key: command for command in COMMANDS}
PHRASES = {
    "accept the next shared mission": (REGISTERED["mission"], "request_next"),
    "accept all mission shares from my party": (REGISTERED["mission"], "request_auto"),
    "cancel mission acceptance": (REGISTERED["mission"], "cancel"),
    REGISTERED["party"].title.casefold(): (REGISTERED["party"], "request_invitation"),
}


def replay_transcripts(document):
    if (not isinstance(document, dict) or set(document) != {"party", "events"}
            or not isinstance(document["events"], list)):
        raise ValueError("Expected a party and an ordered events list")
    mission = PartyMissionTask(document["party"])
    request_bindings = {}
    invitation_events = []
    outcomes = []
    for seq, event in enumerate(document["events"], 1):
        if not isinstance(event, dict):
            raise ValueError("Expected an event object")
        kind = event.get("kind")
        invitation = {"kind": "absent", "seq": seq}
        mission_event = None
        row = {"seq": seq, "kind": kind}
        if kind == "transcript":
            binding = {"party", "offer_id", "observed_seq"}
            fields = {"text", "request_id"} | (binding & event.keys())
            validate_event(event, seq, fields)
            request = identifier(event["request_id"])
            phrase = " ".join(event["text"].casefold().split()).removesuffix(".")
            route = PHRASES.get(phrase)
            supplied = binding & fields
            if supplied and (supplied != binding or type(event["observed_seq"]) is not int
                             or not 1 <= event["observed_seq"] < seq):
                raise ValueError("Expected a complete binding to an earlier observation")
            row.update(request_id=request, text=event["text"])
            identity = (phrase, event.get("party"), event.get("offer_id"), event.get("observed_seq"))
            if request in request_bindings and request_bindings[request] != identity:
                raise ValueError(f"Conflicting reuse of transcript request ID {request!r} at sequence {seq}")
            if request in request_bindings:
                row["outcome"] = "duplicate_request"
            elif route is None:
                row["outcome"] = "unsupported_phrase"
            else:
                command, action = route
                row["command"] = command.key
                if command.key == "party" and supplied:
                    invitation = {name: event[name] for name in binding}
                    invitation.update(kind=action, seq=seq, request_id=request)
                elif command.key == "mission" and (not supplied or action == "cancel"):
                    mission_event = {"kind": action, "seq": seq}
                    if action != "cancel":
                        mission_event["request_id"] = request
                else:
                    row["outcome"] = "invalid_command_context"
            request_bindings[request] = identity
        elif kind in ("party_mission", "party_invitation", "uncertain"):
            validate_event(event, seq, {"party", "offer_id", "issued_seq", "expires_seq"})
            mission_event = event
            invitation = {"kind": "uncertain", "seq": seq} if kind == "uncertain" else event
        elif kind == "absent":
            validate_event(event, seq, set())
        else:
            raise ValueError("Expected a transcript or typed offer observation")
        if mission_event is None:
            mission.skip(seq)
        else:
            row["mission"] = mission.apply(mission_event)
        if kind == "transcript":
            row.update(active_mode=mission.mode, active_request=mission.request)
        outcomes.append(row)
        invitation_events.append(invitation)

    # Both tasks see the original sequence positions, including unrelated turns.
    invitations = replay_invitation({"events": invitation_events})
    for row, result in zip(outcomes, invitations["outcomes"]):
        if result["kind"] != "absent":
            row["party"] = result
    return {"mode": "synthetic_transcript_replay", "outcomes": outcomes,
            "active_mode": mission.mode, "active_request": mission.request}

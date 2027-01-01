"""Read-only mission-status questions for small, in-memory synthetic replays."""
import argparse
import json
from pathlib import Path

from mission_replay import unique_object, validate_event
from transcript_replay import replay_transcripts


QUESTION = "What are you waiting for?"
ANSWERS = {
    "off": "Mission acceptance is off.",
    "next": "Waiting for one eligible mission share from the current party.",
    "auto": "Automatic mode is on for eligible mission shares from the current party.",
}
UNCHANGED_STATUS = {
    "off": "Mission acceptance remains off.",
    "next": "Next-only mode remains armed for one eligible mission share.",
    "auto": "Auto mode remains armed for eligible mission shares.",
}


def exchange(document):
    if (not isinstance(document, dict) or set(document) != {"party", "events"}
            or not isinstance(document["events"], list)):
        raise ValueError("Expected party and ordered events")
    events = []
    supported_questions = {}
    for seq, event in enumerate(document["events"], 1):
        if isinstance(event, dict) and event.get("kind") == "question":
            if not isinstance(event.get("text"), str):
                raise ValueError("Expected typed question text")
            validate_event({k: v for k, v in event.items() if k != "text"}, seq, set())
            supported_questions[seq] = event["text"].strip().casefold() == QUESTION.casefold()
            # Keep the turn on the same clock. An absent observation retires
            # invitation selection and skips the mission task without a command.
            events.append({"kind": "absent", "seq": seq})
        else:
            events.append(event)

    def replay(turns):
        return replay_transcripts({"party": document["party"], "events": turns})

    complete = replay(events)  # Validate the whole stream before returning any answers.
    rows = complete["outcomes"]
    for row in rows:
        row.pop("text", None)  # No transcript echo in the returned report.
    for seq, supported in supported_questions.items():
        # The frozen API exposes final state; replay the prefix for the state
        # at this turn instead of deriving it from a command or a later offer.
        snapshot = complete if seq == len(events) else replay(events[:seq])
        mode = snapshot["active_mode"]
        rows[seq - 1] = {
            "seq": seq, "kind": "question", "supported": supported,
            "active_mode": mode, "active_request": snapshot["active_request"],
            "answer": (ANSWERS[mode] if supported else
                       f'I did not cancel anything. {UNCHANGED_STATUS[mode]} '
                       f'This prompt only reports mission acceptance status. Ask "{QUESTION}"'),
        }
    return {"mode": "synthetic_status_replay", "outcomes": rows,
            "active_mode": complete["active_mode"], "active_request": complete["active_request"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after", type=Path, help="Optional authored transcript replay fixture")
    args = parser.parse_args()
    try:
        doc = (json.loads(args.after.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
               if args.after else {"party": "demo-party", "events": []})
        exchange(doc)
        print(f'Type a question (supported: "{QUESTION}").')
        question = input().strip()
        doc["events"].append({"kind": "question", "seq": len(doc["events"]) + 1, "text": question})
        print(exchange(doc)["outcomes"][-1]["answer"])
    except (OSError, ValueError, EOFError) as exc:
        parser.exit(2, f"Invalid status exchange: {exc}\n")


if __name__ == "__main__":
    main()

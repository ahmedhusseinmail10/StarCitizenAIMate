"""Size-limited local OCR action diagnostics. Call sites supply codes and timings only."""
from datetime import datetime, timezone
import json
from pathlib import Path


class ActionLog:
    limit = 256 * 1024

    def __init__(self, folder, session):
        self.path = Path(folder) / "prompt-actions.jsonl"
        self.session = session

    def __call__(self, event, **fields):
        entry = dict(utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                     session=self.session, event=event, **fields)
        line = (json.dumps(entry, separators=(",", ":")) + "\n").encode("ascii")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size + len(line) > self.limit:
            self.path.replace(self.path.with_suffix(".previous.jsonl"))
        with self.path.open("ab") as stream:
            stream.write(line)

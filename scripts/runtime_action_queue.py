"""Run one triggered game action at a time, on the application's UI thread."""
from dataclasses import dataclass, replace
from itertools import count


@dataclass(frozen=True)
class ActionRow:
    key: str
    state: str
    detail: str = ""
    id: int = 0


class ActionQueue:
    def __init__(self, sessions):
        self.sessions = sessions
        self._rows = []
        self._active = None
        self._ids = count(1)

    @property
    def rows(self):
        return tuple(self._rows)

    @property
    def active_key(self):
        return None if self._active is None else self._rows[self._active].key

    @property
    def releasing(self):
        return self._active is not None and self._rows[self._active].state != "Running"

    def pending(self, key):
        return any(row.key == key and row.state == "Queued" for row in self._rows)

    def enqueue(self, key):
        if key not in self.sessions or self.active_key == key or self.pending(key):
            return False
        if self._active is None:
            self._rows.clear()
        elif self.releasing:
            # The worker still owns game input while its stop request drains.
            return False
        self._rows.append(ActionRow(key, "Queued", id=next(self._ids)))
        if self._active is None:
            self._start_next()
        return True

    def retry(self, index):
        """Run only the selected terminal action, keeping its completed predecessors."""
        if self._active is not None or not 0 <= index < len(self._rows):
            return False
        row = self._rows[index]
        if row.state not in ("Failed", "Stopped", "Cancelled"):
            return False
        self._rows = [earlier for earlier in self._rows[:index] if earlier.state == "Complete"]
        self._rows.append(ActionRow(row.key, "Queued", id=next(self._ids)))
        self._start_next()
        return True

    def dismiss(self, index):
        """Remove one action. Let its worker release input before handing off."""
        if not 0 <= index < len(self._rows):
            return False
        if index != self._active:
            del self._rows[index]
            if self._active is not None and index < self._active:
                self._active -= 1
            return True
        row = self._rows[index]
        if row.state == "Stopping":
            return False
        session = self.sessions[row.key]
        if session.running:
            try:
                session.stop()
            except Exception as exc:
                self._rows[index] = replace(row, detail=f"Could not stop action: {exc}")
                return False
        self._rows[index] = replace(row, state="Stopping", detail="Releasing inputs before removal")
        if not session.running:
            self._finish_dismiss()
        return True

    def _finish_dismiss(self):
        del self._rows[self._active]
        self._start_next()

    def _start_next(self):
        for index, row in enumerate(self._rows):
            if row.state == "Queued":
                self._active = index
                break
        else:
            self._active = None
            return
        session = self.sessions[row.key]
        try:
            if not session.available:
                self._halt("Failed", "Action is unavailable.")
                return
            session.start()
            if not session.running:
                detail = session.status
                self._halt("Failed", detail if detail and detail != "Ready" else "Action did not start.")
                return
            self._rows[index] = replace(row, state="Running", detail=session.status)
        except Exception as exc:
            self._halt("Failed", f"Could not start action: {exc}")

    def _halt(self, state, detail):
        index = self._active
        key = self._rows[index].key
        session = self.sessions[key]
        original = self._rows[index]
        self._rows[index] = replace(original, state=state, detail=detail)
        for position, row in enumerate(self._rows):
            if row.state == "Queued":
                self._rows[position] = replace(row, state="Cancelled", detail="The preceding action stopped.")
        if session.running and original.state != "Stopping":
            try:
                session.stop()
            except Exception as exc:
                self._rows[index] = replace(original, state=state, detail=f"{detail} · Could not stop action: {exc}")
        if not session.running:
            self._active = None

    def stop(self):
        if self._active is not None and self._rows[self._active].state in ("Running", "Stopping"):
            self._halt("Stopped", "Stopped by user.")

    def poll(self):
        if self._active is None:
            return
        row = self._rows[self._active]
        session = self.sessions[row.key]
        try:
            session.poll()
        except Exception as exc:
            if row.state == "Running":
                self._halt("Failed", f"Could not check action: {exc}")
                return
            # A stopped worker may have an unreadable final status. Its process
            # exit still acknowledges release for the user's dismissal.
        if row.state != "Running":
            if not session.running:
                if row.state == "Stopping":
                    self._finish_dismiss()
                else:
                    self._active = None
            return
        if session.running:
            self._rows[self._active] = replace(row, detail=session.status)
        elif session.completed is True:
            self._rows[self._active] = replace(row, state="Complete", detail=session.status)
            self._start_next()
        else:
            self._halt("Failed", session.status or "Completion unconfirmed.")

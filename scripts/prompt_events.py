"""Decision boundary shared by foreground observation and held-out sequence evaluation."""


class PromptEvents:
    # A 4K capture plus clear-HUD OCR takes about one second on the trial host.
    max_gap = 1.2

    def __init__(self):
        self.ready = True
        self.last_dispatch = None
        self.reset_continuity()

    @property
    def mission_cleared(self):
        # A fresh, verified disappearance followed by an exact mission heading
        # is sufficient for a mission-to-mission transition.
        return self.last_dispatch == "shared_mission" and self.clear_frames > 0

    def reset_continuity(self):
        self.clear_frames = 0
        self.candidate = self.since = self.last_seen = None

    def gap_at(self, now):
        return self.last_seen is not None and not 0 <= now - self.last_seen <= self.max_gap

    def observe(self, label, now, *, exact_mission_title=False):
        if self.gap_at(now):
            self.reset_continuity()
        mission_ready = self.ready or self.mission_cleared
        self.last_seen = now
        if label == "no_prompt":
            self.clear_frames = self.clear_frames + 1 if self.candidate == label else 1
        else:
            self.clear_frames = 0
        if mission_ready and exact_mission_title and label == "shared_mission":
            self.candidate, self.since = label, now
            return label
        if label != self.candidate:
            self.candidate, self.since = label, now
            return None
        if self.clear_frames >= 3 and now - self.since >= 1:
            self.ready = True
        elif self.ready and label in ("party_invitation", "shared_mission") and now - self.since >= .18:
            return label
        return None

    def mark_dispatched(self, feature=None):
        self.last_dispatch = feature
        self.ready = False
        self.reset_continuity()

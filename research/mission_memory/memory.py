"""Historical generated observation memory. Standard library only."""
import copy
import json
import re
import sys


DIGESTS = ("manifest_sha256", "source_sha256", "reader_sha256", "helper_sha256",
           "declared_png_sha256", "declared_rgb_sha256")
BINDING = DIGESTS[:4] + ("session", "mode", "lane")
FIELDS = set(DIGESTS) | {"session", "lane", "mode", "epoch", "index", "segment", "gap",
                         "source_ms", "available_ms", "classifier_attempted", "pixels_verified",
                         "state", "reason"}
UNCERTAIN = {"unexpected_header", "accept_count", "decline_count", "header_count", "button_alignment",
             "title_edges", "button_edges", "bearing_missing"}
PARTY_RETRIES = ("party_retry", "party_title_retry", "party_keycap_retry")
REASONS = {
    "shared_mission": {"matched", "retry_matched"},
    "party_invitation": {"matched", *(p + "_matched" for p in PARTY_RETRIES)},
    "no_prompt": {"clear_hud"},
    "conflict": {"both_banner_headings"},
    "unknown": UNCERTAIN | {"arrived_expired", *("retry_" + r for r in UNCERTAIN | {"other_header"}),
                            *(p + "_unconfirmed" for p in PARTY_RETRIES)},
    "failure": {"file", "decode", "ocr"},
}
CLAIMS = {"title", "nearby_party_name", "sender", "party", "offer", "keypress", "accepted_outcome"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def token(value):
    return type(value) is str and re.fullmatch(r"[a-z0-9-]{1,48}", value)


def validate(r):
    require(type(r) is dict and all(type(k) is str for k in r)
            and type(r.get("pixels_verified")) is bool, "invalid record")
    verified = r["pixels_verified"]
    require(set(r) == FIELDS | ({"size"} if verified else set()), "unexpected record fields")
    require(all(type(r[k]) is str and re.fullmatch("[0-9a-f]{64}", r[k]) for k in DIGESTS),
            "invalid digest")
    require(type(r["lane"]) is str and r["lane"] == "generated" and token(r["session"])
            and type(r["mode"]) is str and r["mode"] in ("sequence", "still"),
            "unsupported stream")
    for k in ("index", "epoch", "segment", "source_ms", "available_ms"):
        require(type(r[k]) is int and 0 <= r[k] < 2**63, "invalid number")
    require(type(r["gap"]) is bool and type(r["classifier_attempted"]) is bool
            and r["source_ms"] <= r["available_ms"], "invalid flags or time")
    if verified:
        require(type(r["size"]) is list and all(type(v) is int for v in r["size"])
                and r["size"] in ([980, 525], [3840, 2160]), "invalid size")
    state, reason = r["state"], r["reason"]
    require(type(state) is str and type(reason) is str and reason in REASONS.get(state, ()),
            "unsupported observation")
    early_failure = state == "failure" and reason in ("file", "decode")
    stale = r["available_ms"] - r["source_ms"] >= 500
    require(verified == (not early_failure) and r["classifier_attempted"] == (verified and not stale)
            and (reason == "arrived_expired") == (verified and stale), "inconsistent evidence")


class Memory:
    def __init__(self):
        self._events = []
        self._binding = self._last = None
        self._epoch = 1
        self._stopped = False
        self._heads = {}
        self._citations = {}
        self._watch = "off"

    def _append(self, kind, **data):
        event_id = len(self._events) + 1
        self._events.append(dict(id=event_id, kind=kind, epoch=self._epoch, **data))
        return event_id

    def record(self, supplied):
        require(not self._stopped, "stopped")
        validate(supplied)
        r = copy.deepcopy(supplied)
        binding = tuple(r[k] for k in BINDING)
        require(self._binding in (None, binding) and r["epoch"] == self._epoch, "wrong stream or epoch")
        prev = self._last
        if prev is None:
            require(not r["gap"] and r["segment"] == 0, "invalid first segment")
        else:
            require(r["mode"] == "sequence" and r["index"] > prev["index"]
                    and r["source_ms"] > prev["source_ms"] and r["available_ms"] >= prev["available_ms"],
                    "repeated or out-of-order frame")
            gap = r["index"] != prev["index"] + 1 or r["source_ms"] - prev["source_ms"] > 1200
            require(r["gap"] == gap and r["segment"] == prev["segment"] + int(gap), "gap mismatch")
        # The stream binding is invariant across resets, so index identifies
        # the manifest entry within this memory. OCR outcomes belong to attempts.
        citation = (r["declared_png_sha256"], r["declared_rgb_sha256"], r["source_ms"], r["available_ms"])
        size = tuple(r["size"]) if r["pixels_verified"] else None
        prior = self._citations.get(r["index"])
        if prior is not None:
            prior_citation, prior_size = prior
            require(prior_citation == citation, "conflicting frame citation")
            require(size is None or prior_size is None or size == prior_size, "conflicting verified size")
            if size is None:
                size = prior_size
        else:
            require(r["mode"] != "still" or not self._citations, "second index for still manifest")
            require(len(self._citations) < 2048, "manifest frame limit exceeded")
            # Only compare indices actually supplied. No intermediate frames are assumed.
            for index, (known, _) in self._citations.items():
                source_ms, available_ms = known[2:]
                if index < r["index"]:
                    require(source_ms < r["source_ms"] and available_ms <= r["available_ms"],
                            "clock precedes lower manifest index")
                else:
                    require(r["source_ms"] < source_ms and r["available_ms"] <= available_ms,
                            "clock exceeds upper manifest index")
        self._citations[r["index"]] = citation, size
        self._binding, self._last = binding, r
        return self._append("observation", record=r)

    def annotate(self, observation, reviewer, field, value, *, supersedes=None):
        require(not self._stopped and type(observation) is int and 1 <= observation <= len(self._events),
                "invalid annotation target")
        target = self._events[observation - 1]
        require(target["kind"] == "observation" and target["epoch"] == self._epoch,
                "wrong annotation target")
        require(token(reviewer) and type(field) is str and field in CLAIMS and token(value),
                "invalid reviewer claim")
        key = (observation, field, reviewer)
        require((supersedes is None or type(supersedes) is int) and supersedes == self._heads.get(key),
                "correction must name latest revision")
        revision = self._append("annotation", observation=observation, reviewer=reviewer,
                                field=field, value=value, supersedes=supersedes)
        self._heads[key] = revision
        return revision

    def set_watch(self, value):
        require(not self._stopped and type(value) is str and value in ("off", "shared_mission", "party_invitation"),
                "invalid simulated watch")
        self._watch = value
        return self._append("simulated_setting", watch=value)

    def stop(self):
        if not self._stopped:
            self._append("stop")
        self._stopped = True
        self._watch = "off"

    def reset(self):
        self._epoch += 1
        self._last = None
        self._watch = "off"
        self._stopped = False
        self._append("reset")

    def snapshot(self):
        summaries = {}
        for (obs, field, _), revision in self._heads.items():
            summaries.setdefault((obs, field), set()).add(self._events[revision - 1]["value"])
        claims = [dict(observation=obs, field=field, reported=next(iter(values)) if len(values) == 1
                       else "unknown", disputed=len(values) > 1) for (obs, field), values in summaries.items()]
        return dict(epoch=self._epoch, stopped=self._stopped, simulated_watch=self._watch,
                    events=copy.deepcopy(self._events), reviewer_claims=claims,
                    sender="unknown", party_membership="unknown", unique_offer="unknown",
                    accepted_outcome="unknown")


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON field")
    return obj


if __name__ == "__main__":
    memory = Memory()
    try:
        for line in sys.stdin:
            memory.record(json.loads(line, object_pairs_hook=unique))
        print(json.dumps(memory.snapshot()))
    except (ValueError, RecursionError):
        sys.exit("Rejected observation stream")

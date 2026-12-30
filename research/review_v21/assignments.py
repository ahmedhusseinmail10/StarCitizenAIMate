"""Assignment consumption. The caller obtains the digest separately from the custodian."""
import hashlib
from pathlib import Path
import desk as d

INPUTS = None  # Bound only during a generated session.
SPLITS={"development":"development","protected":"prospective-held-out"}
CLOSED = ("2030-01-01",)  # Reserved synthetic practice date.


VERIFIED_SCOPE = "synthetic source and selected frame hashes; native frame dimensions"


def external(raw, split, allowed_names):
    path=d.safe.canonical(raw)
    role=next((r for r,s in SPLITS.items() if s==split),None)
    d.need(role and INPUTS is not None and d.ROOT is not None and not path.is_relative_to(d.ROOT)
           and path.parent == INPUTS/role,"Path outside the dedicated split input root")
    d.need(path.name in allowed_names, "Wrong generated asset role")
    return path


def inventory_ok(req):
    external(req["source"], req["split"], ("original.bin",))
    d.need(req["date"] not in CLOSED and req["frames"],"Closed date or empty inventory")
    paths={req["source"].casefold()}
    hashes={req["source_sha256"]}
    indices=set()
    for f in req["frames"]:
        external(f["path"], req["split"], ("f0.png", "f1.png"))
        d.need(f["path"].casefold() not in paths and f["sha256"] not in hashes and f["index"] not in indices,
               "Duplicate inventory member")
        paths.add(f["path"].casefold())
        hashes.add(f["sha256"])
        indices.add(f["index"])


def folder(role):
    d.need(role in SPLITS,"Invalid assignment namespace")
    return d.ROOT/("assign-"+role)


def assigned(pin,actor,role,slot):
    d.identity(actor)
    d.need(d.hash_ok(pin),"Supply the custodian's assignment SHA-256")
    raw=d.read_bytes(folder(role)/(pin+".json"),d.EVENT_LIMIT)
    d.need(hashlib.sha256(raw).hexdigest()==pin,"Assignment pin mismatch")
    packet=d.safe.parse(raw)
    r=packet["frozen_intake"]
    d.need(packet["version"]==d.VERSION and packet["reviewer"]==actor and packet["role"]==role and
           r["split"]==SPLITS[role] and d.hash_ok(packet["intake_receipt"]) and
           packet["task"] in d.CATEGORIES and packet["verified"]==VERIFIED_SCOPE
           and d.text(packet["authorization"]),"Assignment identity, role or scope mismatch")
    inventory_ok(r)
    d.need(packet["inventory_sha256"]==hashlib.sha256(d.encode(r["frames"])).hexdigest(),"Inventory pin mismatch")
    d.need(type(slot) is int and 1<=slot<=len(r["frames"]),"Frame slot outside assignment")
    f=r["frames"][slot-1]
    key=hashlib.sha256(d.encode([packet["task"],r["source_sha256"],f["index"],f["sha256"]])).hexdigest()
    return dict(id=key,task=packet["task"],session=r["session"],capture_date=r["date"],build=r["build"],
                source=r["source"],source_sha256=r["source_sha256"],split=r["split"],role=role,
                assignment_sha256=pin,intake_receipt=packet["intake_receipt"],inventory_sha256=packet["inventory_sha256"],
                slot=slot,frame=f["index"],seconds=f["seconds"],pts=f["pts"],timebase=f["timebase"],time_basis=f["time_basis"],
                width=f["width"],height=f["height"],image=f["path"],sha256=f["sha256"])

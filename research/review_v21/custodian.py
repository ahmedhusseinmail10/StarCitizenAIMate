import argparse
from contextlib import ExitStack
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).absolute().parent))
import desk as d
import assignments as a
from desk import need, identity, text, hash_ok, catalog
from PIL import Image


def intake(ledger,actor,req):
    fields={"session","date","split","build","source","source_sha256","frames"}
    need(set(req)==fields,"Use the intake template fields")
    identity(req["session"])
    day=date.fromisoformat(req["date"])
    need(day.isoformat()==req["date"] and req["date"] not in a.CLOSED,"Reserved synthetic dates are closed to fresh intake")
    need(req["split"] in ("development","prospective-held-out") and text(req["build"]),"Declare split and build")
    need(hash_ok(req["source_sha256"]) and type(req["frames"]) is list and bool(req["frames"]),"Supply synthetic source hash and explicit frame list")
    a.inventory_ok(req)
    preflight_release_size(req)
    seen=set()
    for f in req["frames"]:
        need(set(f)=={"path","sha256","index","width","height","seconds","time_basis","pts","timebase"},"Frame schema mismatch")
        need(hash_ok(f["sha256"]) and type(f["index"]) is int and f["index"]>=0 and
             all(type(f[k]) is int and f[k]>0 for k in ("width","height")),"Invalid frame provenance")
        need(type(f["seconds"]) in (int,float) and math.isfinite(f["seconds"]) and f["seconds"]>=0 and text(f["time_basis"]),"Invalid frame time")
        need((f["pts"] is None and f["timebase"] is None) or
             (type(f["pts"]) is int and isinstance(f["timebase"],str) and re.fullmatch(r"[1-9]\d*/[1-9]\d*",f["timebase"])),"Supply PTS and timebase together")
        for val in (f["path"].casefold(),f["index"],f["sha256"]):
            need(val not in seen,"Duplicate frame member")
            seen.add(val)
    refs=catalog().values()
    need(req["source_sha256"] not in {r["source_sha256"] for r in refs} and
         not seen.intersection(r["sha256"] for r in refs),"Known frame or synthetic source")
    hist=ledger.history()
    for w in hist:
        e=w["event"]
        if e["kind"]=="intake":
            old=e["body"]["supplied"]
            need(req["session"]!=old["session"] or req["date"]==old["date"],"Session date conflict")
            need(req["date"]!=old["date"] or req["split"]==old["split"],"Capture-date split conflict")
            old_assets={old["source"].casefold(),old["source_sha256"]}
            new_assets={req["source"].casefold(),req["source_sha256"]}|seen
            for member in old["frames"]:
                old_assets.update((member["path"].casefold(),member["sha256"]))
            need(not old_assets.intersection(new_assets),"Duplicate source or frame across intakes")
            need(req["source_sha256"]!=old["source_sha256"] and req["source"].casefold()!=old["source"].casefold()
                 and not seen.intersection(f["sha256"] for f in old["frames"])
                 and not seen.intersection(f["path"].casefold() for f in old["frames"]),"Duplicate source or frame")
    return ledger.append(hist,"intake",actor,dict(supplied=req,verification="supplied hashes and dimensions unverified",view_enabled=False))




def frozen(log,pin):
    need(hash_ok(pin),"Invalid intake receipt")
    matches=[w["event"]["body"]["supplied"] for w in log.history()
             if w["sha256"]==pin and w["event"]["kind"]=="intake"]
    need(len(matches)==1,"Unknown frozen intake receipt")
    return matches[0]


AUTH_JSON_LIMIT = 1024  # Includes quotes and JSON escaping.

def prepared_record(pin,r):
    return dict(receipt=pin,frozen_intake=r)


def prepared_bytes(request):
    return json.dumps(request,ensure_ascii=True,indent=2).encode("ascii")


def packet_bytes(r,pin,actor,reviewer,task,role,authorization):
    return d.encode(dict(version=d.VERSION,custodian=actor,reviewer=reviewer,authorization=authorization,
                         role=role,task=task,intake_receipt=pin,frozen_intake=r,
                         inventory_sha256=hashlib.sha256(d.encode(r["frames"])).hexdigest(),
                         verified=a.VERIFIED_SCOPE))


def preflight_release_size(r):
    pin="0"*64
    role=next(role for role,split in a.SPLITS.items() if split==r["split"])
    need(len(prepared_bytes(prepared_record(pin,r)))<=d.EVENT_LIMIT,"Intake exceeds prepared request limit")
    # IDs are at most 48 unescaped ASCII bytes. All supported tasks are three ASCII bytes.
    largest=packet_bytes(r,pin,"X"*48,"X"*48,"B04",role,"x"*(AUTH_JSON_LIMIT-2))
    need(len(largest)<=d.EVENT_LIMIT,"Intake exceeds maximum assignment packet limit")


def prepare(log,pin):
    return prepared_record(pin,frozen(log,pin))


def verify_sources(r):
    # Hold every canonical file and ancestor open before reading any bytes.
    files=[Path(r["source"])]+[Path(f["path"]) for f in r["frames"]]
    with ExitStack() as stack:
        dirs={parent for p in files for parent in p.parents}
        for parent in sorted(dirs,key=lambda p:(len(p.parts),str(p))):
            stack.enter_context(d.safe.pinned_handle(parent,True))
        streams=[stack.enter_context(d.safe.pinned_handle(p,False)) for p in files]
        need(hashlib.file_digest(streams[0],"sha256").hexdigest()==r["source_sha256"],"Synthetic source digest mismatch")
        for f,stream in zip(r["frames"],streams[1:],strict=True):
            need(hashlib.file_digest(stream,"sha256").hexdigest()==f["sha256"],"Frame digest mismatch")
            stream.seek(0)
            with Image.open(stream) as im:
                need(im.size==(f["width"],f["height"]) and im.format in ("PNG","JPEG"),"Frame format/dimensions mismatch")
                im.verify()


def release(log,actor,reviewer,task,role,authorization,request):
    identity(actor)
    identity(reviewer)
    need(role in a.SPLITS and task in d.CATEGORIES and text(authorization),"Explicit release scope required")
    need(len(d.encode(authorization))<=AUTH_JSON_LIMIT,"Authorization exceeds serialized byte limit")
    need(set(request)=={"receipt","frozen_intake"},"Unexpected release members")
    r=frozen(log,request["receipt"])
    need(r["split"]==a.SPLITS[role],"Release role conflicts with frozen split")
    need(d.encode(request["frozen_intake"])==d.encode(r),"Missing, altered or unexpected inventory")
    a.inventory_ok(r)
    verify_sources(r)
    data=packet_bytes(r,request["receipt"],actor,reviewer,task,role,authorization)
    pin=hashlib.sha256(data).hexdigest()
    final=a.folder(role)/(pin+".json")
    try:
        d.publish(final,data,d.EVENT_LIMIT)
    except FileExistsError:
        need(d.read_bytes(final,d.EVENT_LIMIT)==data,"Assignment already exists with different contents")
    return pin


def context(log,actor,req):
    need("expected_prior" in req,"Context requires expected_prior")
    prior=req["expected_prior"]
    need(prior is None or hash_ok(prior),"Use null or a prior context receipt")
    req={k:v for k,v in req.items() if k!="expected_prior"}
    need(set(req)=={"reviewer","role","observation_sha256","subject","provider","claim","source_reference","basis","uncertainty"}
         and all(text(v) for v in req.values()),"Complete the external-context fields")
    hist=d.answer_ledger(req["reviewer"],req["role"]).history()
    match=[w for w in hist if w["sha256"]==req["observation_sha256"] and w["event"]["kind"]=="observation"]
    need(len(match)==1,"No such observation in the selected reviewer's record")
    form=match[0]["event"]["body"]["visual_interpretation"]
    subject=req["subject"]
    if subject.startswith("object:"):
        suffix=subject.removeprefix("object:")
        need(re.fullmatch("[1-9][0-9]*",suffix) and int(suffix)<=len(form["objects"]),"Invalid object number")
        bound=form["objects"][int(suffix)-1]
    else:
        need(subject in ("category","transcription","evidence"),"Select an object:N or specific claim field")
        bound=form[subject]
        need(text(bound),"Selected claim is empty")
    hist=log.history()
    old=None
    keys=("observation_sha256","subject","provider","source_reference")
    for w in reversed(hist):
        e=w["event"]
        if e["kind"]=="external_context":
            previous=e["body"]["supplied"]
            if all(previous[k]==req[k] for k in keys):
                if previous==req and prior in (w["sha256"],e["body"]["supersedes"]):
                    return w
                old=w["sha256"]
                break
    need(prior==old,"Stale context revision; check the latest receipt")
    return log.append(hist,"external_context",actor,dict(supplied=req,subject_at_revision=bound,
                      supersedes=old,status="attributed, unverified"))


def main():
    ap=argparse.ArgumentParser(description="Custodian only: intake, explicit release, context and comparison")
    sub=ap.add_subparsers(dest="cmd",required=True)
    for k in ("intake","context"):
        p=sub.add_parser(k)
        p.add_argument("actor")
        p.add_argument("filename")
    p=sub.add_parser("prepare")
    p.add_argument("receipt")
    p.add_argument("--out",help="Create a new release request JSON in inbox")
    for role in a.SPLITS:
        p=sub.add_parser("release-"+role)
        for key in ("actor","reviewer","task","filename"):
            p.add_argument(key)
        p.add_argument("--authorization",required=True)
        if role=="protected":
            p.add_argument("--reviewer-only",required=True,action="store_true")
    p=sub.add_parser("compare")
    p.add_argument("role",choices=a.SPLITS)
    p.add_argument("frame_id")
    p.add_argument("reviewers",nargs="+")
    args=ap.parse_args()
    need(d.ROOT is not None, "Run inside a generated synthetic session")
    log=d.Ledger(d.ROOT/"custody")
    if args.cmd in ("intake","context"):
        result=(intake if args.cmd=="intake" else context)(log,args.actor,d.request_file(args.filename))
        print(result["sha256"])
    elif args.cmd=="prepare":
        payload=prepared_bytes(prepare(log,args.receipt))
        if args.out:
            need(re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.json",args.out),"Invalid output JSON name")
            d.publish(d.ROOT/"inbox"/args.out,payload,d.EVENT_LIMIT)
        else:
            sys.stdout.write(payload.decode("ascii"))
    elif args.cmd.startswith("release-"):
        print(release(log,args.actor,args.reviewer,args.task,args.cmd.removeprefix("release-"),
                      args.authorization,d.request_file(args.filename)))
    else:
        receipts=set()
        for reviewer in args.reviewers:
            for w in d.answer_ledger(reviewer,args.role).history():
                e=w["event"]
                if e["kind"]=="observation" and e["body"]["frame"]["id"]==args.frame_id:
                    receipts.add(w["sha256"])
                    print(json.dumps(w))
        for w in log.history():
            if w["event"]["kind"]=="external_context" and w["event"]["body"]["supplied"]["observation_sha256"] in receipts:
                print(json.dumps(w))


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,KeyError,TypeError) as exc:
        sys.exit(str(exc))

"""Local research review desk. Windows, Python 3.12. The CLI only opens an explicit catalog ID."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

ROOT = None  # Bound only during a generated session.
import local_io as safe
from PIL import Image

EVENT_LIMIT = 4_000_000
CATALOG_PIN = None
VERSION = "synthetic-review-2.1"
CATEGORIES = {"B01": ("apparent pairing","conflict","competing links","no visible match","unknown"),
              "B04": ("personnel","cargo","internal control","other control","conflict","no visible panel","unknown")}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def text(value):
    return isinstance(value,str) and bool(value.strip())


def hash_ok(s):
    return isinstance(s,str) and re.fullmatch("[0-9a-f]{64}",s)


def identity(value):
    need(isinstance(value,str) and re.fullmatch("[A-Za-z0-9_-]{1,48}",value),"Use a stable reviewer or custodian ID")


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


@contextmanager
def directory(path):
    safe.canonical(str(path))
    with ExitStack() as locks:
        for d in (*reversed(path.parents),path):
            locks.enter_context(safe.pinned_handle(d,True))
        yield


def read_bytes(path,limit=4_000_000):
    safe.canonical(str(path))
    with directory(path.parent),safe.pinned_handle(path,False) as f:
        data=f.read(limit+1)
        need(len(data)<=limit,"File exceeds metadata size limit")
        return data


def catalog():
    need(ROOT is not None and hash_ok(CATALOG_PIN), "No generated session")
    name=str(ROOT/"catalog.json")
    spec={name:dict(role="catalog",sha256=CATALOG_PIN)}
    rows=safe.parse(safe.read_exact(spec,spec)[name])
    return {r["id"]:r for r in rows}


def builtin(frame_id):
    frames=catalog()
    need(frame_id in frames,"Frame ID is outside the sealed selection")
    row=frames[frame_id]
    need(row["split"] == "synthetic" and row["role"] == "development","Closed split")
    need(safe.canonical(row["image"]).parent == ROOT/"practice", "Outside practice directory")
    return row


def open_selected(row,actor,role):
    # Re-establish authority at the byte-read boundary, before using any row path.
    import assignments
    if "assignment_sha256" in row:
        expected=assignments.assigned(row["assignment_sha256"],actor,role,row["slot"])
    else:
        need(role=="development","Built-in frames require the development desk")
        expected=builtin(row["id"])
    need(encode(row)==encode(expected),"Selection differs from its pinned assignment")
    path=row["image"]
    spec={path:dict(role=row["split"],sha256=row["sha256"])}
    data=safe.read_exact(spec,spec)[path]
    with Image.open(io.BytesIO(data)) as src:
        need(src.size==(row["width"],row["height"]),"Native dimensions mismatch")
        return src.convert("RGB")


def publish(final,data,limit):
    need(len(data)<=limit,"Serialized record exceeds read bound")
    with directory(final.parent):
        tmp=final.parent/(".pending-"+uuid4().hex)
        staging=tmp.open("xb")
        try:
            with staging as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.rename(tmp,final)
        finally:
            tmp.unlink(missing_ok=True)


def answer_ledger(actor,role):
    identity(actor)
    need(role in ("development","protected"),"Unknown reviewer namespace")
    parent=ROOT/("answers-"+role)
    folder=parent/hashlib.sha256(actor.encode()).hexdigest()
    with directory(parent):
        folder.mkdir(exist_ok=True)
    return Ledger(folder)


class Ledger:
    def __init__(self, folder):
        custody=folder==ROOT/"custody"
        answer=(folder.parent in (ROOT/"answers-development",ROOT/"answers-protected")
                and hash_ok(folder.name))
        need(custody or answer,"Writes are confined to designated output namespaces")
        self.folder=folder

    def history(self):
        events=[]
        prev=None
        with directory(self.folder):
            files=sorted(self.folder.glob("*.json"))
            for n,p in enumerate(files,1):
                need(p.name==f"{n:08d}.json","Ledger gap or unexpected entry")
                wrapper=safe.parse(read_bytes(p,EVENT_LIMIT))
                event=wrapper["event"]
                digest=hashlib.sha256(encode(event)).hexdigest()
                need(wrapper["sha256"]==digest and event["previous"]==prev and
                     event["number"]==n,"Damaged event chain")
                events.append(wrapper)
                prev=digest
        return events

    def reviewer_role(self,actor):
        identity(actor)
        need(self.folder.name==hashlib.sha256(actor.encode()).hexdigest(),"Wrong reviewer output")
        role=self.folder.parent.name.removeprefix("answers-")
        need(role in ("development","protected"),"Wrong reviewer namespace")
        return role

    def append(self,history,kind,actor,body):
        identity(actor)
        if self.folder!=ROOT/"custody":
            self.reviewer_role(actor)
        n=len(history)+1
        event=dict(version=VERSION,number=n,previous=history[-1]["sha256"] if history else None,
                   utc=datetime.now(timezone.utc).isoformat(),kind=kind,actor=actor,body=body)
        wrapper=dict(event=event,sha256=hashlib.sha256(encode(event)).hexdigest())
        publish(self.folder/f"{n:08d}.json",encode(wrapper),EVENT_LIMIT)
        return wrapper


def latest(history,actor,frame_id):
    for w in reversed(history):
        e=w["event"]
        if e["kind"]=="observation" and e["actor"]==actor and e["body"]["frame"]["id"]==frame_id:
            return w
    return None


def valid_box(box,w,h):
    return (len(box)==4 and all(type(i) is int for i in box) and
            0<=box[0]<box[2]<=w and 0<=box[1]<box[3]<=h)


def observe(ledger,actor,row,selection,prior,form):
    need(form["category"] in CATEGORIES[row["task"]],"Choose a category, including unknown if appropriate")
    need(all(text(form[k]) for k in ("evidence","uncertainty","exposure")),"Enter evidence, uncertainty and prior exposure")
    for item in form["objects"]:
        need(text(item["role"]) and valid_box(item["box"],row["width"],row["height"]),"Invalid object label or box")
    if form["category"] in ("apparent pairing","personnel","cargo","internal control","other control"):
        focus=form["focus"]
        need(type(focus) is int and 1<=focus<=len(form["objects"]),"Enter the number of the object supporting your interpretation")
    elif form["focus"] is not None:
        need(1<=form["focus"]<=len(form["objects"]),"Unknown object number")
    if form.get("name_object") is not None:
        obj=form["name_object"]
        need(row["task"]=="B01" and type(obj) is int and 1<=obj<=len(form["objects"]),"Invalid name object number")
    if row["task"]=="B01" and form["category"]=="apparent pairing":
        source_box=form.get("name_object")
        need(type(source_box) is int and 1<=source_box<=len(form["objects"]) and source_box!=form["focus"],
             "Identify separate name and marker objects for an apparent pair")
        name=form["objects"][source_box-1]
        marker=form["objects"][form["focus"]-1]
        need(name["box"]!=marker["box"] and name["role"].strip().lower()=="name"
             and marker["role"].strip().lower()=="marker","Draw distinct name and marker boxes and label their roles")
        need(text(form.get("transcription"))
             and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?\s*(?:m|km)",form.get("visible_range","").strip())
             and text(form.get("alternatives")),"Transcribe the visible target name and range and document rival cues")
    hist=ledger.history()
    need(any(w["sha256"]==selection and w["event"]["kind"]=="selection" and
             w["event"]["actor"]==actor and w["event"]["body"]["frame"]==row
             for w in hist),"Selection citation mismatch")
    old=latest(hist,actor,row["id"])
    if old and old["event"]["body"]["visual_interpretation"]==form:
        return old
    need((old and old["sha256"])==prior,"A newer observation exists. Reopen your own record.")
    return ledger.append(hist,"observation",actor,dict(frame=row,selection=selection,supersedes=prior,
                            visual_interpretation=form,ownership=None,independence_status="unassessed"))


def request_file(name):
    need(isinstance(name,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.json",name),"Supply one JSON filename from inbox")
    return safe.parse(read_bytes(ROOT/"inbox"/name))

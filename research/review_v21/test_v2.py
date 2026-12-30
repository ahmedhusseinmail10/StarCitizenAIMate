"""Synthetic-only contract tests. All writes, packets, UI answers and media live in a temporary tree."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch
from PIL import Image

HERE=Path(__file__).absolute().parent
sys.path.insert(0,str(HERE))
import synthetic_fixtures as fixtures
import assignments as a
import custodian as c
import desk as d
from screen import View, Window


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SessionCases(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(fixtures.session())
        self.log = d.Ledger(d.ROOT / "custody")

    def fixture(self, role="development", task="B01", date=None):
        return fixtures.intake_example(role, date)

    def prepared(self,r):
        w=c.intake(self.log,"keeper",r)
        self.assertIn("unverified",w["event"]["body"]["verification"])
        return c.prepare(self.log,w["sha256"])

    def issue(self,req,role="development",task="B01",actor="A"):
        return c.release(self.log,"keeper",actor,task,role,"synthetic protocol",req)

    def flow(self,role="development",task="B01",actor="A"):
        req=self.prepared(self.fixture(role))
        pin=self.issue(req,role,task,actor)
        return a.assigned(pin,actor,role,1)

    def select(self,row,actor):
        log=d.answer_ledger(actor,row["role"])
        w=log.append(log.history(),"selection",actor,dict(frame=row))
        return log,w["sha256"]

    def form(self):
        return dict(category="apparent pairing",focus=2,name_object=1,transcription="Test ship Seven",visible_range="145.0m",
                    alternatives="Synthetic rival check",evidence="Fixture link only",uncertainty="synthetic",exposure="test",
                    objects=[{"role":"name","box":[0,0,8,4]},{"role":"marker","box":[4,7,8,10]}])

class Contracts(SessionCases):
    def test_practice_catalog_pin_and_lane(self):
        row = d.builtin("practice-b01")
        self.assertEqual(d.open_selected(row, "A", "development").size, (320, 180))
        with self.assertRaisesRegex(ValueError, "development desk"):
            d.open_selected(row, "A", "protected")
        altered = dict(row, image=str(a.INPUTS/"protected"/"f0.png"))
        with self.assertRaisesRegex(ValueError, "pinned assignment"):
            d.open_selected(altered, "A", "development")
        (d.ROOT/"catalog.json").write_bytes(b"[]")
        with self.assertRaisesRegex(ValueError, "digest"):
            d.catalog()

    def test_generated_reserved_assets_refused(self):
        row = d.builtin("practice-b01")
        request = self.fixture()
        for field in ("source_sha256", "sha256"):
            other = copy.deepcopy(request)
            if field == "source_sha256":
                other[field] = row[field]
            else:
                other["frames"][0][field] = row[field]
            with self.assertRaisesRegex(ValueError, "Known frame or synthetic source"):
                c.intake(self.log, "keeper", other)
        self.assertEqual(self.log.history(), [])

    def test_source_and_frame_role_swaps_rejected_at_intake(self):
        valid = self.fixture()
        first, second = valid["frames"]
        png_source = dict(valid, source=first["path"], source_sha256=first["sha256"], frames=[second])
        bin_frame = dict(first, path=valid["source"], sha256=valid["source_sha256"])
        for bad in (png_source, dict(valid, frames=[bin_frame])):
            with self.subTest(source=Path(bad["source"]).name):
                with self.assertRaisesRegex(ValueError, "asset role"):
                    c.intake(self.log, "keeper", bad)
                self.assertEqual(self.log.history(), [])

    def test_release_rechecks_asset_roles_in_previously_frozen_intake(self):
        valid = self.fixture()
        first, second = valid["frames"]
        malformed = dict(valid, source=first["path"], source_sha256=first["sha256"], frames=[second])
        old = self.log.append([], "intake", "keeper", dict(supplied=malformed))
        prepared = c.prepare(self.log, old["sha256"])
        with patch.object(c, "verify_sources") as verify:
            with self.assertRaisesRegex(ValueError, "asset role"):
                self.issue(prepared)
            verify.assert_not_called()
        self.assertEqual(self.log.history(), [old])
        self.assertEqual(list(a.folder("development").iterdir()), [])

    def test_exact_bound_and_oversize_preserves_entire_history(self):
        first=self.log.append([],"seed","A",{})
        hist=[first]
        # Determine overhead using the actual serializer, including digest, UTF-8 and JSON escapes.
        from datetime import datetime,timezone
        with patch.object(d,"datetime") as clock:
            clock.now.return_value=datetime(2031,1,1,tzinfo=timezone.utc)
            with patch.object(d,"publish") as publish:
                self.log.append(hist,"fixture","A",{"message":"\u00e9\n"})
                size=len(publish.call_args.args[1])
            msg="\u00e9\n"+"x"*(d.EVENT_LIMIT-size)
            with self.assertRaisesRegex(ValueError,"read bound"):
                self.log.append(hist,"fixture","A",{"message":msg+"x"})
            self.assertEqual(self.log.history(),hist)
            boundary=self.log.append(hist,"fixture","A",{"message":msg})
            self.assertEqual((self.log.folder/"00000002.json").stat().st_size,d.EVENT_LIMIT)
            with self.assertRaisesRegex(ValueError,"read bound"):
                self.log.append(self.log.history(),"fixture","A",{"message":msg+"x"})
            fresh=d.Ledger(self.log.folder)
            self.assertEqual(fresh.history(),[first,boundary])
            fresh.append(fresh.history(),"after","A",{})
            self.assertEqual(len(fresh.history()),3)

    def exercise_intake_boundary(self, prepared):
        r=self.fixture()
        role="development"
        actor="C"*48
        reviewer="R"*48
        # A supplementary character, quotation mark and control character have
        # different sizes under prepared ASCII and compact UTF-8 serialization.
        r["build"]=("\U0001f642" if prepared else "x")*1000+'\u00e9"\n'
        auth="\u00e9"+"x"*(c.AUTH_JSON_LIMIT-4)
        self.assertEqual(len(d.encode(auth)),c.AUTH_JSON_LIMIT)
        def output_size():
            if prepared:
                return len(c.prepared_bytes(c.prepared_record("0"*64,r)))
            return len(c.packet_bytes(r,"0"*64,actor,reviewer,"B01",role,auth))
        r["build"]+="x"*(d.EVENT_LIMIT-output_size())
        self.assertEqual(output_size(),d.EVENT_LIMIT)
        too_large=dict(r,build=r["build"]+"x")
        with self.assertRaisesRegex(ValueError,"prepared request" if prepared else "packet limit"):
            c.intake(self.log,actor,too_large)
        self.assertEqual(self.log.history(),[])
        # Pass through the inbox reader, receipt commit/reopen, actual CLI prepare,
        # file reader, release verifier, packet reader and selected-image recheck.
        (d.ROOT/"inbox"/"input.json").write_bytes(d.encode(r))
        receipt=c.intake(self.log,actor,d.request_file("input.json"))["sha256"]
        with patch.object(sys,"argv",["custodian.py","prepare",receipt,"--out","ready.json"]):
            c.main()
        path=d.ROOT/"inbox"/"ready.json"
        if prepared:
            import io
            from contextlib import redirect_stdout
            out=io.StringIO()
            with patch.object(sys,"argv",["custodian.py","prepare",receipt]),redirect_stdout(out):
                c.main()
            self.assertEqual(out.getvalue().encode("ascii"),path.read_bytes())
            self.assertEqual(path.stat().st_size,d.EVENT_LIMIT)
        request=d.request_file("ready.json")
        with self.assertRaisesRegex(ValueError,"Authorization exceeds"):
            c.release(self.log,actor,reviewer,"B01",role,auth+"x",request)
        pin=c.release(self.log,actor,reviewer,"B01",role,auth,request)
        if not prepared:
            self.assertEqual((a.folder(role)/(pin+".json")).stat().st_size,d.EVENT_LIMIT)
        row=a.assigned(pin,reviewer,role,1)
        self.assertEqual(row["build"],r["build"])
        self.assertEqual(d.open_selected(row,reviewer,role).size,(32,24))
        self.select(row,reviewer)

    def test_prepared_ascii_exact_bound_and_one_over(self):
        self.exercise_intake_boundary(True)

    def test_packet_utf8_exact_bound_and_one_over(self):
        self.exercise_intake_boundary(False)

    def test_verbatim_name_and_null_ownership(self):
        row=self.flow()
        ledger,sel=self.select(row,"A")
        literal="  Astra-\u00c9cho 17  "
        w=d.observe(ledger,"A",row,sel,None,dict(self.form(),transcription=literal))
        self.assertEqual(w["event"]["body"]["visual_interpretation"]["transcription"],literal)
        self.assertIsNone(w["event"]["body"]["ownership"])

    def test_interrupted_save_fsync_rename_collision_reopen(self):
        saved=self.log.append([],"seed","A",{})
        for f in ("fsync","rename"):
            with patch.object(d.os,f,side_effect=OSError("interrupted")),self.assertRaises(OSError):
                self.log.append([saved],"fail","A",{})
            self.assertEqual(self.log.history(),[saved])
        (self.log.folder/".pending-orphan").write_bytes(b"partial")
        self.log.append([saved],"next","A",{})
        with self.assertRaises(FileExistsError):
            self.log.append([saved],"racing","B",{})
        self.assertEqual(len(self.log.history()),2)

    def test_release_requires_exact_frozen_members_before_media_io(self):
        r=self.fixture()
        req=self.prepared(r)
        for change in ("missing","duplicate","path","digest","reorder","extra","source"):
            other=copy.deepcopy(req)
            rows=other["frozen_intake"]["frames"]
            if change=="missing": rows.pop()
            if change=="duplicate": rows[1]=rows[0]
            if change=="path": rows[0]["path"]=str(a.INPUTS/"protected"/"file.png")
            if change=="digest": rows[0]["sha256"]="0"*64
            if change=="reorder": rows.reverse()
            if change=="extra": rows.append(rows[0])
            if change=="source": other["frozen_intake"]["source_sha256"]="0"*64
            with patch.object(c,"verify_sources",side_effect=AssertionError("early read")),self.assertRaisesRegex(ValueError,"inventory"):
                self.issue(other)
        for which in ("index","path","sha256"):
            bad=copy.deepcopy(r)
            bad["frames"][1][which]=bad["frames"][0][which]
            with self.assertRaisesRegex(ValueError,"Duplicate"):
                c.intake(self.log,"keeper",bad)

    def test_missing_file_and_interrupted_assignment_publish_leave_no_packet(self):
        req=self.prepared(self.fixture())
        p=Path(req["frozen_intake"]["frames"][0]["path"])
        content=p.read_bytes()
        p.unlink()
        with self.assertRaises(OSError): self.issue(req)
        p.write_bytes(content)
        with patch.object(d.os,"rename",side_effect=OSError("interrupted")),self.assertRaises(OSError):
            self.issue(req)
        self.assertEqual(list(a.folder("development").iterdir()),[])
        pin=self.issue(req)
        self.assertEqual(self.issue(req),pin)

    def test_custodian_cli_and_reviewer_handoff(self):
        import contextlib
        import io
        import review
        def command(fn,argv):
            output=io.StringIO()
            with patch.object(sys,"argv",["synthetic-command"]+argv),contextlib.redirect_stdout(output):
                fn()
            return output.getvalue().strip()
        for role in ("development","protected"):
            r=self.fixture(role)
            filename=role+".json"
            inbox=d.ROOT/"inbox"
            (inbox/filename).write_bytes(d.encode(r))
            receipt=command(c.main,["intake","keeper",filename])
            request="selected-"+filename
            command(c.main,["prepare",receipt,"--out",request])
            flags=["--authorization","synthetic-only"]
            if role=="protected":
                flags+=["--reviewer-only"]
            pin=command(c.main,["release-"+role,"keeper","Alice","B01",request]+flags)
            with patch("screen.launch") as launch:
                self.assertEqual(command(lambda:review.main(role),["assigned",pin,"Alice","1"]),"")
                ledger,row,actor=launch.call_args.args
                self.assertEqual((row["intake_receipt"],ledger.reviewer_role(actor)),(receipt,role))
                self.assertEqual(d.open_selected(row,actor,role).size,(32,24))
            with self.assertRaises(FileExistsError):
                command(c.main,["prepare",receipt,"--out",request])

    def test_split_conflict_root_exclusions_and_unknown_receipt(self):
        self.prepared(self.fixture())
        hold=self.fixture("protected",date="2031-01-01")
        with self.assertRaisesRegex(ValueError,"split conflict"):
            c.intake(self.log,"keeper",hold)
        for root in (self.tmp/"unlisted", d.ROOT, a.INPUTS/"development"):
            for target in ("source","frame"):
                bad=copy.deepcopy(hold)
                name=str(root/"input.png")
                if target=="source": bad["source"]=name
                else: bad["frames"][0]["path"]=name
                with self.assertRaisesRegex(ValueError,"input root"):
                    c.intake(self.log,"keeper",bad)
        with self.assertRaisesRegex(ValueError,"closed"):
            c.intake(self.log,"keeper",dict(hold,date=a.CLOSED[0]))
        with self.assertRaisesRegex(ValueError,"Unknown frozen"):
            c.prepare(self.log,"0"*64)

    def test_bytes_and_dimensions_must_verify_prior_to_publication(self):
        req=self.prepared(self.fixture())
        for p,reason in [(req["frozen_intake"]["source"],"Synthetic source digest"),(req["frozen_intake"]["frames"][0]["path"],"Frame digest")]:
            f=Path(p)
            orig=f.read_bytes()
            f.write_bytes(orig+b"changed")
            with self.assertRaisesRegex(ValueError,reason): self.issue(req)
            f.write_bytes(orig)
        bad=self.fixture("protected")
        bad["frames"][0]["height"]=11
        with self.assertRaisesRegex(ValueError,"dimensions"):
            self.issue(self.prepared(bad),"protected")
        self.assertFalse(list(a.folder("development").iterdir()) or list(a.folder("protected").iterdir()))

    def test_separate_protected_release_and_viewer_only_delivery(self):
        req=self.prepared(self.fixture("protected"))
        with patch.object(c,"verify_sources",side_effect=AssertionError("early read")),self.assertRaisesRegex(ValueError,"role"):
            self.issue(req,"development")
        pin=self.issue(req,"protected","B04")
        path=a.folder("protected")/(pin+".json")
        with self.assertRaises(OSError): a.assigned(pin,"A","development",1)
        shutil.copyfile(path,a.folder("development")/path.name)
        with self.assertRaisesRegex(ValueError,"role"): a.assigned(pin,"A","development",1)
        with self.assertRaisesRegex(ValueError,"identity"): a.assigned(pin,"B","protected",1)
        row=a.assigned(pin,"A","protected",2)
        self.assertEqual((row["slot"],row["intake_receipt"]),(2,req["receipt"]))
        self.assertEqual(d.open_selected(row,"A","protected").size,(32,24))
        with self.assertRaisesRegex(ValueError,"slot"): a.assigned(pin,"A","protected",0)
        path.write_bytes(path.read_bytes()+b"\n")
        with self.assertRaisesRegex(ValueError,"pin mismatch"): a.assigned(pin,"A","protected",1)

    def test_direct_window_rejects_wrong_lane_and_actor_before_decode_or_append(self):
        row = self.flow("protected", "B04", "A")
        # Even with an identical packet in both lanes, only its named lane is valid.
        packet = row["assignment_sha256"] + ".json"
        shutil.copyfile(a.folder("protected")/packet, a.folder("development")/packet)
        owner = d.answer_ledger("A", "protected")
        wrong_lane = d.answer_ledger("A", "development")
        wrong_actor = d.answer_ledger("B", "protected")
        ledgers = (owner, wrong_lane, wrong_actor)
        for ledger, actor in zip(ledgers, ("A", "A", "B"), strict=True):
            ledger.append([], "seed", actor, {})

        def contents():
            return {p: p.read_bytes() for ledger in ledgers for p in ledger.folder.iterdir()}

        before = contents()
        for ledger, actor in ((wrong_lane, "A"), (wrong_actor, "B"), (owner, "B")):
            with self.subTest(lane=ledger.folder.parent.name, actor=actor):
                with patch.object(d.Image, "open") as decode, patch.object(ledger, "append", wraps=ledger.append) as append:
                    with self.assertRaisesRegex(ValueError, "role|identity|reviewer output"):
                        Window(None, ledger, row, actor)
                    decode.assert_not_called()
                    append.assert_not_called()
                self.assertEqual(contents(), before)

    def test_read_boundary_denies_cross_lane_or_substituted_paths(self):
        row=self.flow("protected","B04")
        with patch.object(d.Image,"open",side_effect=AssertionError("early decode")):
            with self.assertRaises(OSError):
                d.open_selected(row,"A","development")
            with self.assertRaisesRegex(ValueError,"pinned assignment"):
                d.open_selected(dict(row,image=str(self.tmp/"unlisted.png")),"A","protected")
        with self.assertRaisesRegex(ValueError,"reviewer output"):
            d.answer_ledger("A","development").append([],"selection","B",{})

    def test_recheck_pixels_at_reopen(self):
        row=self.flow()
        Path(row["image"]).write_bytes(b"changed")
        with patch.object(d.Image,"open",side_effect=AssertionError("decoded early")), self.assertRaisesRegex(ValueError,"digest"):
            d.open_selected(row,"A","development")

    def test_hardlink_refused(self):
        req=self.prepared(self.fixture())
        path=Path(req["frozen_intake"]["frames"][0]["path"])
        os.link(path,self.tmp/"alias.png")
        with self.assertRaisesRegex(ValueError,"hardlink"): self.issue(req)

    def test_junction_refused(self):
        req=self.prepared(self.fixture())
        folder=a.INPUTS/"development"
        moved=a.INPUTS/"moved"
        folder.rename(moved)
        subprocess.run(["cmd","/d","/c","mklink","/j",str(folder),str(moved)],check=True,capture_output=True)
        try:
            with self.assertRaisesRegex(ValueError,"reparse"): self.issue(req)
        finally:
            os.rmdir(folder)

    def test_observation_idempotence_disagreement_amendment_context_binding(self):
        req=self.prepared(self.fixture())
        row=a.assigned(self.issue(req),"A","development",1)
        log,sel=self.select(row,"A")
        form=self.form()
        first=d.observe(log,"A",row,sel,None,form)
        self.assertEqual(d.observe(log,"A",row,sel,None,form),first)
        self.assertEqual(len(log.history()),2)
        other=a.assigned(self.issue(req,actor="B"),"B","development",1)
        lb,sb=self.select(other,"B")
        disagreement=d.observe(lb,"B",other,sb,None,dict(form,category="conflict"))
        amended=d.observe(log,"A",row,sel,first["sha256"],dict(form,category="unknown"))
        self.assertEqual(amended["event"]["body"]["supersedes"],first["sha256"])
        self.assertEqual(lb.history()[-1],disagreement)
        ctx=dict(expected_prior=None,reviewer="A",role="development",observation_sha256=first["sha256"],subject="object:2",
                 provider="fixture",claim="synthetic",source_reference="fixture-1",basis="test",uncertainty="unknown")
        before=len(self.log.history())
        note=c.context(self.log,"keeper",ctx)
        self.assertEqual(c.context(self.log,"keeper",ctx),note)
        self.assertEqual(c.context(self.log,"other-keeper",ctx),note)
        self.assertEqual(len(self.log.history()),before+1)
        self.assertEqual(note["event"]["body"]["subject_at_revision"],form["objects"][1])
        revision=c.context(self.log,"keeper",dict(ctx,expected_prior=note["sha256"],claim="another synthetic statement"))
        self.assertEqual(revision["event"]["body"]["supersedes"],note["sha256"])
        with self.assertRaisesRegex(ValueError,"object number"):
            c.context(self.log,"keeper",dict(ctx,subject="object:3"))
        self.assertEqual(log.history()[-1],amended)
        saved_chain=self.log.history()
        # A -> B followed by delayed create A, a stale competing edit, and a missing precondition.
        for stale in (ctx,dict(ctx,expected_prior=note["sha256"],claim="third"),
                      {k:v for k,v in ctx.items() if k!="expected_prior"}):
            with self.assertRaises(ValueError):
                c.context(self.log,"keeper",stale)
        self.assertEqual(self.log.history(),saved_chain)
        retry=dict(ctx,expected_prior=note["sha256"],claim="another synthetic statement")
        self.assertEqual(c.context(self.log,"keeper",retry),revision)
        restored=c.context(self.log,"keeper",dict(ctx,expected_prior=revision["sha256"]))
        self.assertEqual(restored["event"]["body"]["supersedes"],revision["sha256"])
        with self.assertRaisesRegex(ValueError,"Stale context"):
            c.context(self.log,"keeper",ctx)
        self.assertEqual(self.log.history()[:-1],saved_chain)

    def test_pair_requires_visible_support_and_distinct_geometry(self):
        row=self.flow()
        log,sel=self.select(row,"A")
        form=self.form()
        for bad in (dict(transcription=""),dict(transcription="   "),dict(visible_range="unknown"),
                    dict(alternatives=""),dict(focus=1),dict(objects=[form["objects"][0],
                    dict(role="marker",box=form["objects"][0]["box"])])):
            with self.assertRaises(ValueError):
                d.observe(log,"A",row,sel,None,dict(form,**bad))
        self.assertEqual(len(log.history()),1)

    def test_native_boxes_after_resize_crop_and_edges(self):
        for cw,ch in [(863,477),(415,701),(1024,576)]:
            v=View(3840,2160,cw,ch)
            self.assertEqual(v.box((v.x,v.y),(cw+100,ch+100)),[0,0,3840,2160])
            self.assertIsNone(v.box((v.x-1,v.y),(cw,ch)))
            crop=View(3840,2160,cw,ch,(3840,2160))
            self.assertEqual(crop.box((cw-1,ch-1),(cw,ch)),[3839,2159,3840,2160])
            self.assertEqual(crop.box((30,40),(0,0)),[3840-cw,2160-ch,3870-cw,2200-ch])

class WindowTests(SessionCases):
    def open_window(self, frame="practice-b01"):
        self.ledger=d.answer_ledger("SYNTHETIC","development")
        self.root=tk.Tk()
        self.addCleanup(self.root.destroy)
        self.win=Window(self.root,self.ledger,d.builtin(frame),"SYNTHETIC")
        self.root.update()
        self.status=self.win.draft_status.get
        self.detail=self.win.msg.get
        self.assertEqual(self.status(),"New observation")
        return self.win

    def baseline(self):
        w=self.win
        w.cat.set("unknown")
        for key in ("evidence","uncertainty","exposure"):
            w.entries[key].set("synthetic")
        w.save()
        self.assertTrue(self.status().startswith("Saved revision "))
        self.assertTrue(self.detail().startswith("Receipt "))
        return self.status(),self.detail()

    def draw_box(self):
        w=self.win
        for event,x,y in [("<ButtonPress-1>",100,80),("<B1-Motion>",240,150),
                          ("<ButtonRelease-1>",240,150)]:
            u,v=w.view.display(x,y)
            w.c.event_generate(event,x=round(u),y=round(v))
        self.root.update()

    def test_text_category_and_full_revert_without_save(self):
        w=self.open_window()
        w.entries["role"].set("marker")
        self.assertEqual(self.status(),"Unsaved changes")
        w.entries["role"].set("")
        self.assertEqual((self.status(),self.detail()),("New observation",""))
        saved=self.baseline()
        panel=w.boxlist.master
        widgets={str(e.cget("textvariable")):e for e in panel.winfo_children() if isinstance(e,ttk.Entry)}
        for key,var in w.entries.items():
            with self.subTest(field=key):
                before=var.get()
                entry=widgets[str(var)]
                entry.insert("end","x")
                self.assertEqual(self.status(),"Unsaved changes")
                self.assertNotIn("Receipt",self.detail())
                entry.delete(len(before),"end")
                self.assertEqual((self.status(),self.detail()),saved)
        combo=next(e for e in panel.winfo_children() if isinstance(e,ttk.Combobox))
        combo.set("conflict")
        w.entries["evidence"].set("changed")
        combo.set("unknown")
        self.assertEqual(self.status(),"Unsaved changes")
        w.entries["evidence"].set("synthetic")
        self.assertEqual((self.status(),self.detail()),saved)

    def test_box_only_edit_revert_and_view_operations(self):
        w=self.open_window("practice-b04")
        w.entries["role"].set("cue")
        saved=self.baseline()
        self.draw_box()
        self.assertEqual((self.status(),self.detail()),("Unsaved changes","Box 1 added."))
        self.root.geometry("810x620")
        self.root.update()
        w.fit()
        self.assertEqual(self.status(),"Unsaved changes")
        w.boxlist.selection_set(0)
        w.remove()
        self.assertEqual(self.status(),saved[0])
        self.assertEqual(w.objects,[])
        self.draw_box()
        w.save()
        self.assertTrue(self.detail().startswith("Receipt "))
        w.boxlist.selection_set(0)
        w.remove()
        self.assertEqual(self.status(),"Unsaved changes")
        self.assertIn("renumbered",self.detail())

    def test_failed_save_no_op_and_successful_retry(self):
        w=self.open_window()
        saved=self.baseline()
        prior=w.prior
        before=self.ledger.history()
        w.entries["evidence"].set("")
        w.save()
        self.assertEqual(self.status(),"Unsaved changes")
        self.assertTrue(self.detail().startswith("Save failed:"))
        error=self.detail()
        w.entries["evidence"].set("")
        self.assertEqual(self.detail(),error)
        self.assertEqual(w.prior,prior)
        w.entries["evidence"].set("synthetic")
        self.assertEqual((self.status(),self.detail()),saved)
        w.entries["evidence"].set("revised")
        with patch.object(d.os,"rename",side_effect=OSError("fixture publication failure")):
            w.save()
        self.assertEqual(self.status(),"Unsaved changes")
        self.assertIn("fixture publication failure",self.detail())
        self.assertEqual(self.ledger.history(),before)
        w.save()
        self.assertNotEqual(w.prior,prior)
        self.assertTrue(self.status().startswith("Saved revision "))
        self.assertTrue(self.detail().startswith("Receipt "))
        self.assertEqual(len(self.ledger.history()),len(before)+1)

    def test_cancel_reopen_error_and_confirmed_reopen(self):
        w=self.open_window()
        saved=self.baseline()
        w.entries["evidence"].set("keep my edit")
        with patch.object(self.ledger,"history",side_effect=OSError("fixture read failure")):
            w.reopen()
        self.assertEqual((self.status(),self.detail()),("Unsaved changes","Reopen failed: fixture read failure"))
        before=w.draft()
        with patch("screen.messagebox.askokcancel",return_value=False) as prompt:
            w.reopen()
            self.root.tk.call(self.root.protocol("WM_DELETE_WINDOW"))
            self.assertEqual(prompt.call_count,2)
        self.assertEqual(w.draft(),before)
        self.assertEqual(self.status(),"Unsaved changes")
        self.assertNotIn("Receipt",self.detail())
        with patch("screen.messagebox.askokcancel",return_value=True):
            w.reopen()
        self.assertEqual(self.status(),saved[0])
        opened=self.detail()
        self.assertTrue(opened.startswith("Opened your revision "))
        w.cat.set("conflict")
        self.assertEqual((self.status(),self.detail()),("Unsaved changes",""))
        w.cat.set("unknown")
        self.assertEqual((self.status(),self.detail()),(saved[0],opened))
        self.assertEqual(w.entries["evidence"].get(),"synthetic")

    def test_live_box_resize_reopen_and_close_preserve_dirty_draft(self):
        r=self.fixture()
        f=r["frames"][0]
        path=Path(f["path"])
        Image.new("RGB",(1600,1000),(42,72,90)).save(path)
        f.update(width=1600,height=1000,sha256=sha(path))
        row=a.assigned(self.issue(self.prepared(r)),"A","development",1)
        ledger=d.answer_ledger("A","development")
        root=tk.Tk()
        try:
            win=Window(root,ledger,row,"A")
            root.update()
            self.assertEqual(win.entries["transcription"].get(),"")
            def draw():
                start,end=win.view.display(150,100),win.view.display(300,250)
                p,q=tuple(map(round,start)),tuple(map(round,end))
                for action,point in [("<ButtonPress-1>",p),("<B1-Motion>",q),("<ButtonRelease-1>",q)]:
                    win.c.event_generate(action,x=point[0],y=point[1])
                root.update()
                return win.view.box(p,q)
            draw()
            self.assertIn("label",win.msg.get())
            win.entries["role"].set("name")
            box=draw()
            self.assertEqual(win.objects,[dict(role="name",box=box)])
            self.assertEqual(win.msg.get(),"Box 1 added.")
            old_width=win.view.dw
            root.geometry("850x660")
            root.update()
            self.assertNotEqual(win.view.dw,old_width)
            self.assertEqual(win.objects[0]["box"],box)
            win.cat.set("unknown")
            for k in ("evidence","uncertainty","exposure"):
                win.entries[k].set("synthetic")
            win.entries["transcription"].set("  Aster 3  ")
            win.save()
            self.assertTrue(win.msg.get().startswith("Receipt"))
            self.assertTrue(win.msg.get().isascii() and root.title().isascii())
            self.assertEqual(ledger.history()[-1]["event"]["body"]["visual_interpretation"]["transcription"],"  Aster 3  ")
            # An object-only change also counts as a dirty draft.
            draw()
            draft=win.draft()
            close_command=root.protocol("WM_DELETE_WINDOW")
            with patch("screen.messagebox.askokcancel",return_value=False) as prompt:
                win.reopen()
                self.assertEqual(win.draft(),draft)
                root.tk.call(close_command)
                self.assertTrue(root.winfo_exists())
                self.assertEqual(win.draft(),draft)
                self.assertEqual(prompt.call_count,2)
            with patch("screen.messagebox.askokcancel",return_value=True) as prompt:
                win.reopen()
                prompt.assert_called_once()
            self.assertEqual(win.objects,[dict(role="name",box=box)])
            with patch("screen.messagebox.askokcancel",side_effect=AssertionError("clean form prompt")):
                win.reopen()
            win.entries["evidence"].set("unsaved words")
            with patch("screen.messagebox.askokcancel",return_value=False):
                win.reopen()
                self.assertEqual(win.entries["evidence"].get(),"unsaved words")
            with patch("screen.messagebox.askokcancel",return_value=True) as prompt:
                root.tk.call(close_command)
                prompt.assert_called_once()
            self.assertEqual(len([w for w in ledger.history() if w["event"]["kind"]=="observation"]),1)
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass

    def test_reviewer_ui_only_reads_own_answers_and_pinned_assignment(self):
        for role,task in [("development","B01"),("protected","B04")]:
            row=self.flow(role,task)
            ledger=d.answer_ledger("A",role)
            other=d.answer_ledger("B",role)
            (other.folder/"00000001.json").write_bytes(b"poisoned foreign answer")
            original=d.read_bytes
            def audit(path,*args):
                self.assertNotIn(self.log.folder,path.parents)
                self.assertNotIn(other.folder,path.parents)
                return original(path,*args)
            with patch.object(d,"read_bytes",side_effect=audit):
                root=tk.Tk()
                try:
                    win=Window(root,ledger,row,"A")
                    root.update()
                    self.assertEqual(win.cat.get(),"")
                    self.assertIn("unknown",d.CATEGORIES[task])
                    self.assertIn("conflict",d.CATEGORIES[task])
                    win.cat.set("conflict")
                    for k in ("evidence","uncertainty","exposure"):win.entries[k].set("automated fixture")
                    win.save()
                    self.assertTrue(win.msg.get().startswith("Receipt"),win.msg.get())
                    win.reopen()
                    self.assertEqual(win.cat.get(),"conflict")
                finally:
                    root.destroy()


if __name__=="__main__":
    unittest.main(verbosity=2)

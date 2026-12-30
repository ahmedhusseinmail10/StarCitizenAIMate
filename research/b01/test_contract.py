import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import adapter
import optics
import scorer
from contract import Sequence


def digest(data):
    return hashlib.sha256(data).hexdigest()


RELEASE = digest(b"synthetic contract example")
source = digest(b"generated stream")
inv = [[source, i, digest(bytes([i]))] for i in range(8)]
inventory = json.dumps({"ordered_frames": inv}).encode()
encounters = []
for n, truth in enumerate(("match", "match", "no_match", "match")):
    encounters.append(dict(id=str(n), first_ordinal=2*n, last_ordinal=2*n+1,
                           anchor=inv[2*n+1], truth=truth, correct_box=[0,0,8,8],
                           unresolved_rivals=[[2,2,5,5]] if n == 1 else [],
                           name="RSI PERSEUS", range="123.4m"))
key = json.dumps(dict(kind="synthetic-adjudicated", inventory_sha256=digest(inventory),
                      encounters=encounters)).encode()


def score(inventory_bytes, key_bytes, rows):
    return scorer.score(inventory_bytes, key_bytes, rows, inventory_pin=digest(inventory),
                        key_pin=digest(key), release_pin=RELEASE)


class OpticalReaderTests(unittest.TestCase):
    def test_generated_calibration_and_observation(self):
        # Independent noise tiles stand in for a name, marker and six glyphs.
        rng = np.random.default_rng(42)
        frame = np.zeros((44, 56, 3), dtype=np.uint8)
        def tile(left, top, width, height):
            ink = rng.integers(0, 2, (height, width, 1), dtype=np.uint8)
            frame[top:top+height, left:left+width] = ink * [200, 200, 0]

        tile(16, 21, 12, 7)
        tile(19, 9, 7, 6)
        for digit in range(6):
            tile(16 + 6*digit, 32, 6, 8)
        profile = dict(calibration=[(0, 16, 21, "123.4m")], template_index=0,
                       name_box=[16,21,28,28], chevron_box=[19,9,26,15],
                       range_cells=list(range(0,37,6)), range_y=[11,19],
                       cyan=dict(b_minus_r=20,g_minus_r=20,b_min=100,g_min=100),
                       glyph_shift=0, glyph_min=.98, glyph_margin=.01,
                       name_min=.99, chevron_min=.99, marker_dx=12, marker_above=[2,16])
        provider = SimpleNamespace(frame=lambda index: (frame, {"image_sha256": digest(frame.tobytes())}))
        reader = optics.Reader(provider, profile)
        row = adapter.observe(Sequence(), reader, optics, frame, source="generated",
                              profile=RELEASE, ordinal=0, frame=0, t=0)
        self.assertEqual(row["diagnostics"]["range_text"], "123.4m")
        self.assertEqual(row["diagnostics"]["chevron_boxes"], [[19,9,26,15]])
        self.assertIsNone(row["marker_point"])


class SequenceTests(unittest.TestCase):
    def setUp(self):
        self.seq=Sequence()

    def event(self,n,value,**extra):
        args=dict(source="synthetic-source",profile=RELEASE,ordinal=n,frame=30*n,
                  t=n*.5,pixels=bytes([value])*300,size=(10,10),name="RSI PERSEUS",
                  distance="123.4m",chevrons=[[1,1,5,4]],rivals=[])
        return self.seq.step(**dict(args,**extra))

    def prime_diagnostic(self):
        self.event(0,1)
        row = self.event(1,2)
        self.assertIsNone(row["marker_point"])
        self.assertTrue(row["diagnostics"]["repeated_geometry"])
        self.assertIsNotNone(self.seq.at("synthetic-source",RELEASE,0.5)["raw_point"])
        return self.seq.epoch

    def assert_invalid_at_pause(self, previous_epoch, reason):
        self.assertGreater(self.seq.epoch,previous_epoch)
        self.assertEqual(self.seq.reason,reason)
        self.assertIsNone(self.seq.pending)
        for _ in range(2):
            self.assertIsNone(self.seq.at("synthetic-source",RELEASE,0.5))
        self.assertEqual(self.seq.last,(1,30,0.5))
        fresh = self.event(2,3)
        self.assertFalse(fresh["diagnostics"]["repeated_geometry"])
        self.assertIsNone(fresh["marker_point"])

    def test_stop_at_frozen_timestamp(self):
        epoch = self.prime_diagnostic()
        self.seq.stop()
        self.assert_invalid_at_pause(epoch,"stop")

    def test_nonnumeric_time_at_frozen_timestamp(self):
        epoch = self.prime_diagnostic()
        with self.assertRaises(TypeError):
            self.event(2, 3, t="paused")
        self.assert_invalid_at_pause(epoch, "bad_time")

    def test_direct_query_with_nonnumeric_time_at_frozen_timestamp(self):
        epoch = self.prime_diagnostic()
        with self.assertRaises(TypeError):
            self.seq.at("synthetic-source", RELEASE, "paused")
        self.assert_invalid_at_pause(epoch, "bad_time")

    def check_failure_at_pause(self, stage):
        from contextlib import nullcontext
        epoch = self.prime_diagnostic()
        failure = RuntimeError(stage)
        observation = dict(name_hits=[([3,8,7,10],.9)], marker_hits=[])
        reader = SimpleNamespace(observe=lambda image: observation, chevron=np.ones((1,1)),
                                 p=dict(marker_dx=3,marker_above=[1,5]))
        optics = SimpleNamespace(mask=lambda image,p: np.zeros(image.shape[:2],np.uint8))
        guard = nullcontext()
        if stage=="reader":
            guard = patch.object(reader,"observe",side_effect=failure)
        elif stage=="components":
            guard = patch.object(adapter.cv2,"connectedComponentsWithStats",side_effect=failure)
        with guard, self.assertRaises(RuntimeError) as raised:
            adapter.observe(self.seq,reader,optics,np.zeros((10,10,3),np.uint8),
                            source="synthetic-source",profile=RELEASE,
                            ordinal=2,frame=60,t=0.5)
        self.assertIs(raised.exception,failure)
        self.assert_invalid_at_pause(epoch,"adapter_failure")

    def test_reader_failure_at_frozen_timestamp(self):
        self.check_failure_at_pause("reader")

    def test_component_failure_at_frozen_timestamp(self):
        self.check_failure_at_pause("components")

    def test_identical_pixels_then_unique(self):
        self.event(0,1)
        dup=self.event(1,1)
        self.assertFalse(dup["diagnostics"]["repeated_geometry"])
        self.assertEqual(dup["reason"],"repeated_decoded_pixels")
        distinct=self.event(2,2)
        self.assertTrue(distinct["diagnostics"]["repeated_geometry"])
        self.assertEqual((distinct["state"],distinct["marker_point"]),("unknown",None))

    def test_different_encodings_same_decoded_content(self):
        import cv2
        frame=np.arange(300,dtype=np.uint8).reshape(10,10,3)
        enc=[cv2.imencode(".png",frame,[cv2.IMWRITE_PNG_COMPRESSION,k])[1] for k in (0,9)]
        self.assertNotEqual(enc[0].tobytes(),enc[1].tobytes())
        for n,buf in enumerate(enc):
            out=self.event(n,0,pixels=cv2.imdecode(buf,cv2.IMREAD_COLOR).tobytes())
        self.assertEqual(out["reason"],"repeated_decoded_pixels")
        self.assertFalse(out["diagnostics"]["repeated_geometry"])

    def test_bad_index_rejected_and_evidence_cleared(self):
        for override in (dict(frame=30),dict(frame=0),dict(ordinal=1),dict(ordinal=0)):
            self.setUp()
            self.event(1,1)
            with self.assertRaises(ValueError):
                self.event(2,2,**override)
            self.assertIsNone(self.seq.diagnostic)
            self.assertFalse(self.event(2,3)["diagnostics"]["repeated_geometry"])

    def test_resets_and_expiry(self):
        for override in (dict(seek=True),dict(source="other"),dict(profile="other"),
                         dict(t=1.3),dict(ordinal=3)):
            self.setUp()
            first=self.event(1,1)
            next_row=self.event(2,2,**override)
            self.assertGreater(next_row["diagnostics"]["epoch"],first["diagnostics"]["epoch"])
            self.assertFalse(next_row["diagnostics"]["repeated_geometry"])
        self.setUp()
        self.event(1,1)
        self.assertIsNone(self.seq.at("synthetic-source",RELEASE,1.3))
        self.event(2,2,t=1.5)
        with self.assertRaises(ValueError):
            self.event(0,3)
        self.assertIsNone(self.seq.diagnostic)
        self.assertFalse(self.event(0,3,seek=True)["diagnostics"]["repeated_geometry"])

    def test_skipped_empty_and_rivals(self):
        for n,(chevs,rivals,search,state) in enumerate([
                (None,[],"skipped","unknown"),([],[],"searched_empty","unknown"),
                ([[0,0,3,3]],[[2,1,5,5]],"hits","conflict"),
                ([[0,0,3,3],[5,5,8,8]],[],"hits","conflict")]):
            out=self.event(n,n,chevrons=chevs,rivals=rivals)
            self.assertEqual((out["diagnostics"]["chevron_search"],out["state"],out["marker_point"]),
                             (search,state,None))
            self.assertEqual(out["diagnostics"]["rival_boxes"],rivals)

    def test_adapter_retains_nonchevron_pixels_and_raw_evidence(self):
        frame=np.zeros((64,80,3),np.uint8)
        frame[12:18,45:50]=[255,240,5]
        p=dict(marker_dx=30,marker_above=[5,35],cyan=dict(b_minus_r=35,g_minus_r=17,b_min=85,g_min=68))
        obs=dict(name_hits=[([30,44,50,50],.9)],name_text="RSI PERSEUS",range_text="123.4m",
                 marker_hits=[([22,20,30,25],.85)])
        reader=SimpleNamespace(p=p,chevron=np.ones((5,8)),observe=lambda im:obs)
        out=adapter.observe(self.seq,reader,optics,frame,source="fixture",
                                       profile=RELEASE,ordinal=0,frame=0,t=0)
        self.assertEqual(out["state"],"conflict")
        self.assertIn([45,12,50,18],out["diagnostics"]["rival_boxes"])
        self.assertIsNone(out["marker_point"])


class Scoring(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(source_sha256=s,frame_index=i,image_sha256=h,freeze_sha256=RELEASE,
                        state="candidate",marker_point=[4,4],name_text="RSI PERSEUS",range_text="123.4m")
                   for s,i,h in inv]

    def test_overlap_no_credit_and_errors(self):
        self.rows[-1]["marker_point"]=[30,30]
        c=score(inventory,key,self.rows)
        self.assertEqual([c[k] for k in ("correct","overlap_unresolved","unresolvable_assigned",
                                          "miss_assigned","wrong_object","false_association")],[1]*6)
        for row in self.rows:
            row.update(marker_point=None,state="conflict")
        c=score(inventory,key,self.rows)
        self.assertEqual((c["miss_abstained"],c["no_match_abstained"],c["unresolvable_abstained"]),(2,1,1))

    def test_wrong_freeze_truncation_reorder_and_duplicates(self):
        for bad in (self.rows[1:],self.rows[:2],self.rows[::-1],self.rows+[self.rows[-1]],
                    [self.rows[1]]+self.rows[1:],
                    [dict(self.rows[0],freeze_sha256="v1")]+self.rows[1:],
                    [dict(self.rows[0],image_sha256="wrong")]+self.rows[1:]):
            with self.assertRaises(ValueError):
                score(inventory,key,bad)

    def test_forged_key_or_jointly_truncated_inputs(self):
        edited=json.loads(key)
        edited["encounters"]=edited["encounters"][:1]
        tiny=json.loads(inventory)
        tiny["ordered_frames"]=tiny["ordered_frames"][:2]
        for ib,kb in ((inventory,json.dumps(edited).encode()),(json.dumps(tiny).encode(),key),
                      (json.dumps(tiny).encode(),json.dumps(edited).encode())):
            with self.assertRaisesRegex(ValueError,"custody"):
                score(ib,kb,self.rows[:2])

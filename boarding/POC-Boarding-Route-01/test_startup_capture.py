import unittest
from unittest.mock import Mock

import numpy as np

from approach_demo import Halt, RangeConsensus, paired


class StartupCaptureTests(unittest.TestCase):
    def test_reopens_window_capture_and_requires_two_new_range_readings(self):
        stream=Mock()
        old_reference=stream.ref
        run=Mock()
        votes=RangeConsensus()
        pixels=np.arange(144,dtype=np.float32).reshape(12,12)
        def vote(sequence,stamp):
            return votes.feed(sequence,stamp,stamp+.05,(.67,.44),169.8,pixels)
        self.assertIsNone(vote(1,10))
        mismatched=Halt("No fresh, visually consistent game frame. worst tile 62%")
        rect=(0,116,3840,2044)
        def read(_):
            if stream.ref is old_reference:
                raise mismatched
            self.assertIsNone(stream.ref)
            stream.ref=Mock()
            return (12,pixels,rect)
        stream.read.side_effect=read
        self.assertEqual(paired(run,stream,on_mismatch=votes.clear)[2],rect)
        self.assertEqual(stream.read.call_count,3)
        stream.close.assert_called_once_with()
        self.assertIsNone(vote(2,12))
        self.assertEqual(vote(3,13),169.8)
        run.port.pulse.assert_not_called()

    def test_persistent_mismatch_halts_without_input(self):
        run,stream=Mock(),Mock()
        stream.read.side_effect=Halt("No fresh, visually consistent game frame. worst tile 62%")
        with self.assertRaisesRegex(Halt,"worst tile 62%"):
            paired(run,stream)
        self.assertEqual(stream.read.call_count,4)
        stream.close.assert_called_once_with()
        run.port.pulse.assert_not_called()

    def test_focus_loss_while_retrying_aborts_before_reopening(self):
        run,stream=Mock(),Mock()
        run.port.check.side_effect=[None,RuntimeError("focus lost")]
        stream.read.side_effect=Halt("No fresh, visually consistent game frame.")
        with self.assertRaisesRegex(RuntimeError,"focus lost"):
            paired(run,stream)
        stream.read.assert_called_once()
        stream.close.assert_not_called()
        run.port.pulse.assert_not_called()

"""Offline checks for reacquisition inside the lift and along the named approach."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import approach_demo as app
import entry
import route


class StageSearchTests(unittest.TestCase):
    def test_lowered_console_is_found_to_the_side_without_interacting(self):
        missing=Image.new("RGB",(96,64))
        found=Image.new("RGB",missing.size,"purple")
        run=Mock()
        run.port.cancel.wait.return_value=False
        turns=[]
        def pulse(key,stamp,dx,dy):
            self.assertEqual(key,"aim")
            turns.append((dx,dy))
        def frame():
            return found if any(dx<0 for dx,_ in turns) else missing
        run.port.pulse.side_effect=pulse
        with TemporaryDirectory() as directory, ExitStack() as ctx:
            run.directory=Path(directory)
            ctx.enter_context(patch("compass_leg.paired",side_effect=lambda *_:(1,frame(),(0,0,96,64))))
            ctx.enter_context(patch.object(entry,"panel",side_effect=lambda im,**_: (.5,.6,.07,.20) if im is found else None))
            ctx.enter_context(patch.object(entry,"glyph",return_value=.95))
            ctx.enter_context(patch.object(route,"refreshed",return_value=1))
            ctx.enter_context(patch.object(route,"settled_side",side_effect=lambda *_:(1,frame())))
            entry.survey(run,None,None)
        self.assertEqual(turns[:5],[(0,145)]*5)
        self.assertEqual(len(turns),7)
        self.assertGreater(turns[5][0],0)
        self.assertLess(turns[6][0],0)
        self.assertEqual(run.log.call_args.args[0],"PANEL")

    def test_lost_interior_doorway_resumes_only_on_verified_walkway(self):
        blank=Image.new("RGB",(96,64))
        with ExitStack() as ctx:
            room=ctx.enter_context(Image.open(route.ROOT/"room.jpg"))
            run=Mock()
            run.directory=Path(ctx.enter_context(TemporaryDirectory()))
            run.port.cancel.wait.return_value=False
            def frame(*_):
                return 1,room if run.port.pulse.called else blank
            ctx.enter_context(patch.object(route,"settled_side",side_effect=frame))
            ctx.enter_context(patch.object(route,"refreshed",return_value=1))
            feet=ctx.enter_context(patch.object(route,"walk_interior_steps"))
            route.finish_walk(run,None)
            feet.assert_called_once_with(run,None)
            self.assertEqual([a.args[0] for a in run.port.pulse.call_args_list],["aim"])

    def test_named_range_recovery_rejects_impossible_range(self):
        run=Mock()
        marker=Mock()
        marker.read.side_effect=[(.5,.4,5),(.5,.4,118)]
        ocr=app.StepRangeOCR(Mock(),120,500)
        seen=[]
        def search(run,stream,recognize):
            seen.extend([recognize(object()),recognize(object())])
        with patch("boarding_recovery.search_nearby",side_effect=search), \
             patch.object(app,"rear_gear",return_value=None):
            app.search_approach_view(run,None,marker,(.5,.5),ocr,120,False)
        self.assertEqual(seen,[False,True])
        run.port.pulse.assert_not_called()

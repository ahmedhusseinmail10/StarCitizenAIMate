from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo
import route


class UpperRecoveryTests(unittest.TestCase):
    def test_climb_hold_releases_at_crest_before_on_foot_hud(self):
        import boarding_navigation as navigation
        guide = route.ROOT.parent / 'Perseus-Upper-Turret-Training' / 'guided-20270101-150633'
        run = Mock()
        with Image.open(guide/'view-0025.jpg') as mounted, Image.open(guide/'view-0027.jpg') as crest, \
             Image.open(guide/'view-0028.jpg') as standing:
            w,h = mounted.size
            run.rect = (0,0,w,h)
            release = navigation.LadderRelease(run)
            with patch.object(navigation, 'unobstructed'), \
                 patch.object(navigation, 'screen_pixels', side_effect=[mounted, crest, standing]) as capture, \
                 patch.object(navigation.time, 'monotonic', side_effect=[5., 5.02, 5.09, 5.18]):
                self.assertFalse(release.is_set())
                self.assertFalse(release.is_set())
                self.assertTrue(release.is_set())
                self.assertTrue(release.is_set())
                self.assertEqual(capture.call_count,3)

    def test_two_stationary_upper_wall_views_resume_at_turn(self):
        with Image.open(route.ROOT/"upper-lift-turn-stopped.jpg") as stopped, \
             Image.open(route.ROOT/"lower-console-front.jpg") as lower:
            self.assertTrue(route.upper_landing_view(stopped))
            self.assertFalse(route.upper_landing_view(lower))
            run=Mock()
            with patch.object(route,"live",return_value=(2,stopped)), patch.object(route,"interior") as turn:
                self.assertTrue(route.resume_at_console(run,None,None,stopped))
                turn.assert_called_once()
            with patch.object(route,"live",return_value=(2,lower)), patch.object(route,"interior") as turn:
                self.assertFalse(route.resume_at_console(run,None,None,stopped))
                turn.assert_not_called()
            run.port.pulse.assert_not_called()

    def test_half_turn_continues_if_bearing_wraps_or_drops_out(self):
        run=Mock()
        run.navigation_heading.return_value=None
        run.port.cancel.wait.return_value=False
        with Image.open(route.ROOT/"upper-front.jpg") as panel, \
             Image.open(route.ROOT/"room.jpg") as interior, \
             patch.object(route,"settled_side",side_effect=[(1,panel)]*3+[(2,interior)]), \
             patch.object(route,"refreshed",return_value=3), \
             patch("boarding_navigation.map_bearing",side_effect=[-174,179,None]):
            route.turn_to_interior(run,None)
        self.assertEqual([c.args for c in run.port.pulse.call_args_list],[("aim",3,-400,0)]*3)

    def test_first_step_recovery_needs_actual_travel_and_sends_only_remaining_step(self):
        with TemporaryDirectory() as folder, Image.open(route.ROOT/"room.jpg") as before, \
             Image.open(route.ROOT/"room-step.jpg") as after:
            directory=Path(folder)
            before.save(directory/"before-interior-step-1.jpg",quality=94)
            run=Mock()
            with patch.object(route,"settled_side",return_value=(1,before)), \
                 patch.object(route,"walk_interior_steps") as walk:
                self.assertFalse(route.resume_first_interior_step(run,None,directory))
                walk.assert_not_called()
            with patch.object(route,"settled_side",return_value=(2,after)) as read, \
                 patch.object(route,"walk_interior_steps") as walk:
                self.assertTrue(route.resume_first_interior_step(run,None,directory))
                self.assertEqual(read.call_count,2)
                walk.assert_called_once_with(run,None,first_step_verified=True)
            (directory/"before-interior-step-2.jpg").touch()
            self.assertFalse(route.resume_first_interior_step(run,None,directory))

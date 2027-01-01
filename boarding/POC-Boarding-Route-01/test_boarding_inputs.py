import ctypes
import time
import unittest
from unittest.mock import Mock, patch

import approach_demo
import boarding_inputs as inputs
from route import SceneChanged


class BoardingInputTests(unittest.TestCase):
    def test_native_wheel_detent_and_f12_scancodes(self):
        events = []
        def record(count, ptr, size):
            event = ctypes.cast(ptr, ctypes.POINTER(inputs.Input)).contents
            if event.kind == 0:
                events.append(("mouse", event.data.mouse.flags, event.data.mouse.data))
            else:
                events.append(("key", event.data.key.flags, event.data.key.scan))
            return 1
        with patch.object(inputs,"send",side_effect=record):
            inputs.boarding_event("wheel-up")
            inputs.boarding_event("F12", True)
            inputs.boarding_event("F12", False)
        self.assertEqual(events, [("mouse",0x0800,120),("key",8,0x58),("key",10,0x58)])

    def test_focus_loss_or_pointer_outside_stops_wheel(self):
        sent = Mock()
        guard = Mock(side_effect=[True,True,False])
        port = inputs.BoardingPort(guard, 123, sent)
        with patch("inputs.down",return_value=False), patch.object(inputs,"pointer_over_game",side_effect=[True,False]):
            port.pulse("wheel-up",time.monotonic())
            with self.assertRaises(inputs.Halt):
                port.pulse("wheel-up",time.monotonic())
            with self.assertRaises(RuntimeError):
                port.pulse("wheel-up",time.monotonic())
        sent.assert_called_once_with("wheel-up")

    def test_f12_releases_on_interruption(self):
        sent = Mock()
        port = inputs.BoardingPort(Mock(side_effect=[True,False]), 123, sent)
        with patch("inputs.down",return_value=False), patch.object(inputs,"down",return_value=False):
            with self.assertRaises(RuntimeError):
                port.pulse("F12",time.monotonic())
        self.assertEqual([call.args for call in sent.call_args_list],[("F12",True),("F12",False)])
        self.assertFalse(port.owned)

    def test_small_adjustments_use_scancodes_and_fixed_hold(self):
        recorded=[]
        def capture(_,ptr,size):
            item=ctypes.cast(ptr,ctypes.POINTER(inputs.Input)).contents
            recorded.append((item.kind,item.data.key.scan,item.data.key.flags,time.monotonic()))
            return 1
        with patch.object(inputs,"send",side_effect=capture),patch("inputs.down",return_value=False), \
             patch.object(inputs,"down",return_value=False):
            port=inputs.BoardingPort(lambda:True,123)
            port.walk_seconds=8
            for key,scan in (("A",0x1e),("D",0x20),("S",0x1f)):
                port.pulse(key,time.monotonic())
                start,end=recorded[-2:]
                self.assertEqual((start[:3],end[:3]),((1,scan,8),(1,scan,10)))
                self.assertGreaterEqual(end[3]-start[3],.13)
                self.assertLess(end[3]-start[3],.30)
            self.assertFalse(port.owned)

    def test_adjustments_release_on_focus_loss_stop_or_interruption(self):
        import threading
        for cause in ("focus","stop","interrupt"):
            with self.subTest(cause=cause):
                events=[]
                port=inputs.BoardingPort(lambda:cause!="focus" or not events,123)
                port.walk_interrupt=threading.Event()
                def send(key,pressed):
                    events.append((key,pressed))
                    if pressed and cause=="stop":port.stop()
                    if pressed and cause=="interrupt":port.walk_interrupt.set()
                port.send_event=send
                with patch("inputs.down",return_value=False),patch.object(inputs,"down",return_value=False):
                    if cause=="interrupt":port.pulse("A",time.monotonic())
                    else:
                        with self.assertRaises(RuntimeError):port.pulse("A",time.monotonic())
                self.assertEqual(events,[("A",True),("A",False)])
                self.assertFalse(port.owned)

    def test_adjustments_do_not_take_a_users_key_or_use_old_frames(self):
        port=inputs.BoardingPort(lambda:True,123,Mock())
        with patch("inputs.down",return_value=False),patch.object(inputs,"down",side_effect=lambda vk:vk==ord("S")):
            with self.assertRaisesRegex(inputs.Halt,"already held"):
                port.pulse("S",time.monotonic())
            with self.assertRaisesRegex(inputs.Halt,"expired"):
                port.pulse("D",time.monotonic()-.4)
        port.send_event.assert_not_called()

    def test_speed_retains_progress_across_scene_recheck(self):
        speed = inputs.StartingSpeed()
        run = Mock()
        run.port.cancel.wait.return_value = False
        with patch("route.refreshed",side_effect=[0,SceneChanged(None),1]), patch("time.monotonic",return_value=1):
            speed.apply(run,None,None)
            self.assertEqual(speed.remaining,inputs.SPEED_NOTCHES-1)
            speed.apply(run,None,None)
        self.assertEqual(speed.remaining,0)
        self.assertEqual(run.port.pulse.call_count,inputs.SPEED_NOTCHES)

    def test_stop_ends_speed_burst(self):
        speed = inputs.StartingSpeed()
        run = Mock()
        run.port.cancel.wait.return_value = True
        with patch("route.refreshed",return_value=time.monotonic()):
            with self.assertRaises(inputs.Halt):
                speed.apply(run,None,None)
        self.assertEqual(run.port.pulse.call_count,1)

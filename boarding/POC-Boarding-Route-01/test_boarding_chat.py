"""Read-only chat recognition and one-shot input tests with retained game views."""
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo
from boarding_chat import chat_rows, hide_open_chat

ROOT = Path(__file__).resolve().parent
RECORDING = ROOT.parent/"POC008-B1"/"AIMate-POC008-B1-Spatial-Intelligence"/"data"


class BoardingChatTests(unittest.TestCase):
    def setUp(self):
        self.chat = self.enterContext(Image.open(RECORDING/"old-0248.jpg"))
        self.quiet = self.enterContext(Image.open(RECORDING/"fresh-0000.jpg"))

    def test_open_chat_at_native_crop_and_lower_resolutions(self):
        for width in (960,1920,2560,3840):
            with self.subTest(width=width):
                frame = self.chat.resize((width,round(width*9/16)))
                view = frame.crop((0,round(width*.03),width,frame.height))
                self.assertTrue(chat_rows(view))

    def test_ignores_single_row_and_closed_hud(self):
        single = Image.new("RGB", self.chat.size)
        single.paste(self.chat.crop((0,222,250,235)),(0,222))
        self.assertFalse(chat_rows(single))
        for n in ("rear-gear-head-on.jpg","room.jpg","AIMate-boarding-rm7fju2m-range.png","far-overlap-handoff.jpg"):
            with self.subTest(name=n), Image.open(ROOT/n) as frame:
                self.assertFalse(chat_rows(frame))
        self.assertFalse(chat_rows(self.quiet))

    def test_one_toggle_then_verify_without_toggling_again(self):
        for after, expected in ((self.quiet,"no longer"),(self.chat,"may still")):
            with self.subTest(expected=expected):
                run = Mock()
                run.port.cancel.wait.return_value = False
                stamp=time.monotonic()
                with patch("route.live",side_effect=[(stamp,self.chat)]+[(stamp,after)]*4):
                    self.assertTrue(hide_open_chat(run,None,self.chat))
                run.port.pulse.assert_called_once_with("F12",stamp)
                self.assertIn(expected,run.log.call_args.args[1])

    def test_no_toggle_when_chat_closed_disappears_or_focus_lost(self):
        run = Mock()
        with patch("route.live",return_value=(2,self.quiet)) as read:
            self.assertFalse(hide_open_chat(run,None,self.quiet))
            read.assert_not_called()
            self.assertFalse(hide_open_chat(run,None,self.chat))
        with patch("route.live",return_value=(time.monotonic()-1,self.chat)):
            self.assertFalse(hide_open_chat(run,None,self.chat))
        with patch("route.live",side_effect=approach_demo.Halt("Focus lost")):
            with self.assertRaisesRegex(approach_demo.Halt,"Focus lost"):
                hide_open_chat(run,None,self.chat)
        run.port.pulse.assert_not_called()

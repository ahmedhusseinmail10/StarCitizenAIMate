import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from aimate_vision_tester import preprocess,scores,LABELS
@pytest.mark.parametrize('shape',[(2160,3840,3),(720,1280,3),(640,480,3)])
def test_preprocess(shape):
    a=preprocess(np.zeros(shape,np.uint8)); assert a.shape==(1,3,320,320); assert a.dtype==np.float32; assert a.flags.c_contiguous; assert np.isfinite(a).all()
def test_scores():
    assert np.all(scores(np.zeros((1,8)))==.5); assert len(LABELS)==8
@pytest.mark.parametrize('a',[np.zeros((1,7)),np.full((1,8),np.nan)])
def test_invalid(a):
    with pytest.raises(ValueError):scores(a)

def test_preferences(tmp_path):
    from aimate_vision_tester import load_preferences,save_preferences
    p=tmp_path/'config'/'prefs.json'
    assert load_preferences(p)['scale']=='175'
    save_preferences(p,dict(scale='150',fps='3',threads='2',threshold=.45))
    assert load_preferences(p)==dict(scale='150',fps='3',threads='2',threshold=.45)
    p.write_text('{bad'); assert load_preferences(p)['fps']=='2'

def test_pause_release():
    from aimate_vision_tester import App
    from unittest.mock import Mock
    a=App.__new__(App); a.root=Mock(); a.job='job'; cap=Mock(); a.cap=cap
    a.pause(); cap.release.assert_called_once(); a.root.after_cancel.assert_called_once_with('job'); assert a.cap is None and a.job is None

def test_gui(tmp_path,monkeypatch):
    import tkinter as tk
    from aimate_vision_tester import App
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    try: root=tk.Tk()
    except tk.TclError: pytest.skip('Display unavailable')
    try:
        a=App(root,'unused.onnx'); root.geometry('1400x900'); root.update()
        assert len(a.values)==8
        assert a.side.winfo_width()>0
        assert a.canvas.winfo_width()>0
        a.scale.set('175'); a.settings(); root.update()
        assert a.side.winfo_width()>=a.values[0].winfo_reqwidth()
        a.close()
    finally:
        try: root.destroy()
        except tk.TclError: pass

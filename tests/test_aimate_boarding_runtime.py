import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from aimate_boarding_runtime import Runtime,State,COMMANDS,SHIPS
LABELS=('hangar','ship_exterior','approaching_ship','ship_entrance','interaction_prompt','elevator','boarding','interior')
def scores(*keys): return {k:.95 if k in keys else 0.0 for k in LABELS}
def test_registry():
    assert len({c.key for c in COMMANDS})==len(COMMANDS)
    assert [c.key for c in COMMANDS if c.implemented]==['board_perseus']
    assert len(SHIPS)==5
@pytest.mark.parametrize('key',[c.key for c in COMMANDS if not c.implemented])
def test_locked(key):
    r=Runtime()
    with pytest.raises(ValueError): r.configure(key,True)
    with pytest.raises(ValueError): r.start(key)
def test_sequence():
    r=Runtime(); r.start()
    for i in range(3): r.observe(scores('hangar','ship_exterior'),i*.5)
    assert r.state==State.ENTRANCE
    for i in range(3,6): r.observe(scores('ship_entrance','elevator'),i*.5)
    assert r.state==State.TRANSIT
    for i in range(6,9): r.observe(scores('interior'),i*.5)
    assert r.state==State.COMPLETE
@pytest.mark.parametrize('bad',[{},scores(),dict(scores('hangar','ship_exterior'),hangar=float('nan'))])
def test_uncertain(bad):
    r=Runtime(); r.start(); assert r.observe(bad,0)==State.UNCERTAIN
@pytest.mark.parametrize('t',[0,3,-1,float('inf')])
def test_invalid_time(t):
    r=Runtime(); r.start(); r.observe(scores('hangar','ship_exterior'),0); assert r.observe(scores('hangar','ship_exterior'),t)==State.UNCERTAIN
def test_stop():
    r=Runtime(); r.start(); r.stop(); assert r.observe(scores('hangar','ship_exterior'),0)==State.STOPPED
    r.start(); r.configure('board_perseus',False); assert r.state==State.STOPPED
    with pytest.raises(ValueError): r.start()
def test_duplicate_start():
    r=Runtime(); r.start()
    with pytest.raises(ValueError): r.start()

from aimate_boarding_runtime import load_scale,save_scale,build_ui
@pytest.mark.parametrize('value',range(100,251,25))
def test_scale_preferences(tmp_path,value):
    p=tmp_path/'ui.json'; assert load_scale(p)==175
    save_scale(p,value); assert load_scale(p)==value

def test_invalid_preferences(tmp_path):
    p=tmp_path/'ui.json'; p.write_text('{bad'); assert load_scale(p)==175
    with pytest.raises(ValueError): save_scale(p,123)

@pytest.mark.parametrize('size',['1280x720','1920x1080'])
def test_ui(tmp_path,size):
    import tkinter as tk
    root=tk.Tk()
    try:
        runtime,page,selector,canvas,buttons,font=build_ui(root,tmp_path/'ui.json')
        root.geometry(size); root.update(); assert font.cget('size')==21
        root.update(); assert canvas.winfo_ismapped()
        assert len(buttons)==30 and all(b.instate(['disabled']) for b in buttons)
        assert 'offline_demo' not in canvas.winfo_children()[0].children
        rail = page.children['triggered_actions']
        if size == '1920x1080':
            assert rail.winfo_ismapped() and rail.winfo_rootx() >= canvas.winfo_rootx() + canvas.winfo_width()
            pinned_position = rail.winfo_rooty()
            canvas.yview_moveto(1); root.update()
            assert rail.winfo_rooty() == pinned_position
        else:
            stop = root._aimate_emergency
            toggle = next(w for w in stop.master.winfo_children() if w.cget('text') == 'Action list (0)')
            assert toggle.winfo_ismapped() and not rail.winfo_ismapped()
            dashboard_width = canvas.winfo_width()
            toggle.invoke(); root.update()
            assert rail.winfo_ismapped() and stop.winfo_ismapped() and canvas.winfo_width() == dashboard_width
            toggle.invoke(); root.update()
            assert not rail.winfo_ismapped() and canvas.winfo_width() == dashboard_width
        for value in (100,175,250):
            canvas.yview_moveto(0); root.update()
            selector.set(str(value)); root.update()
            assert font.cget('size')==round(12*value/100)
            assert load_scale(tmp_path/'ui.json')==value
            canvas.yview_moveto(1); root.update(); assert canvas.yview()[1]>.99
        buttons[0].invoke(); assert runtime.state == State.IDLE
        root._aimate_emergency.invoke(); assert runtime.state == State.STOPPED
    finally: root.destroy()

@pytest.mark.parametrize('dpi',[96,144,240])
@pytest.mark.parametrize('value',[150,175,250])
def test_scaled_control_geometry(tmp_path,dpi,value):
    import tkinter as tk
    from tkinter import ttk
    root=tk.Tk()
    try:
        root.tk.call('tk','scaling',dpi/72)
        prefs=tmp_path/'ui.json'; save_scale(prefs,value)
        runtime,page,selector,canvas,buttons,font=build_ui(root,prefs)
        root.geometry('1200x700'); root.update()
        line=font.metrics('linespace')
        assert selector.winfo_width() >= 4*line
        assert selector.winfo_height() >= line
        home=page
        home_canvas=next(w for w in home.winfo_children() if isinstance(w,tk.Canvas))
        panel=next(w for w in home_canvas.winfo_children() if isinstance(w,ttk.Frame))
        actions=panel.nametowidget("mining.!frame2.laser_on")
        controls=[actions.children["trigger"], actions.children["add"]]
        assert len(controls)==2
        trigger,add=controls
        assert trigger.winfo_rooty()+trigger.winfo_height() <= add.winfo_rooty()
        assert all(w.winfo_width()>=w.winfo_reqwidth() for w in controls)
        assert abs(panel.winfo_rooty()-home_canvas.winfo_rooty())<=2
        assert root._aimate_emergency.winfo_ismapped()
        brand=panel.children['brand']
        assert brand.winfo_reqwidth() <= brand.winfo_width() <= home_canvas.winfo_width()
        assert brand.winfo_reqheight() <= brand.winfo_height()
        root.update()
        assert all(im.width()>=line and im.height()>=line for im,_,_ in root._aimate_indicators)
        scroll=next(w for w in canvas.master.winfo_children() if isinstance(w,ttk.Scrollbar))
        assert scroll.winfo_width()>=line
        assert all(b.instate(['disabled']) for b in buttons)
        canvas.yview_moveto(1); root.update(); assert canvas.yview()[1]>.99
    finally: root.destroy()

@pytest.mark.parametrize('value',[125,150,175,250])
def test_top_alignment_and_stop(tmp_path,value):
    import tkinter as tk
    from tkinter import ttk
    root=tk.Tk()
    try:
        prefs=tmp_path/'ui.json'; save_scale(prefs,value)
        runtime,page,selector,canvas,buttons,font=build_ui(root,prefs)
        for size in ('1600x900','800x600'):
            root.geometry(size); root.update()
            home=page
            cv=next(w for w in home.winfo_children() if isinstance(w,tk.Canvas))
            panel=next(w for w in cv.winfo_children() if isinstance(w,ttk.Frame))
            assert abs(panel.winfo_rooty()-cv.winfo_rooty())<=2
            assert cv.yview()[0]==0
            for position in (0,1):
                cv.yview_moveto(position); root.update()
                stop=root._aimate_emergency
                assert stop.winfo_ismapped()
                assert stop.winfo_rooty()+stop.winfo_height()<=root.winfo_rooty()+root.winfo_height()
                runtime.start(); stop.invoke(); assert runtime.state==State.STOPPED
            cv.yview_moveto(0); root.update()
    finally: root.destroy()

# Each GUI case runs once in a fresh interpreter; failures propagate.
import os, subprocess
@pytest.fixture(autouse=True)
def isolate_gui(request):
    if request.node.originalname not in ('test_ui','test_scaled_control_geometry','test_top_alignment_and_stop') or os.environ.get('AIMATE_RUNTIME_GUI_CHILD')=='1': return
    env=dict(os.environ,AIMATE_RUNTIME_GUI_CHILD='1')
    result=subprocess.run([sys.executable,'-m','pytest',request.node.nodeid,'-q'],env=env,capture_output=True,text=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    request.node.obj=lambda **kwargs: None

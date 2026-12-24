import csv,json,sys,subprocess
from pathlib import Path
import pytest
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from aimate_annotator import Dataset,discover,preview,assess,App,enable_dpi_awareness

@pytest.fixture
def sample(tmp_path):
    root=tmp_path/'Datasets'/'sample'; root.mkdir(parents=True)
    (root/'metadata.json').write_text(json.dumps({'dataset':'test','ship':'Other','build':'1'}))
    with (root/'frames.csv').open('w',newline='') as f:
        w=csv.writer(f); w.writerow(['recording','image','frame_index','estimated_seconds','width','height','label'])
        for i in range(3):
            Image.new('RGB',(80,40),'blue').save(root/f'{i}.jpg'); w.writerow(['a',f'{i}.jpg',i,i/2,80,40,''])
    return root,tmp_path/'Annotations'

def test_discovery(sample): assert discover(sample[0].parent)==[sample[0]]
def test_preview(sample): assert preview(sample[0]/'0.jpg',(20,20)).size==(20,10)
def test_labels_and_recovery(sample):
    d=Dataset(*sample); d.save(0,1,['boarding','interior'],'keep'); d.position(1); d.close(); d=Dataset(*sample); assert d.get(1)==(['boarding','interior'],'keep'); assert d.position()==1; assert d.get(2)==([], 'unreviewed'); d.close()
def test_range(sample):
    d=Dataset(*sample)
    with pytest.raises(ValueError): d.save(0,3,[],'keep')
    assert d.get(0)==([], 'unreviewed'); d.close()
def test_quality(sample):
    a,h=assess(sample[0]/'0.jpg'); b,j=assess(sample[0]/'1.jpg'); assert a==b==0 and h==j

def test_export_and_protection(sample):
    root,store=sample; before={p:p.read_bytes() for p in root.iterdir()}; d=Dataset(*sample); d.save(0,0,['boarding'],'keep'); d.save(1,1,['interior'],'reject'); out=store/'export.csv'; d.export(out)
    with out.open() as f: rows=list(csv.DictReader(f))
    assert len(rows)==1 and rows[0]['ship']=='Other'
    with pytest.raises(FileExistsError): d.export(out)
    with pytest.raises(ValueError): d.export(root/'new.csv')
    d.close(); assert before=={p:p.read_bytes() for p in root.iterdir()}
    with pytest.raises(ValueError): Dataset(root,root/'annotations')
def test_path_escape(sample):
    root,store=sample; p=root/'frames.csv'; p.write_text(p.read_text().replace('0.jpg','../0.jpg'))
    with pytest.raises(ValueError): Dataset(root,store)
def run_gui(sample,case,*args):
    result=subprocess.run([sys.executable,str(Path(__file__).resolve()),case,str(sample[0]),str(sample[1]),*map(str,args)],capture_output=True,text=True,timeout=60)
    assert result.returncode==0, result.stdout+'\n'+result.stderr

def test_group_contrast(sample): run_gui(sample,'contrast')

def contrast_case(sample):
    import tkinter as tk
    from tkinter import ttk
    enable_dpi_awareness()
    root=tk.Tk(); app=None
    try:
        app=App(root,sample[0].parent.parent); root.update(); app.open_groups(); root.update()
        win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        tree=next(w for w in win.winfo_children() if isinstance(w,ttk.Treeview))
        style=ttk.Style(root); name=tree.cget('style')
        assert name=='Groups.Treeview'
        for scale in range(100,251,25):
            app.ui_scale.set(str(scale)); app.scale_ui(); root.update_idletasks()
            for state,bg,fg in [((), '#202831','#dce3e9'),(('selected',),'#176078','#ffffff')]:
                assert style.lookup(name,'background',state)==bg
                assert style.lookup(name,'foreground',state)==fg
            assert style.lookup(name,'fieldbackground')=='#202831'
            assert style.lookup(name+'.Heading','foreground')=='#ffffff'
            assert style.lookup(name+'.Heading','background')=='#303c48'
        win.destroy()
    finally:
        if app is not None: app.close()
        else: root.destroy()

def test_gui(sample): run_gui(sample,'gui')

@pytest.mark.parametrize('size',[(800,720),(1280,720),(1920,1080),(2560,1440),(3840,2160),(4096,2160),(1536,841),(3840,2104)])
def test_large_preview_layout(sample,size): run_gui(sample,'layout',*size)

@pytest.mark.parametrize('dpi',[120,144,168,192,216,240,288])
def test_scaled_navigation(sample,dpi): run_gui(sample,'scaled',dpi)

@pytest.mark.skipif(
    sys.platform != 'win32',
    reason='Native Windows maximize/restore acceptance'
)
def test_windows_maximized_navigation(sample):
    run_gui(sample,'maximized')

def gui_case(sample):
    import tkinter as tk
    enable_dpi_awareness()
    root=tk.Tk()
    app=None
    try:
        app=App(root,sample[0].parent.parent); root.update(); assert app.ds is not None; app.vars['boarding'].set(True); app.autosave(); app.move(1); root.update(); assert app.i==1 and app.ds.get(0)[0]==['boarding']
    finally:
        if app is not None:
            app.close(); app.close()
        else: root.destroy()

def layout_case(sample,size,dpi=None,maximized=False):
    import tkinter as tk
    enable_dpi_awareness()
    root=tk.Tk()
    if dpi: root.tk.call('tk','scaling',dpi/72)
    try:
        Image.new('RGB',(3840,2160),'blue').save(sample[0]/'0.jpg')
        app=App(root,sample[0].parent.parent)
        sizes = (size,(800,720),size) if not dpi else (size,)
        for index,(w,h) in enumerate(sizes):
            if maximized and index != 1:
                root.state('zoomed')
            else:
                if maximized:
                    root.state('normal')
                root.geometry(f'{w}x{h}+0+0')
            root.update()
            app.render()
            root.update()

            screen_w = root.winfo_screenwidth()
            screen_h = root.winfo_screenheight()
            ox = root.winfo_rootx()
            oy = root.winfo_rooty()
            fits_screen = (
                ox >= 0 and oy >= 0
                and ox + root.winfo_width() <= screen_w
                and oy + root.winfo_height() <= screen_h
            )

            if maximized:
                assert fits_screen, (
                    'Physical window exceeds screen',
                    root.geometry(), ox, oy
                )
                expected_state = 'normal' if index == 1 else 'zoomed'
                assert root.state() == expected_state

            if not fits_screen:
                print('Virtual layout only:', root.geometry(),
                      flush=True)
            for widget in (app.nav,app.slider,app.prev_button,app.next_button,app.status,app.sidecanvas):
                assert widget.winfo_ismapped()
                x=widget.winfo_rootx()-root.winfo_rootx(); y=widget.winfo_rooty()-root.winfo_rooty()
                assert x>=0 and y>=0 and x+widget.winfo_width()<=root.winfo_width() and y+widget.winfo_height()<=root.winfo_height(), (size,str(widget),x,y,widget.winfo_width(),widget.winfo_height())
            for widget in (app.prev_button,app.next_button,app.status,app.slider):
                assert widget.winfo_height()>=widget.winfo_reqheight()
                assert widget.winfo_width()>=min(widget.winfo_reqwidth(),100)
                x=widget.winfo_rootx()+widget.winfo_width()//2; y=widget.winfo_rooty()+widget.winfo_height()//2
                if fits_screen:
                    actual = root.winfo_containing(x,y)
                    assert actual == widget, {
                        'requested_size': size,
                        'simulated_dpi': dpi,
                        'expected_widget': str(widget),
                        'actual_widget': str(actual),
                        'widget_class': widget.winfo_class(),
                        'hit_coordinates': (x,y),
                        'screen_size': (
                            root.winfo_screenwidth(),
                            root.winfo_screenheight()
                        ),
                        'window_geometry': root.geometry(),
                        'window_origin': (
                            root.winfo_rootx(),
                            root.winfo_rooty()
                        ),
                        'window_size': (
                            root.winfo_width(),
                            root.winfo_height()
                        ),
                        'tk_scaling': root.tk.call('tk','scaling'),
                        'window_state': root.state()
                    }
            app.next_button.invoke(); root.update(); assert app.i==1
            app.prev_button.invoke(); root.update(); assert app.i==0
            app.slider.set(2); root.update(); assert app.i==1
            app.prev_button.invoke(); root.update(); assert app.i==0
            assert app.photo.width()<=app.canvas.winfo_width()
            assert app.photo.height()<=app.canvas.winfo_height()
            assert abs(app.photo.width()-app.photo.height()*16/9)<=2
    finally:
        if 'app' in locals(): app.close()
        else: root.destroy()

def test_taxonomy_and_custom(sample):
    from aimate_annotator import taxonomy,add_label
    p=sample[1].parent/'Config'/'annotation-labels.json'
    assert len(sum(taxonomy(p).values(),[]))==24
    add_label(p,'Custom','medical_bay')
    ids=sum(taxonomy(p).values(),[]); assert len(ids)==25
    with pytest.raises(ValueError): add_label(p,'Custom','medical_bay')
    d=Dataset(*sample,labels=ids); d.save(0,0,['medical_bay','hangar'],'keep'); assert d.get(0)==(['hangar','medical_bay'],'keep'); d.close()

def test_legacy_database(sample):
    import sqlite3,hashlib
    root,store=sample; store.mkdir(); key=hashlib.sha256((root/'frames.csv').read_bytes()+b'\0'+(root/'metadata.json').read_bytes()).hexdigest()
    with sqlite3.connect(store/(key+'.sqlite3')) as db:
        db.executescript('CREATE TABLE annotations (idx INTEGER PRIMARY KEY, labels TEXT NOT NULL, quality TEXT NOT NULL); CREATE TABLE session (id INTEGER PRIMARY KEY CHECK(id=1), idx INTEGER NOT NULL);')
        db.execute('INSERT INTO annotations VALUES (0,?,?)',(json.dumps(['lower_turret']),'keep')); db.execute('INSERT INTO session VALUES (1,2)')
    d=Dataset(*sample); assert d.get(0)==(['lower_turret'],'keep'); assert d.position()==2; d.save(1,1,['hangar'],'keep'); assert d.get(0)==(['lower_turret'],'keep'); d.close()

def test_progress_and_navigation(sample):
    d=Dataset(*sample); d.save(0,0,['hangar'],'keep'); d.save(1,1,[],'reject'); assert d.counts()==(2,1); assert d.matches('hangar')==[0]; assert d.next_unlabeled(0)==2; d.save(2,2,['interior'],'keep'); assert d.next_unlabeled(2) is None; d.close()

def test_invalid_taxonomy(sample):
    from aimate_annotator import taxonomy
    p=sample[0].parent/'bad.json'; p.write_text('{"General":["other"]}')
    with pytest.raises(ValueError): taxonomy(p)

if __name__=='__main__':
    case=sys.argv[1]; sample=(Path(sys.argv[2]),Path(sys.argv[3]))
    if case=='contrast': contrast_case(sample)
    elif case=='gui': gui_case(sample)
    elif case=='scaled': layout_case(sample,(3840,2104),int(sys.argv[4]))
    elif case=='maximized': layout_case(sample,(1280,720),maximized=True)
    elif case=='layout': layout_case(sample,tuple(map(int,sys.argv[4:])))
    else: raise ValueError('Unknown GUI case')

def test_classification_groups(sample):
    d=Dataset(*sample)
    try:
        before=d.classification_groups()
        assert sum(b-a+1 for a,b,k in before)==len(d.rows)
        d.save(0,1,['hangar'],'keep')
        groups=d.classification_groups()
        assert groups[0][2][1:]==(('hangar',),'keep')
        assert all(d.rows[i]['recording']==k[0] for a,b,k in groups for i in range(a,b+1))
        d.save(1,1,['interior'],'keep')
        assert d.classification_groups()[0][:2]==(0,0)
    finally:d.close()

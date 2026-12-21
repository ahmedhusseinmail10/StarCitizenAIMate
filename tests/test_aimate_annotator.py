import csv,json,sys
from pathlib import Path
import pytest
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from aimate_annotator import Dataset,discover,preview,assess,App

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
def test_gui(sample):
    import tkinter as tk
    try: root=tk.Tk()
    except tk.TclError: pytest.skip('No display')
    app=App(root,sample[0].parent.parent); root.update(); assert app.ds is not None; app.vars['boarding'].set(True); app.autosave(); app.move(1); root.update(); assert app.i==1 and app.ds.get(0)[0]==['boarding']; app.close()

@pytest.mark.parametrize('size',[(800,720),(1280,720),(1920,1080),(2560,1440),(3840,2160),(4096,2160)])
def test_large_preview_layout(sample,size):
    import tkinter as tk
    root=tk.Tk()
    try:
        Image.new('RGB',(3840,2160),'blue').save(sample[0]/'0.jpg')
        app=App(root,sample[0].parent.parent)
        for w,h in (size,(800,720),size):
            root.geometry(f'{w}x{h}'); root.update(); app.render(); root.update()
            for widget in (app.nav,app.slider,app.panel,*app.panel.winfo_children()):
                assert widget.winfo_ismapped()
                x=widget.winfo_rootx()-root.winfo_rootx(); y=widget.winfo_rooty()-root.winfo_rooty()
                assert x>=0 and y>=0 and x+widget.winfo_width()<=root.winfo_width() and y+widget.winfo_height()<=root.winfo_height(), (size,str(widget),x,y,widget.winfo_width(),widget.winfo_height())
            assert app.photo.width()<=app.canvas.winfo_width()
            assert app.photo.height()<=app.canvas.winfo_height()
            assert abs(app.photo.width()-app.photo.height()*16/9)<=2
    finally:
        if 'app' in locals(): app.close()
        else: root.destroy()

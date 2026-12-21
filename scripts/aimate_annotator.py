"""Offline dataset annotation; source dataset is read-only."""
import argparse, csv, hashlib, json, math, sqlite3
from pathlib import Path
import cv2
from PIL import Image, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

LABELS = ('boarding','interior','door','elevator','lower_turret','upper_turret','turret_access','turret_seat','turret_hud','firing','exiting_turret','other')

def discover(root):
    return sorted(p.parent for p in Path(root).rglob('frames.csv') if (p.parent/'metadata.json').is_file())

class Dataset:
    def __init__(self, root, storage):
        self.root = Path(root).resolve(); storage = Path(storage).resolve()
        if storage == self.root or self.root in storage.parents:
            raise ValueError('Annotation storage must be outside source dataset')
        manifest = self.root/'frames.csv'; meta = self.root/'metadata.json'
        self.meta = json.loads(meta.read_text(encoding='utf-8-sig'))
        self.key = hashlib.sha256(manifest.read_bytes()+b'\0'+meta.read_bytes()).hexdigest()
        with manifest.open(encoding='utf-8-sig',newline='') as f: self.rows = list(csv.DictReader(f))
        if not self.rows: raise ValueError('Empty manifest')
        seen = set()
        for r in self.rows:
            p = self.path(r)
            if p in seen or not p.is_file(): raise ValueError('Duplicate or missing image: '+str(p))
            seen.add(p)
            if min(int(r['width']),int(r['height'])) <= 0 or not math.isfinite(float(r['estimated_seconds'])): raise ValueError('Invalid frame metadata')
        storage.mkdir(parents=True,exist_ok=True)
        self.db = sqlite3.connect(storage/(self.key+'.sqlite3'))
        self.db.executescript('CREATE TABLE IF NOT EXISTS annotations (idx INTEGER PRIMARY KEY, labels TEXT NOT NULL, quality TEXT NOT NULL); CREATE TABLE IF NOT EXISTS session (id INTEGER PRIMARY KEY CHECK(id=1), idx INTEGER NOT NULL);')
    def path(self,r):
        p = (self.root/r['image']).resolve()
        if self.root not in p.parents: raise ValueError('Image outside dataset')
        return p
    def get(self,i):
        row=self.db.execute('SELECT labels,quality FROM annotations WHERE idx=?',(i,)).fetchone()
        return (json.loads(row[0]),row[1]) if row else ([], 'unreviewed')
    def save(self,start,end,labels,quality):
        if not 0<=start<=end<len(self.rows): raise ValueError('Invalid range')
        if quality not in ('unreviewed','keep','reject','duplicate','blurry'): raise ValueError('Invalid quality')
        if not set(labels)<=set(LABELS): raise ValueError('Invalid labels')
        with self.db:
            self.db.executemany('INSERT OR REPLACE INTO annotations VALUES (?,?,?)',((i,json.dumps(sorted(set(labels))),quality) for i in range(start,end+1)))
    def position(self,i=None):
        if i is not None:
            if not 0<=i<len(self.rows): raise ValueError('Invalid position')
            with self.db: self.db.execute('INSERT OR REPLACE INTO session VALUES (1,?)',(i,))
        r=self.db.execute('SELECT idx FROM session WHERE id=1').fetchone()
        return r[0] if r else 0
    def export(self,path):
        path=Path(path).resolve()
        if self.root==path or self.root in path.parents: raise ValueError('Export must be outside dataset')
        with path.open('x',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=['dataset_key','dataset','ship','build','recording','image','frame_index','estimated_seconds','width','height','labels','quality']); w.writeheader()
            for i,r in enumerate(self.rows):
                labels,q=self.get(i)
                if q=='keep' and labels:
                    w.writerow(dict({k:r[k] for k in ('recording','image','frame_index','estimated_seconds','width','height')},dataset_key=self.key,dataset=self.meta.get('dataset',''),ship=self.meta.get('ship',''),build=self.meta.get('build',''),labels=json.dumps(labels),quality=q))
    def close(self): self.db.close()

def preview(path,size):
    with Image.open(path) as im:
        im=im.convert('RGB'); im.thumbnail(size); return im

def assess(path):
    im=cv2.imread(str(path),cv2.IMREAD_GRAYSCALE)
    if im is None: raise ValueError('Unreadable image')
    small=cv2.resize(im,(320,180),interpolation=cv2.INTER_AREA)
    tiny=cv2.resize(im,(9,8),interpolation=cv2.INTER_AREA)
    bits=(tiny[:,1:]>tiny[:,:-1]).flatten()
    h=sum(int(b)<<i for i,b in enumerate(bits))
    return float(cv2.Laplacian(small,cv2.CV_64F).var()),h

class App:
    def __init__(self,root,workspace):
        self.root=root; self.workspace=Path(workspace); self.ds=None; self.i=0; self.loading=False
        root.title('StarCitizen AIMate | Dataset Annotator 001'); root.geometry('1200x780'); root.minsize(800, 720); root.configure(bg='#101419')
        style=ttk.Style(root); style.theme_use('clam'); style.configure('.',background='#202831',foreground='#dce3e9',fieldbackground='#303c48'); style.configure('TButton',foreground='#45d9ee'); style.map('TCheckbutton',background=[('active','#303c48')]); style.configure('TCombobox',selectbackground='#303c48',selectforeground='#ffffff')
        top=ttk.Frame(root); top.pack(fill='x'); ttk.Button(top,text='Open dataset',command=self.open).pack(side='left'); self.choice=ttk.Combobox(top,state='readonly',width=65,values=[str(p) for p in discover(self.workspace/'Datasets')]); self.choice.pack(side='left',fill='x',expand=True); self.choice.bind('<<ComboboxSelected>>',lambda e:self.load(self.choice.get())); ttk.Button(top,text='Export reviewed',command=self.export).pack(side='right')
        body=ttk.Frame(root); self.body=body; body.grid_columnconfigure(0,weight=1); body.grid_rowconfigure(0,weight=1); self.canvas=tk.Canvas(body,bg='#080b10',width=1,height=1,highlightthickness=0); self.canvas.grid(row=0,column=0,sticky='nsew'); self.canvas.bind('<Configure>',lambda e:self.schedule_render()); self.pending_render=None
        panel=ttk.Frame(body,padding=10); self.panel=panel; panel.grid(row=0,column=1,sticky='ns'); ttk.Label(panel,text='GAMEPLAY LABELS',foreground='#45d9ee').pack(anchor='w'); self.vars={l:tk.BooleanVar() for l in LABELS}
        for l,v in self.vars.items(): ttk.Checkbutton(panel,text=l.replace('_',' '),variable=v,command=self.autosave).pack(anchor='w')
        self.quality=tk.StringVar(value='unreviewed'); q=ttk.Combobox(panel,textvariable=self.quality,values=['unreviewed','keep','reject','duplicate','blurry'],state='readonly'); q.pack(fill='x'); q.bind('<<ComboboxSelected>>',lambda e:self.autosave()); ttk.Button(panel,text='Assess current frame',command=self.quality_check).pack(fill='x'); self.metrics=ttk.Label(panel,text='',wraplength=210); self.metrics.pack(fill='x')
        ttk.Label(panel,text='Range (1-based, inclusive)').pack(anchor='w'); self.start=ttk.Entry(panel); self.end=ttk.Entry(panel); self.start.pack(fill='x'); self.end.pack(fill='x'); ttk.Button(panel,text='Apply current labels + quality',command=self.batch).pack(fill='x')
        nav=ttk.Frame(root); self.nav=nav; nav.pack(side='bottom',fill='x'); ttk.Button(nav,text='Previous',command=lambda:self.move(-1)).pack(side='left'); ttk.Button(nav,text='Next',command=lambda:self.move(1)).pack(side='left'); self.status=ttk.Label(nav,text='Choose a dataset'); self.status.pack(side='left',fill='x',expand=True); self.slider=tk.Scale(root,from_=1,to=1,orient='horizontal',showvalue=False,bg='#202831',fg='#45d9ee',highlightthickness=0,command=self.seek); self.slider.pack(side='bottom',fill='x',before=nav); body.pack(fill='both',expand=True); root.bind('<Alt-Left>',lambda e:self.move(-1)); root.bind('<Alt-Right>',lambda e:self.move(1)); root.protocol('WM_DELETE_WINDOW',self.close)
        if len(self.choice['values'])==1: self.load(self.choice['values'][0])
    def guard(self,fn):
        try: return fn()
        except Exception as e: messagebox.showerror('AIMate',str(e),parent=self.root)
    def open(self):
        p=filedialog.askdirectory(parent=self.root,initialdir=self.workspace/'Datasets');
        if p: self.load(p)
    def load(self,p):
        def work():
            new=Dataset(p,self.workspace/'Annotations');
            if self.ds: self.ds.close()
            self.ds=new; self.choice.set(str(p)); self.slider.configure(to=len(new.rows)); self.show(new.position())
        self.guard(work)
    def schedule_render(self):
        if self.pending_render is not None: self.root.after_cancel(self.pending_render)
        self.pending_render=self.root.after_idle(self.render)
    def render(self):
        if self.pending_render is not None:
            self.root.after_cancel(self.pending_render); self.pending_render=None
        if not self.ds: return
        w,h=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())
        self.canvas.delete('all')
        try:
            im=preview(self.ds.path(self.ds.rows[self.i]),(w,h)); self.photo=ImageTk.PhotoImage(im)
            self.canvas.create_image(w//2,h//2,image=self.photo,anchor='center')
        except Exception as e: self.canvas.create_text(w//2,h//2,text=str(e),fill='white',width=w)
    def show(self,i):
        if not self.ds: return
        self.loading=True
        try:
            self.i=max(0,min(i,len(self.ds.rows)-1)); labels,q=self.ds.get(self.i)
            for l,v in self.vars.items(): v.set(l in labels)
            self.quality.set(q); self.ds.position(self.i); self.slider.set(self.i+1); r=self.ds.rows[self.i]; self.status.configure(text=f'{self.i+1}/{len(self.ds.rows)} | {r["recording"]} | {r["estimated_seconds"]}s | {r["width"]}×{r["height"]}'); self.metrics.configure(text=''); self.render()
        finally: self.loading=False
    def seek(self,v):
        if not self.loading and self.ds and int(float(v))-1!=self.i: self.guard(lambda:self.show(int(float(v))-1))
    def move(self,d): self.guard(lambda:self.show(self.i+d))
    def selected(self): return [l for l,v in self.vars.items() if v.get()]
    def autosave(self):
        if self.ds and not self.loading: self.guard(lambda:self.ds.save(self.i,self.i,self.selected(),self.quality.get()))
    def batch(self):
        if not self.ds: return
        def work():
            a,b=int(self.start.get())-1,int(self.end.get())-1
            if not 0<=a<=b<len(self.ds.rows): raise ValueError('Invalid range')
            if messagebox.askyesno('Replace annotations',f'Replace labels and quality for {b-a+1} frames?',parent=self.root): self.ds.save(a,b,self.selected(),self.quality.get()); self.show(self.i)
        self.guard(work)
    def quality_check(self):
        if not self.ds:return
        def work():
            score,h=assess(self.ds.path(self.ds.rows[self.i])); distances=[]
            for j in (self.i-1,self.i+1):
                if 0<=j<len(self.ds.rows) and self.ds.rows[j]['recording']==self.ds.rows[self.i]['recording']:
                    _,other=assess(self.ds.path(self.ds.rows[j])); distances.append((h^other).bit_count())
            self.metrics.configure(text=f'Sharpness: {score:.1f}\nAdjacent hash distance: {min(distances) if distances else "N/A"}\nReview manually; low distance suggests similarity.')
        self.guard(work)
    def export(self):
        if not self.ds:return
        p=filedialog.asksaveasfilename(parent=self.root,defaultextension='.csv',filetypes=[('CSV','*.csv')]);
        if p: self.guard(lambda:self.ds.export(p))
    def close(self):
        if self.pending_render is not None: self.root.after_cancel(self.pending_render)
        if self.ds:self.ds.close()
        self.root.destroy()

def main():
    p=argparse.ArgumentParser(); p.add_argument('--workspace',type=Path,required=True); args=p.parse_args(); root=tk.Tk(); App(root,args.workspace); root.mainloop()
if __name__=='__main__': main()

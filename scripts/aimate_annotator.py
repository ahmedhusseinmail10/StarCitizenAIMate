"""Offline dataset annotation; source dataset is read-only."""
import argparse, csv, hashlib, json, math, sqlite3, re, os, tempfile
from pathlib import Path
import cv2
from PIL import Image, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

LABELS = ('boarding','interior','door','elevator','lower_turret','upper_turret','turret_access','turret_seat','turret_hud','firing','exiting_turret','other')

GROUPS = {'Environment and ship': ['hangar','ship_exterior','ship_entrance','interior','corridor'], 'Navigation and interaction': ['approaching_ship','boarding','walking','door','elevator','stairs','ladder','interaction_prompt'], 'Turret identification': ['lower_turret','upper_turret','turret_access','turret_seat'], 'Turret activity': ['entering_turret','turret_hud','turret_idle','turret_aiming','firing','exiting_turret'], 'General': ['other']}

def taxonomy(path):
    groups=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else GROUPS
    if not isinstance(groups,dict) or not groups: raise ValueError('Invalid taxonomy groups')
    ids=[]
    for group, labels in groups.items():
        if not group.strip() or not isinstance(labels,list): raise ValueError('Invalid group')
        for label in labels:
            if not isinstance(label,str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}',label) or label in ids: raise ValueError('Invalid or duplicate label ID')
            ids.append(label)
    if not set(sum(GROUPS.values(),[])) <= set(ids): raise ValueError('Approved labels cannot be removed')
    return groups

def add_label(path,group,label):
    groups={k:list(v) for k,v in taxonomy(path).items()}
    if not group.strip() or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}',label) or label in sum(groups.values(),[]): raise ValueError('Invalid or duplicate label')
    groups.setdefault(group,[]).append(label)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(groups,f,indent=2)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def discover(root):
    return sorted(p.parent for p in Path(root).rglob('frames.csv') if (p.parent/'metadata.json').is_file())

class Dataset:
    def __init__(self, root, storage, labels=None):
        self.labels=set(labels if labels is not None else sum(GROUPS.values(),[]))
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
        if not set(labels)<=self.labels: raise ValueError('Invalid labels')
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
    def classification_groups(self):
        result=[]
        for i,row in enumerate(self.rows):
            labels,quality=self.get(i)
            key=(row['recording'],tuple(sorted(labels)),quality)
            if result and result[-1][2]==key:
                result[-1]=(result[-1][0],i,key)
            else: result.append((i,i,key))
        return result
    def counts(self):
        reviewed=0; labeled=0
        for i in range(len(self.rows)):
            labels,q=self.get(i)
            reviewed+=q!='unreviewed'; labeled+=bool(labels)
        return reviewed,labeled
    def matches(self,label):
        return [i for i in range(len(self.rows)) if label in self.get(i)[0]]
    def next_unlabeled(self,i):
        return next((j for j in list(range(i+1,len(self.rows)))+list(range(i+1)) if not self.get(j)[0] and self.get(j)[1] not in ('reject','duplicate','blurry')),None)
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
        self.taxpath=self.workspace/'Config'/'annotation-labels.json'; self.groups=taxonomy(self.taxpath); root.title('StarCitizen AIMate | Dataset Annotator 003'); root.geometry('1200x780'); root.minsize(800, 720); root.configure(bg='#101419')
        style=ttk.Style(root); style.theme_use('clam'); style.configure('.',background='#202831',foreground='#dce3e9',fieldbackground='#303c48'); style.configure('TButton',foreground='#45d9ee'); style.map('TCheckbutton',background=[('active','#303c48')]); style.configure('TCombobox',selectbackground='#303c48',selectforeground='#ffffff'); style.map('TCombobox',fieldbackground=[('readonly','#303c48')],foreground=[('readonly','#ffffff')]); root.option_add('*TCombobox*Listbox.background','#303c48'); root.option_add('*TCombobox*Listbox.foreground','#ffffff')
        from tkinter import font
        from aimate_boarding_runtime import load_scale,save_scale
        self.ui_path=self.workspace/'Config'/'annotator-ui.json'
        self.ui_font=font.Font(root=root,family='Segoe UI',size=12)
        self.ui_scale=tk.StringVar(master=root,value=str(load_scale(self.ui_path)))
        self.review=tk.BooleanVar(master=root,value=False)
        self.indicators=[]
        def scale_ui(event=None):
            value=int(self.ui_scale.get()); self.ui_font.configure(size=-round(16*value/100))
            px=max(20,self.ui_font.metrics('linespace'))
            style.configure('.',font=self.ui_font)
            style.configure('TEntry',padding=px//5)
            style.configure('TCombobox',arrowsize=px,padding=px//5)
            style.configure('TCheckbutton',indicatorsize=px,padding=px//8)
            style.configure('Vertical.TScrollbar',arrowsize=px,width=px,background='#526574',troughcolor='#202831')
            style.configure('Groups.Treeview',rowheight=px+8,font=self.ui_font,background='#202831',fieldbackground='#202831',foreground='#dce3e9')
            style.map('Groups.Treeview',background=[('selected','#176078')],foreground=[('selected','#ffffff')])
            style.configure('Groups.Treeview.Heading',background='#303c48',foreground='#ffffff',font=self.ui_font)
            style.map('Groups.Treeview.Heading',background=[('active','#405565')],foreground=[('active','#ffffff')])
            style.map('Vertical.TScrollbar',background=[('active','#718899'),('pressed','#45d9ee')])
            root.option_add('*TCombobox*Listbox.font',self.ui_font)
            if event is not None: self.guard(lambda:save_scale(self.ui_path,value))
        self.scale_ui=scale_ui
        root.grid_columnconfigure(0,weight=1); root.grid_rowconfigure(1,weight=1)
        top=ttk.Frame(root); top.grid(row=0,column=0,sticky='ew'); ttk.Button(top,text='Open dataset',command=self.open).pack(side='left'); self.choice=ttk.Combobox(top,state='readonly',width=65,values=[str(p) for p in discover(self.workspace/'Datasets')]); self.choice.pack(side='left',fill='x',expand=True); self.choice.bind('<<ComboboxSelected>>',lambda e:self.load(self.choice.get())); ttk.Button(top,text='Export reviewed',command=self.export).pack(side='right')
        ttk.Button(top,text='Groups',command=self.open_groups).pack(side='right')
        scale_choice=ttk.Combobox(top,textvariable=self.ui_scale,values=list(range(100,251,25)),state='readonly',width=4)
        scale_choice.pack(side='right'); scale_choice.bind('<<ComboboxSelected>>',scale_ui)
        body=ttk.Frame(root); self.body=body; body.grid_columnconfigure(0,weight=1); body.grid_rowconfigure(0,weight=1); self.canvas=tk.Canvas(body,bg='#080b10',width=1,height=1,highlightthickness=0); self.canvas.grid(row=0,column=0,sticky='nsew'); self.canvas.bind('<Configure>',lambda e:self.schedule_render()); self.pending_render=None; self.closing=False; self.photo=None
        side=ttk.Frame(body); side.grid(row=0,column=1,sticky='ns'); side.grid_rowconfigure(0,weight=1); side.grid_columnconfigure(0,weight=1)
        self.sidecanvas=tk.Canvas(side,bg='#202831',highlightthickness=0,width=1,height=1); self.sidecanvas.grid(row=0,column=0,sticky='nsew'); side_scroll=ttk.Scrollbar(side,orient='vertical',command=self.sidecanvas.yview); side_scroll.grid(row=0,column=1,sticky='ns'); self.sidecanvas.configure(yscrollcommand=side_scroll.set)
        panel=ttk.Frame(self.sidecanvas,padding=6); self.panel=panel; panel_id=self.sidecanvas.create_window((0,0),window=panel,anchor='nw')
        def fit_panel(event=None):
            self.sidecanvas.configure(scrollregion=self.sidecanvas.bbox('all'))
            if int(self.sidecanvas.cget('width')) != panel.winfo_reqwidth(): self.sidecanvas.configure(width=panel.winfo_reqwidth())
        panel.bind('<Configure>',fit_panel); self.sidecanvas.bind('<Configure>',lambda e:self.sidecanvas.itemconfigure(panel_id,height=max(e.height,panel.winfo_reqheight())));  ttk.Label(panel,text='GAMEPLAY LABELS',foreground='#45d9ee').pack(anchor='w')
        ttk.Button(panel,text='Add custom label',command=self.add_custom).pack(fill='x')
        self.labelbox=ttk.Frame(panel); self.labelbox.pack(fill='both',expand=True)
        self.labelcanvas=tk.Canvas(self.labelbox,width=max(220,int(root.winfo_fpixels("2.3i"))),height=max(100,int(root.winfo_fpixels("1.05i"))),bg='#202831',highlightthickness=0); self.labelcanvas.pack(side='left',fill='both',expand=True)
        scroll=ttk.Scrollbar(self.labelbox,orient='vertical',command=self.labelcanvas.yview); scroll.pack(side='right',fill='y'); self.labelcanvas.configure(yscrollcommand=scroll.set)
        self.labelinner=ttk.Frame(self.labelcanvas); self.labelcanvas.create_window((0,0),window=self.labelinner,anchor='nw'); self.labelinner.bind('<Configure>',lambda e:self.labelcanvas.configure(scrollregion=self.labelcanvas.bbox('all')))
        self.vars={}; self.rebuild_labels()
        self.quality=tk.StringVar(value='unreviewed'); q=ttk.Combobox(panel,textvariable=self.quality,values=['unreviewed','keep','reject','duplicate','blurry'],state='readonly'); q.pack(fill='x'); q.bind('<<ComboboxSelected>>',lambda e:self.autosave()); ttk.Button(panel,text='Assess current frame',command=self.quality_check).pack(fill='x'); self.metrics=ttk.Label(panel,text='',wraplength=210); self.metrics.pack(fill='x')
        ttk.Label(panel,text='Range (1-based, inclusive)').pack(anchor='w'); self.start=ttk.Entry(panel); self.end=ttk.Entry(panel); self.start.pack(fill='x'); self.end.pack(fill='x'); ttk.Button(panel,text='Apply current labels + quality',command=self.batch).pack(fill='x')
        self.progress=ttk.Label(panel,text=''); self.progress.pack(fill='x'); ttk.Button(panel,text='Next unlabeled',command=self.jump_unlabeled).pack(fill='x'); self.filter=ttk.Combobox(panel,state='readonly',values=list(self.vars)); self.filter.pack(fill='x'); ttk.Button(panel,text='Next matching label',command=self.jump_match).pack(fill='x')
        nav=ttk.Frame(root); self.nav=nav; nav.grid(row=2,column=0,sticky='ew'); self.prev_button=ttk.Button(nav,text='Previous',command=lambda:self.move(-1)); self.prev_button.grid(row=0,column=0,sticky='ew',padx=4,pady=4); self.next_button=ttk.Button(nav,text='Next',command=lambda:self.move(1)); self.next_button.grid(row=0,column=1,sticky='ew',padx=4,pady=4); self.status=ttk.Label(nav,text='Choose a dataset'); self.status.grid(row=1,column=0,columnspan=2,sticky='ew',padx=4,pady=4); nav.columnconfigure(0,weight=1); nav.columnconfigure(1,weight=1); self.slider=tk.Scale(root,from_=1,to=1,orient='horizontal',showvalue=False,bg='#202831',fg='#45d9ee',highlightthickness=0,command=self.seek); self.slider.grid(row=3,column=0,sticky='ew',padx=8,pady=(4,24)); body.grid(row=1,column=0,sticky='nsew'); root.bind('<Alt-Left>',lambda e:self.move(-1)); root.bind('<Alt-Right>',lambda e:self.move(1)); root.protocol('WM_DELETE_WINDOW',self.close)
        ttk.Checkbutton(panel,text='Review / bulk edit mode',variable=self.review).pack(fill='x')
        self.start.configure(font=self.ui_font,width=8); self.end.configure(font=self.ui_font,width=8)
        scale_ui()
        if len(self.choice['values'])==1: self.load(self.choice['values'][0])
    def open_groups(self):
        if not self.ds:return
        win=tk.Toplevel(self.root); win.title('Classification groups'); win.geometry('1000x600')
        tree=ttk.Treeview(win,style='Groups.Treeview',columns=('range','recording','quality','labels'),show='headings')
        for col,width in [('range',120),('recording',180),('quality',120),('labels',450)]:
            tree.heading(col,text=col.title()); tree.column(col,width=width)
        scroll=ttk.Scrollbar(win,command=tree.yview); scroll.pack(side='right',fill='y'); tree.configure(yscrollcommand=scroll.set); tree.pack(fill='both',expand=True)
        groups=self.ds.classification_groups(); dataset=self.ds
        for i,(a,b,(rec,labels,q)) in enumerate(groups): tree.insert('', 'end',iid=str(i),values=(f'{a+1}–{b+1}',rec,q,', '.join(labels)))
        def choose(event=None):
            if self.ds is not dataset or not tree.selection():return
            a,b,_=groups[int(tree.selection()[0])]; self.review.set(True); self.show(a)
            for field,value in ((self.start,a+1),(self.end,b+1)):
                field.delete(0,'end'); field.insert(0,str(value))
            win.destroy()
        tree.bind('<Double-1>',choose); ttk.Button(win,text='Load selected group',command=choose).pack(fill='x')
    def rebuild_labels(self):
        for child in self.labelinner.winfo_children(): child.destroy()
        self.vars={}
        for group,labels in self.groups.items():
            ttk.Label(self.labelinner,text=group,foreground='#45d9ee').pack(anchor='w')
            for label in labels:
                v=tk.BooleanVar(master=self.root); self.vars[label]=v
                ttk.Checkbutton(self.labelinner,text=label.replace('_',' '),variable=v,command=self.autosave).pack(anchor='w')
    def add_custom(self):
        group=simpledialog.askstring('Label group','Category:',parent=self.root)
        if not group:return
        label=simpledialog.askstring('Label ID','Name (letters, numbers, spaces):',parent=self.root)
        if not label:return
        def work():
            add_label(self.taxpath,group,label.strip().lower().replace(' ','_')); self.groups=taxonomy(self.taxpath)
            if self.ds:
                missing=self.ds.labels-set(sum(self.groups.values(),[]))
                if missing:self.groups.setdefault('Recovered labels',[]).extend(sorted(missing))
            self.rebuild_labels(); self.filter.configure(values=list(self.vars))
            if self.ds:self.ds.labels.update(self.vars); self.show(self.i)
        self.guard(work)
    def update_progress(self):
        reviewed,labeled=self.ds.counts(); self.progress.configure(text=f'Reviewed {reviewed}/{len(self.ds.rows)} | Labeled {labeled}')
    def jump_unlabeled(self):
        if self.ds:
            i=self.ds.next_unlabeled(self.i)
            if i is not None:self.show(i)
            else:messagebox.showinfo('AIMate','No unlabeled eligible frames',parent=self.root)
    def jump_match(self):
        if self.ds:
            matches=self.ds.matches(self.filter.get())
            if matches:self.show(next((i for i in matches if i>self.i),matches[0]))
            else:messagebox.showinfo('AIMate','No matching frames',parent=self.root)
    def guard(self,fn):
        try: return fn()
        except Exception as e: messagebox.showerror('AIMate',str(e),parent=self.root)
    def open(self):
        p=filedialog.askdirectory(parent=self.root,initialdir=self.workspace/'Datasets');
        if p: self.load(p)
    def load(self,p):
        def work():
            new=Dataset(p,self.workspace/'Annotations',self.vars);
            # Preserve any previously stored IDs even if configuration was edited.
            stored={l for (raw,) in new.db.execute('SELECT labels FROM annotations') for l in json.loads(raw)}
            missing=stored-set(self.vars)
            if missing:
                self.groups.setdefault('Recovered labels',[]).extend(sorted(missing)); self.rebuild_labels(); self.filter.configure(values=list(self.vars)); new.labels.update(missing)
            if self.ds: self.ds.close()
            self.ds=new; self.choice.set(str(p)); self.slider.configure(to=len(new.rows)); self.show(new.position())
        self.guard(work)
    def schedule_render(self):
        if self.closing: return
        if self.pending_render is not None: self.root.after_cancel(self.pending_render)
        self.pending_render=self.root.after_idle(self.render)
    def render(self):
        if self.closing: return
        if self.pending_render is not None:
            self.root.after_cancel(self.pending_render); self.pending_render=None
        if not self.ds: return
        w,h=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())
        self.canvas.delete('all')
        try:
            im=preview(self.ds.path(self.ds.rows[self.i]),(w,h)); self.photo=ImageTk.PhotoImage(im, master=self.root)
            self.canvas.create_image(w//2,h//2,image=self.photo,anchor='center')
        except Exception as e: self.canvas.create_text(w//2,h//2,text=str(e),fill='white',width=w)
    def show(self,i):
        if not self.ds: return
        self.loading=True
        try:
            self.i=max(0,min(i,len(self.ds.rows)-1)); labels,q=self.ds.get(self.i)
            for l,v in self.vars.items(): v.set(l in labels)
            self.quality.set(q); self.ds.position(self.i); self.slider.set(self.i+1); r=self.ds.rows[self.i]; self.status.configure(text=f'{self.i+1}/{len(self.ds.rows)} | {r["recording"]} | {r["estimated_seconds"]}s | {r["width"]}×{r["height"]}'); self.metrics.configure(text=''); self.update_progress(); self.render()
        finally: self.loading=False
    def seek(self,v):
        if not self.loading and self.ds and int(float(v))-1!=self.i: self.guard(lambda:self.show(int(float(v))-1))
    def move(self,d): self.guard(lambda:self.show(self.i+d))
    def selected(self): return [l for l,v in self.vars.items() if v.get()]
    def autosave(self):
        if self.ds and not self.loading and not self.review.get(): self.guard(lambda:(self.ds.save(self.i,self.i,self.selected(),self.quality.get()),self.update_progress()))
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
        if self.closing: return
        self.closing=True
        try:
            if self.pending_render is not None:
                self.root.after_cancel(self.pending_render)
                self.pending_render=None
            self.canvas.delete('all')
            self.photo=None
        finally:
            try:
                if self.ds: self.ds.close()
            finally:
                self.ds=None
                self.root.destroy()

def enable_dpi_awareness():
    import sys
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()

def main():
    enable_dpi_awareness()
    p=argparse.ArgumentParser(); p.add_argument('--workspace',type=Path,required=True); args=p.parse_args(); root=tk.Tk(); App(root,args.workspace); root.mainloop()
if __name__=='__main__': main()

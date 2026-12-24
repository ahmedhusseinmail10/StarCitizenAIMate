"""Offline, read-only video recognition utility."""
import argparse
import os
import gc
import csv
import json
import math
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font
import cv2
import numpy as np
import psutil
from PIL import Image, ImageOps, ImageTk

LABELS = ('hangar','ship_exterior','approaching_ship','ship_entrance','interaction_prompt','elevator','boarding','interior')

def preprocess(rgb):
    image = ImageOps.pad(Image.fromarray(rgb), (320,320), method=Image.Resampling.BILINEAR, color=(0,0,0))
    a = np.asarray(image, dtype=np.float32)/255
    a = (a-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)
    return np.ascontiguousarray(a.transpose(2,0,1)[None])

def scores(logits):
    a=np.asarray(logits)
    if a.shape != (1,8) or not np.isfinite(a).all():
        raise ValueError('Invalid model output')
    return 1/(1+np.exp(-np.clip(a[0],-80,80)))

def session_for(path, threads):
    import onnxruntime as ort
    o=ort.SessionOptions(); o.intra_op_num_threads=threads; o.inter_op_num_threads=1
    o.add_session_config_entry('session.intra_op.allow_spinning','0')
    s=ort.InferenceSession(str(path),sess_options=o,providers=['CPUExecutionProvider'])
    if s.get_inputs()[0].shape != [1,3,320,320] or len(s.get_inputs())!=1 or len(s.get_outputs())!=1:
        raise ValueError('Expected one fixed 320x320 RGB input and one output')
    scores(s.run(None,{s.get_inputs()[0].name:np.zeros((1,3,320,320),np.float32)})[0])
    return s

def load_preferences(path):
    defaults = dict(fps='2', threads='1', scale='175', threshold=.5)
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
        for key, allowed in [('fps',('1','2','3','5')),('threads',('1','2','4','8')),('scale',('100','125','150','175','200','225','250'))]:
            if data.get(key) in allowed: defaults[key]=data[key]
        value=float(data.get('threshold',.5))
        if 0<=value<=1: defaults['threshold']=value
    except (OSError,ValueError,TypeError,AttributeError): pass
    return defaults

def save_preferences(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(data),encoding='utf-8'); tmp.replace(path)

def open_capture(path):
    # Bound FFmpeg decoder threads; fallback only if backend rejects parameters.
    if hasattr(cv2,'CAP_PROP_N_THREADS'):
        cap=cv2.VideoCapture(str(path),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,2])
        if cap.isOpened(): return cap
        cap.release()
    return cv2.VideoCapture(str(path))

class App:
    def __init__(self, root, model):
        self.root=root; self.model=Path(model); self.cap=None; self.session=None; self.job=None; self.photo=None; self.frame=0; self.total=0; self.source_fps=0; self.log=[]; self.rgb=None; self.video=None
        self.pref_path=Path(os.environ.get("LOCALAPPDATA",str(Path.home()/".config")))/"StarCitizenAIMate"/"vision-tester.json"; prefs=load_preferences(self.pref_path); self.proc=psutil.Process(); self.proc.cpu_percent(); self.cpus=psutil.cpu_count() or 1
        root.title('StarCitizen AIMate — Vision Tester 001'); root.geometry('1100x780'); root.minsize(700,520); root.configure(bg='#101820')
        style=ttk.Style(root); style.theme_use('clam'); style.configure('.',background='#101820',foreground='#dce5ed',fieldbackground='#243442'); style.configure('TButton',background='#243442'); style.map('TButton',foreground=[('active','#101820')]); style.configure('Detected.TLabel',foreground='#22d3ee'); style.configure('TCombobox',foreground='#101820',fieldbackground='#dce5ed'); style.map('TCombobox',fieldbackground=[('readonly','#dce5ed')],foreground=[('readonly','#101820')])
        self.base={n:font.nametofont(n).cget('size') for n in font.names()}
        top=ttk.Frame(root); top.pack(fill='x'); ttk.Button(top,text='Open video',command=self.open_video).pack(side='left'); ttk.Button(top,text='Select model',command=self.open_model).pack(side='left'); ttk.Button(top,text='Export log',command=self.export).pack(side='left')
        self.status=tk.StringVar(value='Open a recording. Model label order must match baseline.'); ttk.Label(root,textvariable=self.status,wraplength=650).pack(fill='x')
        nav=ttk.Frame(root); nav.pack(side='bottom',fill='x')
        for label,cmd in [('Play',self.play),('Pause',self.pause),('Stop',self.stop),('Previous',lambda:self.step(-1)),('Next',lambda:self.step(1))]: ttk.Button(nav,text=label,command=cmd).pack(side='left')
        self.seek=tk.Scale(root,from_=0,to=0,orient='horizontal',showvalue=True,bg='#101820',fg='white',highlightthickness=0); self.seek.pack(side='bottom',fill='x'); self.seek.bind('<ButtonRelease-1>',lambda e:self.seek_to(int(self.seek.get())))
        body=ttk.Frame(root); body.pack(fill='both',expand=True); body.columnconfigure(0,weight=1); body.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(body,bg='black',highlightthickness=0); self.canvas.grid(row=0,column=0,sticky='nsew'); self.canvas.bind('<Configure>',lambda e:self.preview())
        side=tk.Canvas(body,width=280,bg='#101820',highlightthickness=0); side.grid(row=0,column=1,sticky='ns'); bar=ttk.Scrollbar(body,command=side.yview); bar.grid(row=0,column=2,sticky='ns'); side.configure(yscrollcommand=bar.set)
        panel=ttk.Frame(side); win=side.create_window(0,0,window=panel,anchor='nw'); panel.bind('<Configure>',lambda e:side.configure(scrollregion=side.bbox('all'))); side.bind('<Configure>',lambda e:side.itemconfigure(win,width=e.width))
        self.fps=tk.StringVar(value=prefs['fps']); self.threads=tk.StringVar(value=prefs['threads']); self.scale=tk.StringVar(value=prefs['scale']); self.threshold=tk.DoubleVar(value=prefs['threshold'])
        for title,var,vals in [('Processing FPS',self.fps,['1','2','3','5']),('CPU threads',self.threads,['1','2','4','8']),('Text scale %',self.scale,['100','125','150','175','200','225','250'])]:
            ttk.Label(panel,text=title).pack(anchor='w'); cb=ttk.Combobox(panel,textvariable=var,values=vals,state='readonly'); cb.pack(fill='x'); cb.bind('<<ComboboxSelected>>',lambda e:self.settings())
        ttk.Label(panel,text='Detection threshold').pack(anchor='w'); tk.Scale(panel,variable=self.threshold,from_=0,to=1,resolution=.05,orient='horizontal',command=lambda v:self.show_scores()).pack(fill='x')
        self.values=[]; self.last_scores=None
        for label in LABELS:
            v=ttk.Label(panel,text=label.replace('_',' ')+' —'); v.pack(anchor='w',pady=4); self.values.append(v)
        self.metrics=ttk.Label(panel,text='CPU / RAM / latency: —',wraplength=260); self.metrics.pack(fill='x',pady=8)
        self.side=side; self.panel=panel; self.body=body; root.protocol('WM_DELETE_WINDOW',self.close); self.apply_scale(); self.body.bind('<Configure>',lambda e:self.fit_sidebar())
    def settings(self):
        self.pause(); self.session=None; self.apply_scale(); self.persist()
    def apply_scale(self):
        factor=int(self.scale.get())/100
        for n,s in self.base.items(): font.nametofont(n).configure(size=int(s*factor) or s)
        self.root.update_idletasks(); self.fit_sidebar()
    def fit_sidebar(self):
        f=font.nametofont('TkDefaultFont'); wanted=max(f.measure('interaction prompt 100.0%')+40,f.measure('Detection threshold')+60,280)
        width=min(wanted,max(180,self.body.winfo_width()//2)) if self.body.winfo_width()>1 else wanted
        if int(self.side.cget('width'))!=width: self.side.configure(width=width)
        self.metrics.configure(wraplength=max(100,width-20))
    def persist(self):
        try: save_preferences(self.pref_path,dict(fps=self.fps.get(),threads=self.threads.get(),scale=self.scale.get(),threshold=self.threshold.get()))
        except OSError as e: self.status.set(f'Preferences not saved: {e}')
    def open_model(self):
        p=filedialog.askopenfilename(filetypes=[('ONNX','*.onnx')]);
        if p: self.pause(); self.session=None; self.model=Path(p); self.last_scores=None; self.show_scores(); self.status.set('Model selected; baseline label order required.')
    def open_video(self):
        p=filedialog.askopenfilename(filetypes=[('Video','*.mp4 *.avi *.mkv *.mov'),('All files','*')]);
        if not p:return
        self.stop(); self.video=p; self.log=[]; self.frame=0; self.seek_to(0)
    def ensure(self):
        if not self.video: raise ValueError('Open a video first')
        if self.cap is None:
            self.cap=open_capture(self.video); self.source_fps=self.cap.get(cv2.CAP_PROP_FPS); self.total=int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
            if not self.cap.isOpened() or not math.isfinite(self.source_fps) or self.source_fps<=0 or self.total<=0: raise ValueError('Unsupported video')
            self.seek.configure(to=self.total-1)
        if self.session is None:self.session=session_for(self.model,int(self.threads.get()))
    def render_frame(self,index):
        self.ensure(); index=max(0,min(index,self.total-1)); t=time.perf_counter(); current=int(self.cap.get(cv2.CAP_PROP_POS_FRAMES))
        if current<=index and index-current<=max(1,round(self.source_fps)):
            for _ in range(index-current):
                if not self.cap.grab(): raise ValueError('Frame skip failed')
        else:
            if not self.cap.set(cv2.CAP_PROP_POS_FRAMES,index): raise ValueError('Seek failed')
        ok,bgr=self.cap.read()
        if not ok: raise ValueError('Frame decode failed')
        td=time.perf_counter()
        rgb=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB); del bgr
        a=preprocess(rgb); tp=time.perf_counter()
        self.last_scores=scores(self.session.run(None,{self.session.get_inputs()[0].name:a})[0]); ti=time.perf_counter()
        # Retain only a bounded preview, not a full 4K RGB frame.
        im=Image.fromarray(rgb); im.thumbnail((1280,720),Image.Resampling.BILINEAR); self.rgb=np.array(im); del rgb,im
        self.frame=index; self.seek.set(index); self.preview(); self.show_scores(); tr=time.perf_counter()
        self.metrics.configure(text=f'CPU {self.proc.cpu_percent()/self.cpus:.2f}% | RAM {self.proc.memory_info().rss/2**20:.1f} MiB\nDecode {(td-t)*1000:.1f} ms | Prep {(tp-td)*1000:.1f} ms\nInference {(ti-tp)*1000:.1f} ms | Render {(tr-ti)*1000:.1f} ms\nTotal {(tr-t)*1000:.1f} ms')
        self.status.set(f'Frame {index+1}/{self.total} | {index/self.source_fps:.2f}s | {self.model.name}')
        self.log.append([self.video,str(self.model),index,index/self.source_fps,self.threshold.get(),*map(float,self.last_scores)])
    def preview(self):
        if self.rgb is None:return
        im=Image.fromarray(self.rgb); im.thumbnail((max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height()))); self.photo=ImageTk.PhotoImage(im,master=self.root); self.canvas.delete('all'); self.canvas.create_image(self.canvas.winfo_width()//2,self.canvas.winfo_height()//2,image=self.photo)
    def show_scores(self):
        for i,v in enumerate(self.values):
            p=None if self.last_scores is None else self.last_scores[i]; v.configure(text=LABELS[i].replace('_',' ')+(' —' if p is None else f' {p:.1%}'),style='Detected.TLabel' if p is not None and p>=self.threshold.get() else 'TLabel')
    def seek_to(self,i):
        self.pause()
        try:self.render_frame(i); self.pause()
        except Exception as e:self.stop(); messagebox.showerror('Vision Tester',str(e))
    def step(self,d):self.seek_to(self.frame+d)
    def play(self):
        if self.job is None:self.tick()
    def tick(self):
        self.job=None; t=time.perf_counter()
        try:
            self.ensure(); i=min(self.total-1,self.frame+max(1,round(self.source_fps/int(self.fps.get())))); self.render_frame(i)
            if i<self.total-1:self.job=self.root.after(max(1,int(1000/int(self.fps.get())-(time.perf_counter()-t)*1000)),self.tick)
            else:self.pause()
        except Exception as e:self.stop(); messagebox.showerror('Vision Tester',str(e))
    def pause(self):
        if self.job is not None:self.root.after_cancel(self.job); self.job=None
        if self.cap is not None: self.cap.release(); self.cap=None
        gc.collect()
    def stop(self):
        self.pause()
        if self.cap is not None:self.cap.release(); self.cap=None
        self.session=None; self.rgb=None; self.photo=None; self.canvas.delete('all'); self.last_scores=None; self.show_scores(); self.metrics.configure(text='Stopped — capture and model released')
    def export(self):
        p=filedialog.asksaveasfilename(defaultextension='.csv')
        if p:
            try:
                with open(p,'x',newline='',encoding='utf-8') as f:
                    w=csv.writer(f); w.writerow(['video','model','frame','seconds','threshold',*LABELS]); w.writerows(self.log)
            except Exception as e:messagebox.showerror('Export',str(e))
    def close(self):self.persist(); self.stop(); self.root.destroy()

def main():
    p=argparse.ArgumentParser(); p.add_argument('--model',required=True); a=p.parse_args()
    import sys
    if sys.platform=='win32':
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk(); App(root,a.model); root.mainloop()
if __name__=='__main__':main()

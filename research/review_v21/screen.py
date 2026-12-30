"""One selected native frame per window; fit and 1:1 detail share native box coordinates."""
import math
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image,ImageTk
import desk


class View:
    def __init__(self,width,height,cw,ch,center=None):
        if center is None:
            self.left=self.top=0
            self.right,self.bottom=width,height
        else:
            w,h=min(width,cw),min(height,ch)
            self.left=max(0,min(width-w,round(center[0]-w/2)))
            self.top=max(0,min(height-h,round(center[1]-h/2)))
            self.right,self.bottom=self.left+w,self.top+h
        w,h=self.right-self.left,self.bottom-self.top
        scale=min(cw/w,ch/h,1)
        self.dw,self.dh=max(1,round(w*scale)),max(1,round(h*scale))
        self.x,self.y=(cw-self.dw)//2,(ch-self.dh)//2
        self.sx,self.sy=self.dw/w,self.dh/h

    def native(self,x,y):
        return (self.left+(x-self.x)/self.sx,self.top+(y-self.y)/self.sy)

    def display(self,x,y):
        return self.x+(x-self.left)*self.sx,self.y+(y-self.top)*self.sy

    def contains(self,x,y):
        return self.x<=x<self.x+self.dw and self.y<=y<self.y+self.dh

    def box(self,start,end):
        if not self.contains(*start) or start==end:
            return None
        a,b=self.native(*start)
        x,y=self.native(*end)
        x=max(self.left,min(self.right,x))
        y=max(self.top,min(self.bottom,y))
        if a==x or b==y:
            return None
        return [math.floor(min(a,x)),math.floor(min(b,y)),math.ceil(max(a,x)),math.ceil(max(b,y))]


class Window:
    def __init__(self,root,ledger,row,actor):
        desk.identity(actor)
        frame_id=row["id"]
        self.row,self.actor,self.ledger=row,actor,ledger
        role=ledger.reviewer_role(actor)
        hist=ledger.history()
        self.selection=ledger.append(hist,"selection",actor,dict(frame=row,authority=row.get("assignment_sha256",desk.CATALOG_PIN)))["sha256"]
        self.im=desk.open_selected(row,actor,role)
        ledger.append(ledger.history(),"verified_for_display",actor,dict(selection=self.selection,image_sha256=row["sha256"]))
        self.root=root
        root.title(f"Evidence review  |  {frame_id}  /  {row['task']}  |  {actor}")
        root.geometry("1150x800")
        root.columnconfigure(0,weight=1)
        root.rowconfigure(0,weight=1)
        self.c=tk.Canvas(root,bg="#18252e",highlightthickness=0,width=600,height=460)
        self.c.grid(row=0,column=0,sticky="nsew")
        panel=ttk.Frame(root,padding=10)
        panel.grid(row=0,column=1,sticky="ns")
        self.objects=[]
        self.center=self.start=self.drag_id=self.prior=None
        self.entries={}
        def entry(key,label):
            ttk.Label(panel,text=label).pack(anchor="w",pady=(5,0))
            v=tk.StringVar()
            ttk.Entry(panel,textvariable=v,width=43).pack(fill="x")
            self.entries[key]=v
        ttk.Label(panel,text=f"{frame_id}   {row['task']}   |   {row['split']}").pack(anchor="w")
        self.draft_status=tk.StringVar(value="New observation")
        ttk.Label(panel,textvariable=self.draft_status,font="TkHeadingFont").pack(anchor="w")
        entry("role","Box role (use name and marker for a pair)")
        self.boxlist=tk.Listbox(panel,height=4,width=42,exportselection=False)
        self.boxlist.pack(fill="x",pady=4)
        ttk.Button(panel,text="Remove selected box",command=self.remove).pack(anchor="w")
        entry("transcription","Visible ship name, verbatim" if row["task"]=="B01" else "Visible words, verbatim")
        ttk.Label(panel,text="Apparent association from this frame" if row["task"]=="B01" else "Panel category from visible cues").pack(anchor="w",pady=(6,0))
        self.cat=tk.StringVar()
        ttk.Combobox(panel,textvariable=self.cat,values=desk.CATEGORIES[row["task"]],state="readonly").pack(fill="x")
        entry("focus","Marker number" if row["task"]=="B01" else "Panel number (if applicable)")
        if row["task"]=="B01":
            entry("name_object","Name box number for an apparent pair")
            entry("visible_range","Visible range and unit")
            entry("alternatives","Rival cues or reason none were apparent")
        entry("evidence","Visible evidence and links between numbered boxes")
        entry("uncertainty","Uncertainty, ambiguity or missing cues")
        entry("exposure","Your prior exposure / review conditions")
        ttk.Button(panel,text="Save observation",command=self.save).pack(fill="x",pady=(10,3))
        ttk.Button(panel,text="Reopen my latest observation",command=self.reopen).pack(fill="x")
        self.msg=tk.StringVar()
        ttk.Label(panel,textvariable=self.msg,wraplength=285).pack(anchor="w",pady=5)
        bar=ttk.Frame(root,padding=5)
        bar.grid(row=1,columnspan=2,sticky="ew")
        ttk.Button(bar,text="Fit whole frame",command=self.fit).pack(side="left")
        ttk.Label(bar,text="Right-click a location for 1:1 detail. Drag with the left button to box an object.").pack(side="left",padx=8)
        self.c.bind("<Configure>",lambda e:self.render())
        self.c.bind("<Button-3>",self.zoom)
        self.c.bind("<ButtonPress-1>",self.begin)
        self.c.bind("<B1-Motion>",self.move)
        self.c.bind("<ButtonRelease-1>",self.end)
        self.clean=self.last_draft=self.draft()
        self.clean_status="New observation"
        self.clean_feedback=""
        for variable in (self.cat,*self.entries.values()):
            variable.trace_add("write",self.draft_changed)
        root.protocol("WM_DELETE_WINDOW",self.close)

    def draft(self):
        return (self.cat.get(),tuple(v.get() for v in self.entries.values()),
                tuple((o["role"],tuple(o["box"])) for o in self.objects))

    def draft_changed(self,*_trace_args):
        current=self.draft()
        if current==self.last_draft:
            return
        self.last_draft=current
        dirty=current!=self.clean
        self.draft_status.set("Unsaved changes" if dirty else self.clean_status)
        self.msg.set("" if dirty else self.clean_feedback)

    def mark_saved(self,revision,feedback):
        self.clean=self.last_draft=self.draft()
        self.clean_status=f"Saved revision {revision}"
        self.clean_feedback=feedback
        self.draft_status.set(self.clean_status)
        self.msg.set(feedback)

    def may_discard(self):
        if self.draft()==self.clean and self.start is None:
            return True
        return messagebox.askokcancel("Unsaved edits","Discard your unsaved edits?",
                                      parent=self.root,default=messagebox.CANCEL)

    def close(self):
        if self.may_discard():
            self.root.destroy()

    def render(self):
        self.start=self.drag_id=None
        c=self.c
        v=self.view=View(*self.im.size,max(1,c.winfo_width()),max(1,c.winfo_height()),self.center)
        display=self.im.crop((v.left,v.top,v.right,v.bottom))
        if display.size!=(v.dw,v.dh):
            display=display.resize((v.dw,v.dh),Image.Resampling.LANCZOS)
        self.photo=ImageTk.PhotoImage(display,master=self.root)
        c.delete("all")
        c.create_image(v.x,v.y,image=self.photo,anchor="nw")
        for i,obj in enumerate(self.objects,1):
            a,b,r,d=obj["box"]
            if r<=v.left or a>=v.right or d<=v.top or b>=v.bottom:
                continue
            upper=v.display(max(a,v.left),max(b,v.top))
            lower=v.display(min(r,v.right),min(d,v.bottom))
            c.create_rectangle(*upper,*lower,outline="#ffd16d",width=2)
            c.create_text(*upper,text=str(i),anchor="nw",fill="#ffd16d")

    def zoom(self,e):
        if self.view.contains(e.x,e.y):
            self.center=self.view.native(e.x,e.y)
            self.render()

    def fit(self):
        self.center=None
        self.render()

    def begin(self,e):
        if self.view.contains(e.x,e.y):
            if not self.entries["role"].get().strip():
                self.msg.set("Enter a box label before drawing.")
                return
            self.start=(e.x,e.y)
            self.drag_id=self.c.create_rectangle(e.x,e.y,e.x,e.y,outline="white",dash=(3,2))

    def move(self,e):
        if self.start:
            self.c.coords(self.drag_id,*self.start,e.x,e.y)

    def end(self,e):
        if self.start:
            box=self.view.box(self.start,(e.x,e.y))
            if box:
                self.objects.append(dict(role=self.entries["role"].get().strip(),box=box))
                self.draft_changed()
                self.msg.set(f"Box {len(self.objects)} added.")
            self.refresh()

    def refresh(self):
        self.boxlist.delete(0,"end")
        for i,o in enumerate(self.objects,1):
            self.boxlist.insert("end",f"{i}  {o['role']}  {o['box']}")
        self.render()

    def remove(self):
        idx=self.boxlist.curselection()
        if idx:
            self.objects.pop(idx[0])
            self.entries["focus"].set("")
            if "name_object" in self.entries:
                self.entries["name_object"].set("")
            self.draft_changed()
            self.msg.set("Boxes renumbered. Check references in your evidence.")
            self.refresh()

    def save(self):
        try:
            form={k:v.get().strip() for k,v in self.entries.items() if k!="role"}
            form["transcription"]=self.entries["transcription"].get()
            form["focus"]=int(form["focus"]) if form["focus"] else None
            if "name_object" in form:
                form["name_object"]=int(form["name_object"]) if form["name_object"] else None
            form.update(category=self.cat.get(),objects=list(self.objects))
            saved=desk.observe(self.ledger,self.actor,self.row,self.selection,self.prior,form)
        except (ValueError,OSError) as exc:
            self.msg.set(f"Save failed: {exc}")
            return
        self.prior=saved["sha256"]
        revision=saved["event"]["number"]
        self.mark_saved(revision,f"Receipt {revision} | {self.prior[:12]}")

    def reopen(self):
        try:
            w=desk.latest(self.ledger.history(),self.actor,self.row["id"])
        except (ValueError,OSError) as exc:
            self.msg.set(f"Reopen failed: {exc}")
            return
        if not w:
            self.msg.set("You have no saved observation for this frame.")
            return
        if not self.may_discard():
            return
        form=w["event"]["body"]["visual_interpretation"]
        self.prior=w["sha256"]
        self.cat.set(form["category"])
        for k,v in self.entries.items():
            v.set("" if form.get(k) is None else str(form[k]))
        self.objects=list(form["objects"])
        self.refresh()
        revision=w["event"]["number"]
        self.mark_saved(revision,f"Opened your revision {revision}.")


def launch(ledger,row,actor):
    root=tk.Tk()
    try:
        Window(root,ledger,row,actor)
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass

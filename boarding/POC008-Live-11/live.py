"""Single-monitor live HUD. Only an explicitly armed, foreground source can be captured."""
from collections import deque
import ctypes as C
import multiprocessing as mp
import os
from pathlib import Path
import sys
from time import perf_counter_ns as now
import tkinter as tk
from tkinter import ttk
from PIL import Image,ImageTk,ImageOps

sys.path.insert(0,str(Path(__file__).resolve().parent))
from pipeline import LENS_W,LENS_H,Packet, WIDTH, HEIGHT, TTL, available, fresh, produce, windows
from lifetime import Lifetime
from visible_crop import (Covered, W, api, capture_rect, client_rect, dpi, place_hud, user)

ancestor=api(user,"GetAncestor",[W.HWND,W.UINT],W.HWND)


def block_message(exc):
    if exc.code=="focus":
        return "FOCUS LOST", str(exc)+". Return to the game after arming."
    if exc.code in ("hud","crop"):
        name=str(exc).partition("Occluded by ")[2].split(" (")[0]
        area="HUD" if exc.code=="hud" else "CROP"
        return area+" BLOCKED", ("Uncover the "+area.lower()+" ("+name[:50]+").") if name else str(exc)
    return "CROP UNAVAILABLE",str(exc)


class HUD:
    def __init__(self,root):
        self.root=root
        root.title("AIMate LIVE-05 | Boarding lift")
        root.resizable(False,False)
        self.ctx=mp.get_context("spawn")
        self.worker=self.watch=self.source=self.photo=self.last=self.rect=None
        self.epoch=self.seq=self.capture=0
        self.armed=self.held=self.closed=False
        self.incidents=deque(maxlen=3)
        self.history=tk.StringVar(value="No interruption in this session.")
        self.retiring=[]
        self.times=deque(maxlen=30)
        self.select=ttk.Frame(root,padding=18)
        tk.Label(self.select,text="Boarding lift assistance",anchor="w",
                 font=("Segoe UI",-32,"bold")).grid(row=0,column=0,columnspan=3,sticky="w")
        tk.Label(self.select,text="1. Choose the Star Citizen play window. Capture is off.",
                 font=("Segoe UI",-22)).grid(row=1,column=0,columnspan=3,sticky="w",pady=(10,2))
        self.choice=ttk.Combobox(self.select,width=46,state="readonly",font=("Segoe UI",-20))
        self.choice.grid(row=2,column=0,columnspan=2,sticky="ew")
        ttk.Button(self.select,text="Refresh",command=self.refresh).grid(row=2,column=2,padx=6)
        self.all_titles=tk.BooleanVar(value=False)
        ttk.Checkbutton(self.select,text="Show all windows",variable=self.all_titles,
                        command=self.refresh).grid(row=3,column=0,sticky="w")
        tk.Label(self.select,text="2. Use a windowed source with space beside it.",
                 font=("Segoe UI",-22)).grid(row=4,column=0,columnspan=3,sticky="w",pady=(8,2))
        self.include=tk.BooleanVar(value=True)
        ttk.Checkbutton(self.select,text="Verify transparent layers against window paint (differences block capture)",
                        variable=self.include).grid(row=5,column=0,columnspan=3,sticky="w")
        tk.Label(self.select,text="3. Click Start, then return to the game within 20 seconds.",
                 font=("Segoe UI",-22)).grid(row=6,column=0,columnspan=3,sticky="w",pady=(8,2))
        self.help=tk.StringVar()
        ttk.Label(self.select,textvariable=self.help,wraplength=540).grid(row=7,column=0,columnspan=2,sticky="w")
        self.start_button=tk.Button(self.select,text="Start",command=self.arm,font=("Segoe UI",-23,"bold"))
        self.start_button.grid(row=7,column=2,sticky="ew",padx=6)
        ttk.Label(self.select,textvariable=self.history,wraplength=720,justify="left").grid(row=8,column=0,columnspan=3,sticky="w",pady=5)
        self.panel=tk.Frame(root,bg="#142330",padx=7,pady=6)
        self.thumb=tk.Canvas(self.panel,width=WIDTH+LENS_W+6,height=HEIGHT,highlightthickness=0,bg="#091017")
        self.thumb.grid(row=0,column=0,rowspan=5,padx=(0,8))
        self.item=self.thumb.create_image(0,0,anchor="nw")
        self.lens_item=self.thumb.create_image(WIDTH+4,32,anchor="nw")
        self.lens_title=self.thumb.create_text(WIDTH+4,8,text="",anchor="nw",fill="#ffcf72",font=("Segoe UI",-17,"bold"))
        self.lens_photo=None
        self.source_text=tk.StringVar()
        self.cue=tk.StringVar()
        self.location=tk.StringVar()
        self.status=tk.StringVar()
        self.headline=tk.StringVar(value="CAPTURE OFF")
        self.thumb.grid_configure(rowspan=5)
        for row,var,size,color,lines in [
            (0,self.source_text,22,"#bad4e1",1),
            (1,self.headline,44,"#ffffff",1),
            (2,self.status,26,"#ffffff",2),
            (3,self.cue,27,"#ffcf72",2),
        ]:
            tk.Label(self.panel,textvariable=var,bg="#142330",fg=color,anchor="w",justify="left",
                     wraplength=785,height=lines,font=("Segoe UI",-size,"bold" if row==1 else "normal")
                     ).grid(row=row,column=1,sticky="ew")
        self.panel.columnconfigure(1,minsize=800)
        actions=tk.Frame(self.panel,bg="#142330")
        actions.grid(row=4,column=1,sticky="w")
        self.stop_button=tk.Button(actions,text="Stop",command=self.stop,font=("Segoe UI",-25))
        self.stop_button.pack(side="left")
        self.retry_button=tk.Button(actions,text="Re-arm",command=self.retry,font=("Segoe UI",-25,"bold"))
        self.retry_button.pack(side="left",padx=6)
        self.sources=tk.Button(actions,text="Choose source",command=self.picker,font=("Segoe UI",-25))
        self.sources.pack(side="left")
        self.picker()
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.report_callback_exception=lambda kind,error,tb:self.stop("Unavailable: "+str(error))
        self.timer=root.after(15,self.poll)

    def refresh(self):
        self.rows=[(name,s) for name,s in windows() if s.pid!=os.getpid()
                   and (self.all_titles.get() or "starcitizen" in name.casefold().replace(" ",""))]
        self.help.set("Check the window title before starting." if self.rows
                      else "No matching window. Restore the game, then Refresh or show all windows.")
        self.choice.configure(values=[f"{name} [{s.hwnd:X}]" for name,s in self.rows])
        self.choice.set("")
        self.start_button.configure(state="disabled")
        self.choice.bind("<<ComboboxSelected>>", self.selected)

    def selected(self,event=None):
        self.start_button.configure(state="normal" if self.choice.current()>=0 else "disabled")

    def picker(self):
        self.stop()
        self.panel.pack_forget()
        self.root.attributes("-topmost",False)
        self.select.pack()
        self.refresh()

    def clear_lens(self):
        if hasattr(self,"lens_item"):
            self.thumb.itemconfigure(self.lens_item,image="")
            self.thumb.itemconfigure(self.lens_title,text="")
        self.lens_photo=None

    def clear(self):
        self.clear_lens()
        self.thumb.itemconfigure(self.item,image="")
        self.photo=self.last=self.rect=None
        self.capture=0
        self.times.clear()
        self.cue.set("")
        self.location.set("")

    def arm(self):
        i=self.choice.current()
        if i<0 or not available(self.rows[i][1]):
            self.help.set("Refresh and select a visible, restored window.")
            return
        self.stop()
        name,self.source=self.rows[i]
        self.allowed=self.include.get()
        self.latch=self.ctx.RawValue("b",0)
        self.watch=Lifetime(self.source,self.latch)
        self.begin_arm()

    def begin_arm(self):
        self.clear()
        self.held=False
        self.retry_button.configure(state="disabled")
        self.epoch+=1
        self.seq=0
        self.select.pack_forget()
        self.panel.pack()
        self.source_text.set(self.source.title[:40]+("  |  verified layers" if self.allowed else "  |  strict"))
        self.show("ARMED", "Return to Star Citizen now. You have 20 seconds.")
        self.stop_button.configure(state="normal")
        self.armed=True
        self.deadline=now()+20_000_000_000
        self.root.attributes("-topmost",True)
        self.root.update_idletasks()
        self.owner=ancestor(self.root.winfo_id(),2)
        try:
            place_hud(self.owner,self.source.hwnd,self.allowed)
        except Covered as exc:
            self.hold(exc)

    def display_photo(self,data,native,size):
        image=Image.frombytes("RGB",native,data)
        return ImageTk.PhotoImage(ImageOps.pad(image,size,method=Image.Resampling.BILINEAR,color="#101820"),master=self.root)

    def show(self,headline,detail):
        self.headline.set(headline)
        self.status.set(detail)

    def remember(self,message):
        self.incidents.appendleft(f"Frame {self.seq}: {message}")
        self.history.set("\n".join(self.incidents))

    def release_worker(self):
        p,self.worker=self.worker,None
        if p and p.pid:
            if p.is_alive(): p.terminate()
            self.retiring.append(p)
        self.packet=None

    def halt(self):
        self.epoch+=1
        self.armed=False
        self.release_worker()
        self.clear()

    def stop(self,reason="Capture off. Choose source to start again."):
        self.held=False
        if self.watch:
            self.latch.value=1
            self.watch.close()
            self.watch=None
        self.source=None
        self.halt()
        self.retry_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        manual=reason=="Capture off. Choose source to start again."
        if not manual:
            self.remember(reason)
        self.show("STOPPED" if manual else "CAPTURE OFF",reason)

    def hold(self,exc):
        self.halt()
        self.held=True
        title,action=block_message(exc)
        self.remember(f"{title}. {exc}")
        self.show(title,action+"  Press Re-arm to retry.")
        self.retry_button.configure(state="normal")
        self.stop_button.configure(state="normal")

    def retry(self):
        if not self.held or not self.watch: return
        if self.latch.value or not available(self.source):
            self.stop("Source retired or changed. Choose source and refresh.")
            return
        self.begin_arm()

    def check_worker_status(self):
        """Caller holds the packet lock for this worker generation."""
        p=self.packet
        if p.error:
            detail=p.error.decode("utf-8","replace")
            if p.block_code:
                raise Covered(detail,code=p.block_code.decode("ascii"))
            raise RuntimeError(detail)
        if not self.worker.is_alive():
            raise RuntimeError("Worker exited.")

    def step(self):
        if not self.source: return
        if self.latch.value or not available(self.source):
            self.stop("Unavailable: source hidden, destroyed or changed.")
            return
        if self.root.state() in ("withdrawn","iconic"):
            self.stop("Stopped: HUD hidden.")
            return
        if self.held: return
        try:
            bounds=capture_rect(self.source.hwnd,self.owner,self.allowed)
        except Covered as exc:
            if self.armed and now()<self.deadline:
                title,action=block_message(exc)
                remaining=max(1,(self.deadline-now()+999_999_999)//1_000_000_000)
                self.show("ARMED: "+("FOCUS GAME" if exc.code=="focus" else title),
                          f"{remaining}s remaining. "+("Bring the selected window forward." if exc.code=="focus" else action))
                return
            self.hold(exc)
            return
        if self.armed:
            if now()>=self.deadline:
                self.hold(Covered("Arm window expired."))
                return
            if self.retiring: return
            self.armed=False
            self.progress=now()
            self.packet=self.ctx.RawValue(Packet)
            self.lock=self.ctx.Lock()
            self.worker=self.ctx.Process(target=produce,args=(self.source,self.epoch,self.packet,self.lock,
                                         self.owner,self.allowed,self.latch),daemon=True)
            self.worker.start()
            self.show("STARTING","Loading the local detector.")
            return
        t=now()
        if self.capture and (self.rect!=bounds or t-self.capture>=TTL):
            self.clear()
            self.show("WAITING FOR FRAME","Waiting for a fresh matching crop.")
        if t-self.progress > (2_000_000_000 if self.seq else 15_000_000_000):
            raise TimeoutError("No fresh frames.")
        if not self.lock.acquire(False): return
        try:
            p=self.packet
            self.check_worker_status()
            if p.verifying:
                if p.ack!=p.mismatches:self.progress=t
                self.clear()
                self.show("VERIFYING","No live cue. Waiting for two fresh matching reads.")
                p.ack=p.mismatches
                return
            generation=p.mismatches
            if not p.seq or p.seq==self.seq: return
            seq,epoch,hwnd,capture=p.seq,p.epoch,p.hwnd,p.capture
            if epoch!=self.epoch or hwnd!=self.source.hwnd or seq<self.seq: raise ValueError("Frame identity mismatch.")
            if tuple(p.rect)!=bounds or not fresh(epoch,hwnd,seq,capture,self.epoch,self.source.hwnd,self.seq,now()):
                self.clear()
                self.show("WAITING FOR FRAME","Delayed or resized. Waiting for current frame.")
                return
            raw=C.string_at(C.addressof(p)+Packet.pixels.offset,WIDTH*HEIGHT*3)
            sector=p.sector
            if not 0<=sector<=9 or (sector and p.count!=1): raise ValueError("Invalid lift location")
            detail=bytes(p.lens) if sector else None
            count,score,ms=p.count,p.score,p.infer_ns/1e6
            if not (0 <= count <= 300 and ((count==0 and score==0) or (count>0 and .47<=score<=1))):
                raise ValueError("Invalid lift cue data.")
        finally: self.lock.release()
        photo=self.display_photo(raw,(WIDTH,HEIGHT),self.overview_size)
        if self.latch.value or not available(self.source): raise RuntimeError("Source retired.")
        if capture_rect(self.source.hwnd,self.owner,self.allowed)!=bounds or now()-capture>=TTL:
            self.clear()
            self.show("WAITING FOR FRAME","Waiting for matching current pixels.")
            return
        if not self.lock.acquire(False):return
        try:
            if self.packet.verifying or self.packet.mismatches!=generation:
                self.clear()
                self.show("VERIFYING","No live cue. Waiting for fresh matching reads.")
                return
        finally:self.lock.release()
        self.thumb.itemconfigure(self.item,image=photo)
        self.photo=photo
        self.clear_lens()
        if detail is not None:
            self.lens_photo=self.display_photo(detail,(LENS_W,LENS_H),self.detail_size)
            self.thumb.itemconfigure(self.lens_item,image=self.lens_photo)
            self.thumb.itemconfigure(self.lens_title,text="CANDIDATE DETAIL")
        if count:
            qualifier=f"Best of {count}" if count>1 else "Unverified"
            self.cue.set(f"Possible boarding lift  |  {qualifier}\nCheck the yellow box yourself. Score {score:.2f} (uncalibrated).")
        else:
            self.cue.set("No lift candidate this frame.\nKeep the platform in the thumbnail to check it.")
        if sector:
            where=("upper left","upper middle","upper right","middle left","center","middle right","lower left","lower middle","lower right")[sector-1]
            self.cue.set(f"Possible boarding lift  |  {where.upper()} of crop\nCompare detail with your view. Unverified score {score:.2f}.")
        elif count>1:
            self.cue.set(f"Possible boarding lifts: {count}  |  Location ambiguous\nStrongest box shown. Check the scene yourself.")
        self.location.set(where.upper() if sector else ("MULTIPLE" if count else "NO CANDIDATE"))
        committed=now()
        if self.latch.value or committed-capture>=TTL:
            self.clear()
            self.show("WAITING FOR FRAME","Frame expired.")
            return
        self.progress=committed
        self.times.append(committed)
        fps=(len(self.times)-1)*1e9/(committed-self.times[0]) if len(self.times)>1 else 0
        latency=(committed-capture)/1e6
        self.rect,self.seq,self.capture=bounds,seq,capture
        self.last=(seq,committed,latency,ms,count)
        self.show(f"LIVE   #{seq}", f"{fps:.1f} FPS   {latency:.0f} ms   |   {bounds[2]} x {bounds[3]} full client")

    def poll(self):
        try:
            for p in self.retiring[:]:
                if not p.is_alive():
                    p.join(); p.close(); self.retiring.remove(p)
            self.step()
        except Covered as exc:
            self.hold(exc)
        except Exception as exc: self.stop("Unavailable: "+str(exc))
        if not self.closed: self.timer=self.root.after(15,self.poll)

    def close(self):
        self.closed=True
        try:
            self.root.after_cancel(self.timer)
            self.stop()
        finally:
            try:
                for p in self.retiring:
                    p.join(1)
                    if p.is_alive(): p.kill(); p.join()
                    p.close()
                self.retiring.clear()
            finally:
                self.root.destroy()


if __name__=="__main__":
    from boarding import main
    main()

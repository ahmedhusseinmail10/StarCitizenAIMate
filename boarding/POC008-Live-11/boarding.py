"""Player reports stay separate from per-frame model evidence. All state is session-only."""
from dataclasses import dataclass
import multiprocessing as mp
import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk

sys.path.insert(0,str(Path(__file__).resolve().parent))
from report_view import ReportView, open_geometry, release_geometry
from live import HUD, TTL, available, now, dpi
from pipeline import WIDTH, HEIGHT
from visible_crop import Covered

REVIEW_NS = 30_000_000_000
STEPS = ("On platform", "At ship entry", "Inside")
REPORT_BUTTONS = ("I am on the platform", "I reached the entry", "I am inside")


@dataclass(frozen=True)
class BoxRef:
    source: object
    epoch: int
    seq: int
    capture: int

    def label(self):
        return f"run {self.epoch}, frame {self.seq}"


@dataclass(frozen=True,eq=False)
class Card:
    ref: BoxRef
    photo: object


class BoardingHUD(HUD):
    def __init__(self, root):
        self.card = self.presented = self.review_panel = None
        self.checkpoint_revision = None
        self.level = 0
        self.judgment = ""
        self.box_summary = "Past box: no player judgment"
        self.report_line = tk.StringVar(root)
        self.report_idle=None
        super().__init__(root)
        root.title("AIMate LIVE-11 | Alongside finder")
        top = self.select.grid_slaves(row=0,column=0)[0]
        top.configure(text="Live lift finder")
        ttk.Label(self.select,text="4. Stay in the game. Look for the crop location and enlarged detail.\n"
                  "Use Tab and Space for buttons. AIMate never operates the game.",
                  font=("Segoe UI",-20)).grid(row=9,column=0,columnspan=3,sticky="w",pady=(6,0))
        actions = self.stop_button.master
        self.review_button = tk.Button(actions,text="Review / report",takefocus=1,state="disabled",command=self.open_report,
                                       font=("Segoe UI",-23,"bold"))
        self.review_button.pack(side="left",before=self.stop_button,padx=(0,6))
        tk.Label(self.panel,textvariable=self.report_line,anchor="w",fg="#c2eadc",bg="#142330",
                 font=("Segoe UI",-21)).grid(row=5,column=0,columnspan=2,sticky="ew")
        self.sync_report_line()

    def layout_finder(self):
        from visible_crop import hud_bounds,workarea
        l,t,r,b=workarea(self.source.hwnd)
        x,_,sw,_=hud_bounds(self.source.hwnd)
        free=max(x-l,r-x-sw)
        scale=max(0.85,min(2.5,(free-max(28,round((r-l)/40))-40)/350,(b-t-105)/557,(r-l)/1216))
        px=lambda n:max(1,round(n*scale))
        panel=self.panel
        for child in panel.grid_slaves():child.grid_remove()
        panel.configure(padx=2,pady=2)
        panel.columnconfigure(1,minsize=0)
        self.thumb.grid(row=0,column=0,sticky="w",padx=0)
        self.thumb.configure(width=px(350),height=px(468))
        self.thumb.delete("layout")
        self.overview_size=(px(342),px(148))
        self.detail_size=(px(342),px(159))
        self.thumb.coords(self.item,px(4),px(119))
        self.thumb.coords(self.lens_item,px(4),px(299))
        self.thumb.coords(self.lens_title,px(5),px(274))
        self.thumb.itemconfigure(self.lens_title,font=("Segoe UI",-px(17),"bold"))
        def label(x,y,size,color,text="",bold=False):
            return self.thumb.create_text(px(x),px(y),anchor="nw",font=("Segoe UI",-px(size),"bold" if bold else "normal"),
                                         fill=color,text=text,width=px(341),tags="layout")
        cap=label(4,0,17,"#bad4e1",bold=True)
        loc=label(4,24,32,"#ffcf72",bold=True)
        info=label(4,67,17,"white")
        label(4,94,16,"#bad4e1","SOURCE OVERVIEW",True)
        status=self.status
        def redraw(*_):
            fresh=bool(self.location.get() and self.photo is not None and self.headline.get().startswith("LIVE"))
            dims=f"{self.rect[2]} x {self.rect[3]}" if fresh and self.rect else ""
            self.thumb.itemconfigure(cap,text=("100% CLIENT  |  "+dims) if fresh else "NO CURRENT COVERAGE")
            self.thumb.itemconfigure(loc,text=self.location.get() if fresh else self.headline.get().split(":")[0])
            self.thumb.itemconfigure(info,text=("Possible lift | Unverified" if self.lens_photo else ("Several candidates | Unverified" if self.location.get()=="MULTIPLE" else "")) if fresh else "")
        for var,token in getattr(self,"layout_traces",[]):var.trace_remove("write",token)
        self.layout_traces=[(var,var.trace_add("write",redraw)) for var in (self.location,self.headline,status)]
        redraw()
        if not hasattr(self,"sidebar_status"):
            self.sidebar_status=tk.Label(panel,textvariable=status,anchor="w",justify="left",bg="#142330",fg="white")
        self.sidebar_status.configure(font=("Segoe UI",-px(15)),wraplength=px(343))
        self.sidebar_status.grid(row=1,column=0,sticky="ew")
        actions=self.stop_button.master
        actions.grid(row=2,column=0,sticky="ew")
        for button in (self.stop_button,self.retry_button,self.sources,self.review_button):button.pack_forget()
        for i,(button,text) in enumerate(((self.stop_button,"Stop"),(self.retry_button,"Re-arm"),(self.sources,"Source"),(self.review_button,"Report"))):
            button.pack_forget()
            button.configure(text=text,font=("Segoe UI",-px(16),"bold"),padx=px(4),pady=1)
            button.grid(row=0,column=i,padx=1)
        if not hasattr(self,"source_badge"):
            self.source_badge=tk.Label(panel,textvariable=self.source_text,bg="#142330",fg="#c2d6e2",anchor="w")
        self.source_badge.configure(font=("Segoe UI",-px(13)),width=34)
        self.source_badge.grid(row=3,column=0,sticky="ew")

    def sync_report_line(self):
        stage = STEPS[self.level-1] if self.level else "no checkpoints"
        inside = "reported by you" if self.level==3 else "unknown"
        next_report=("on platform","at ship entry","inside","none remaining")[self.level]
        self.report_line.set(f"Player report: {stage}   |   Inside: {inside}   |   Next report: {next_report}\n"
                             f"{self.box_summary}   |   Review / report is optional")

    def drop_card(self):
        self.card = self.presented = None
        if self.review_panel is not None:
            self.past_image.configure(image="")
            self.yes.configure(state="disabled")
            self.no.configure(state="disabled")

    def leave_report(self):
        # A partially constructed pane owns all of its children. No child
        # attribute is required to revoke authority or discard the whole pane.
        pane,self.review_panel=self.review_panel,None
        self.card=self.presented=self.report_view=self.checkpoint_revision=None
        if self.report_idle is not None:
            self.root.after_cancel(self.report_idle)
            self.report_idle=None
        if pane is not None:
            try:
                pane.destroy()
            finally:
                try:
                    release_geometry(self.root)
                finally:
                    self.panel.pack()

    def stop(self,reason="Capture off. Choose source to start again."):
        try:
            super().stop(reason)
        finally:
            self.leave_report()
        self.checkpoint_revision = None
        self.level = 0
        self.judgment = ""
        self.box_summary = "Past box: no player judgment"
        self.sync_report_line()
        if hasattr(self,"review_button"): self.review_button.configure(state="disabled")

    def begin_arm(self):
        self.leave_report()
        self.layout_finder()
        super().begin_arm()
        self.review_button.configure(state="disabled")

    def hold(self,exc):
        if self.source and (self.latch.value or not available(self.source)):
            self.stop("Unavailable: source hidden, destroyed or changed.")
            return
        if self.worker:
            lock=self.lock
            if not lock.acquire(True, 0.05):
                self.stop("Unavailable: worker status could not be read before pausing.")
                return
            try:
                try:
                    self.check_worker_status()
                    if self.packet.verifying:self.clear()
                except Covered as published:
                    if published.code != "focus" or exc.code in ("focus","review"):
                        exc=published
                except Exception as published:
                    self.stop("Unavailable: "+str(published))
                    return
                # Linearize the status read and retirement under the publisher's lock.
                self.release_worker()
            finally:
                lock.release()
        # Save only the last actually committed boxed photo; never read another
        # mailbox frame in order to answer a player question.
        self.drop_card()
        if (exc.code in ("focus","review") and self.photo is not None and self.last
                and self.last[0]==self.seq and self.last[4]>0 and self.watch and not self.latch.value
                and 0<=now()-self.capture<TTL and available(self.source)
                and self.thumb.itemcget(self.item,"image")==str(self.photo)):
            self.card=Card(BoxRef(self.source,self.epoch,self.seq,self.capture),self.photo)
        super().hold(exc)
        self.review_button.configure(state="normal")
        if exc.code in ("focus","review"):
            hint=(f"Past box #{self.card.ref.seq} available briefly." if self.card else "Live evidence cleared.")
            self.show("FOCUS LOST" if exc.code=="focus" else "CAPTURE PAUSED",
                      hint+" Open Review / report, or Re-arm and Alt+Tab back.")

    def step(self):
        waiting=self.armed
        super().step()
        if waiting and self.worker:
            self.review_button.configure(state="normal")
        if self.card and now()-self.card.ref.capture>=REVIEW_NS:
            self.drop_card()
            if self.review_panel is not None:
                self.past_label.set("Past box expired. Re-arm for a new candidate.")
            elif self.held:
                self.show("CAPTURE PAUSED","Past box expired. You can report checkpoints or Re-arm.")

    def can_report(self):
        if not self.held or not self.source or self.worker or self.closed:
            return False
        if self.latch.value or not available(self.source):
            self.stop("Source retired or changed. Choose source again.")
            return False
        return True

    def open_report(self):
        if self.review_panel is not None or not self.source or self.armed: return
        if self.worker:
            self.hold(Covered("Player requested paused review.",code="review"))
        if not self.can_report(): return
        if self.card and now()-self.card.ref.capture>=REVIEW_NS:
            self.drop_card()
        try:
            self.build_report()
        except Exception as exc:
            self.stop("Unavailable: report could not open: "+str(exc))

    def build_report(self):
        pane=self.review_panel=ttk.Frame(self.root)
        self.panel.pack_forget()
        pane.pack(fill="both", expand=True)
        open_geometry(self.root)
        ref=self.card.ref if self.card else None
        prompt=("PAST BOX  |  "+ref.label()+"  |  Did you judge this boxed object to be a lift?"
                if ref else "No recent boxed frame to answer. You can still report your own checkpoints.")
        self.past_label=tk.StringVar(value=prompt)
        self.answer_text=tk.StringVar(value=self.judgment or "No box judgment recorded.")
        self.progress_text=tk.StringVar()
        self.report_view=ReportView(self,pane,ref)
        self.sync_checkpoints()
        if ref:
            for event in ("<Map>", "<Configure>", "<Visibility>"):
                self.past_image.bind(event,lambda _:self.schedule_answer(pane,ref))
            self.schedule_answer(pane,ref)

    def schedule_answer(self,pane,ref):
        if pane is not self.review_panel or self.report_idle is not None: return
        def ready():
            self.report_idle=None
            self.enable_answer(pane,ref)
        self.report_idle=self.root.after_idle(ready)

    def enable_answer(self,pane,ref):
        if (pane is self.review_panel and self.card and self.card.ref is ref and self.can_report()
                and self.past_image.winfo_viewable() and 0<=now()-ref.capture<REVIEW_NS and self.past_image.cget("image")==str(self.card.photo)):
            self.presented=ref
            self.yes.configure(state="normal")
            self.no.configure(state="normal")

    def answer(self,ref,confirmed):
        if (ref is None or type(confirmed) is not bool or self.presented is not ref or not self.card
                or self.card.ref is not ref or self.review_panel is None or not self.can_report()):
            return False
        if (self.source is not ref.source or not 0<=now()-ref.capture<REVIEW_NS
                or not self.past_image.winfo_viewable() or self.past_image.cget("image")!=str(self.card.photo)):
            self.drop_card()
            self.past_label.set("Past box unavailable. Re-arm for a new candidate.")
            return False
        judgment="judged the boxed object to be a lift" if confirmed else "dismissed the boxed object"
        self.judgment=f"Player {judgment} on past {ref.label()}. Checkpoints unchanged."
        self.box_summary=f"Past box ({ref.label()}): player "+("confirmed lift" if confirmed else "dismissed")
        self.sync_report_line()
        self.drop_card()
        self.past_label.set("Past box answered. No live cue.")
        self.answer_text.set(self.judgment)
        return True

    def sync_checkpoints(self):
        self.sync_report_line()
        self.progress_text.set(self.report_line.get().splitlines()[0])
        pane=self.review_panel
        source=self.source
        epoch=self.epoch
        revision=self.checkpoint_revision=object()
        def action(level):
            return lambda: self.report(pane,level,revision,source,epoch)
        for i,button in enumerate(self.check_buttons,1):
            button.configure(state="normal" if i==self.level+1 else "disabled",command=action(i))
        self.unknown.configure(state="normal" if self.level==3 else "disabled",command=action(0))

    def report(self,pane,level,revision=None,source=None,epoch=None):
        if (pane is None or pane is not self.review_panel or revision is not self.checkpoint_revision
                or source is not self.source or epoch != self.epoch or not self.can_report()):
            return False
        if type(level) is not int: return False
        if level==0 and self.level==3:
            self.level=2
        elif level==self.level+1 and level<=3:
            self.level=level
        else:
            return False
        self.sync_checkpoints()
        return True


def main():
    mp.freeze_support()
    dpi(-4)
    root=tk.Tk()
    BoardingHUD(root)
    root.mainloop()


if __name__=="__main__": main()

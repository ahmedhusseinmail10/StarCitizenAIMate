"""Resizable, scrollable paused review. All bindings belong to this window."""
import ctypes
from ctypes import wintypes
import tkinter as tk
from tkinter import font, ttk


def work_area(root):
    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
    api = ctypes.windll.user32
    monitor_from = api.MonitorFromWindow
    monitor_from.argtypes = [wintypes.HWND, wintypes.DWORD]
    monitor_from.restype = wintypes.HANDLE
    get_info = api.GetMonitorInfoW
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    if not get_info(monitor_from(root.winfo_id(), 2), ctypes.byref(info)):
        raise OSError("Cannot determine report monitor work area")
    return info.work.left, info.work.top, info.work.right, info.work.bottom


def open_geometry(root):
    left, top, right, bottom = work_area(root)
    # Keep the frame and caption inside this monitor's work area.
    unit = root.winfo_fpixels("1i") / 96
    width = min(round(1130 * unit), right-left-36, 1850)
    height = min(round(920 * unit), bottom-top-84, 1370)
    root.resizable(True, True)
    root.minsize(min(width, 440), min(height, 340))
    x = left+(right-left-width)//2
    y = top+(bottom-top-height-38)//2
    # Tk's "+-x" notation specifies a signed absolute desktop coordinate.
    root.geometry(f"{width}x{height}+{x}+{y}")


def release_geometry(root):
    if root.state() == "zoomed":
        root.state("normal")
    root.minsize(1, 1)
    root.resizable(False, False)
    root.geometry("")


class ReportView:
    def __init__(self, host, pane, ref):
        self.pane = pane
        self.ready = (lambda: host.schedule_answer(pane,ref)) if ref else None
        self.metrics = None
        self.unit = pane.winfo_fpixels("1i")/96
        self.wrap = []
        self.buttons = []
        self.body_color = "#f5f7f9"
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(1, weight=1)
        self.heading = tk.Label(pane, text="Player report  |  Capture paused", font=("Segoe UI", 19, "bold"),
                 anchor="w", bg="#16354b", fg="white", padx=12, pady=7, justify="left")
        self.heading.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.canvas = tk.Canvas(pane, takefocus=0, highlightthickness=0, bg=self.body_color, yscrollincrement=1)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(pane, takefocus=False, orient="vertical", command=self.canvas.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.body = body = tk.Frame(self.canvas, bg=self.body_color, padx=12, pady=8)
        body.columnconfigure(0, weight=1)
        self.window = self.canvas.create_window(0, 0, window=body, anchor="nw")
        pause_reason = host.headline.get()
        if pause_reason not in ("FOCUS LOST", "CAPTURE PAUSED"):
            pause_reason += "  |  "+host.status.get()
        self.label(pause_reason, 0)
        self.label(host.past_label, 1, bold=True)
        host.past_image = tk.Label(body, bg=self.body_color, bd=0)
        if host.card:
            host.past_image.configure(image=host.card.photo)
        host.past_image.grid(row=2, column=0, sticky="w")
        self.decisions = tk.Frame(body, bg=self.body_color)
        self.decisions.grid(row=3, column=0, sticky="ew")
        host.yes = self.button(self.decisions, "Yes, this box looked like a lift", lambda: host.answer(ref, True))
        host.no = self.button(self.decisions, "Dismiss this box", lambda: host.answer(ref, False))
        for b in (host.yes, host.no):
            b.configure(state="disabled")
        self.label(host.answer_text, 4)

        ttk.Separator(body).grid(row=5, column=0, sticky="ew", pady=8)
        self.label("Manual checkpoints", 6, bold=True)
        self.label("Report a step only after you have taken it in the game.", 7)
        self.label(host.progress_text, 8, bold=True)
        self.steps = tk.Frame(body, bg=self.body_color)
        self.steps.grid(row=9, column=0, sticky="ew")
        host.check_buttons = [self.button(self.steps, title, None)
                              for title in ("I am on the platform", "I reached the entry", "I am inside")]
        host.unknown = self.button(body, "Change inside to unknown", None)
        host.unknown.grid(row=10, column=0, sticky="w", pady=4)
        self.footer = tk.Frame(pane, bg="#dae5ed", padx=8, pady=4)
        self.footer.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.rearm = self.button(self.footer, "Re-arm, then Alt+Tab back", host.retry)
        self.stop = self.button(self.footer, "Stop and clear reports", host.stop)
        # Activate these pane-ending controls on a local Space press, like ttk.
        def activate(event):
            event.widget.invoke()
            return "break"
        for button in (self.rearm,self.stop):
            button.bind("<KeyPress-space>", activate)
        self.stop.configure(fg="#7b1822")
        self.groups = [(self.decisions, (host.yes, host.no)), (self.steps, host.check_buttons),
                       (self.footer, (self.rearm, self.stop))]
        self.canvas.bind("<Configure>", self.resize)
        body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        for button in self.buttons:
            if button.master != self.footer:
                button.bind("<FocusIn>", self.reveal)
        self.bind_scrolling(pane)

    def label(self, value, row, bold=False):
        args = {"textvariable": value} if isinstance(value, tk.Variable) else {"text": value}
        item = tk.Label(self.body, **args, anchor="w", justify="left", bg=self.body_color,
                        fg="#142e3f", font=("Segoe UI", 16, "bold" if bold else "normal"), wraplength=450)
        item.grid(row=row, column=0, sticky="ew", pady=3)
        self.wrap.append(item)

    def button(self, parent, title, action):
        b = tk.Button(parent, text=title, command=action, takefocus=1, font=("Segoe UI", 15),
                      anchor="center", padx=8, pady=5, highlightthickness=2)
        self.buttons.append(b)
        return b

    def resize(self, event):
        width = event.width
        dimensions = (width, self.pane.winfo_height())
        if dimensions == self.metrics:
            return
        self.metrics = dimensions
        size = max(17, min(38, round(23*self.unit), width//37, max(17, dimensions[1]//23)))
        self.heading.configure(font=("Segoe UI", -int(size*1.3), "bold"))
        for label in self.wrap:
            weight = "bold" if "bold" in str(label.cget("font")) else "normal"
            label.configure(font=("Segoe UI", -size, weight))
        for b in self.buttons:
            b.configure(font=("Segoe UI", -size))
        self.heading.configure(wraplength=max(80, width-28))
        self.canvas.itemconfigure(self.window, width=width)
        for label in self.wrap:
            label.configure(wraplength=max(80, width-40))
        for group, buttons in self.groups:
            # Actual font metrics, including the installed Windows DPI.
            sizes = [font.Font(font=b.cget("font")).measure(b.cget("text"))+44 for b in buttons]
            horizontal = len(buttons)*max(sizes) <= width-32
            for i, b in enumerate(buttons):
                b.configure(wraplength=max(80, (width-32)//(len(buttons) if horizontal else 1)-36))
                group.columnconfigure(i, weight=int(horizontal or i == 0))
                b.grid(row=0 if horizontal else i, column=i if horizontal else 0, sticky="ew", padx=3, pady=3)

        if self.ready:
            self.ready()

    def reveal(self, event):
        button = event.widget
        y = button.winfo_rooty()-self.body.winfo_rooty()
        top = self.canvas.canvasy(0)
        bottom = top+self.canvas.winfo_height()
        if y < top or y+button.winfo_height() > bottom:
            target = y if y < top else y+button.winfo_height()-self.canvas.winfo_height()+6
            self.canvas.yview_moveto(max(0,target)/max(1,self.body.winfo_height()))

    def bind_scrolling(self, widget):
        if not isinstance(widget, tk.Button) and "takefocus" in widget.keys():
            widget.configure(takefocus=0)
        def move(event):
            delta = event.delta
            if delta:
                self.canvas.yview_scroll((-1 if delta > 0 else 1)*max(32, abs(delta)//2), "units")
            return "break"
        widget.bind("<MouseWheel>", move)
        for key, amount in (("<Next>", 1), ("<Prior>", -1)):
            widget.bind(key, lambda e, n=amount: (self.canvas.yview_scroll(n, "pages"), "break")[1])
        for child in widget.winfo_children():
            self.bind_scrolling(child)

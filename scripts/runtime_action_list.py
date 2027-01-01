"""Pinned list of actions triggered during the current sequence."""
import tkinter as tk
from tkinter import font, ttk

from runtime_settings import GROUPS, READY_OUTLINE, icon_hint


TITLES = {key: title for group in GROUPS.values() for key, title, _ in group}
COLORS = {
    # Symbol, status text, border, card surface
    "Running": ("▶", "#8bdded", "#5e9eb0", "#1d303b"),
    "Queued": ("○", "#bdcbd5", "#455462", "#242d36"),
    "Complete": ("✓", "#a8e2ba", "#6da881", "#20322b"),
    "Failed": ("!", "#ffd2b4", "#bc876d", "#382e2b"),
    "Stopped": ("■", "#edc9c7", "#957777", "#352e32"),
    "Stopping": ("■", "#edc9c7", "#957777", "#352e32"),
    "Cancelled": ("–", "#bdcbd5", "#455462", "#242d36"),
}


class ActionList:
    def __init__(self, page, footer, emergency, dashboard_scroll, retry, dismiss):
        self.page = page
        self.dashboard_scroll = dashboard_scroll
        self.heading, self.title, self.body, self.small = [
            font.Font(root=page, family="Segoe UI", weight=weight)
            for weight in ("bold", "bold", "normal", "normal")]
        self.compact = None
        self.expanded = False
        self.rows = None
        self.retry = retry
        self.dismiss = dismiss
        self.retryable = frozenset()
        self.cards = []
        self.rail = tk.Frame(page, name="triggered_actions", bg="#10161d")
        self.rail.pack_propagate(False)
        self.toggle = ttk.Button(footer, text="Action list", command=self.toggle_compact)
        self.emergency = emergency
        box = tk.Frame(self.rail, bg="#1a252f", highlightthickness=1, highlightbackground=READY_OUTLINE)
        box.pack(fill="both", expand=True, padx=(8, 12), pady=12)
        header = tk.Frame(box, bg="#534451")
        header.pack(fill="x")
        header.columnconfigure(0, weight=1)
        self.header = tk.Label(header, text="Triggered actions", font=self.heading, anchor="w",
                               justify="left", bg="#534451", fg="#eaf3f5")
        self.header.grid(row=0, column=0, sticky="ew", padx=10, pady=5)
        self.count = tk.Label(header, font=self.small, bg="#534451", fg="#e3dce0")
        header.bind("<Configure>", lambda event: self.fit_header(event.width))
        self.canvas = tk.Canvas(box, bg="#1a252f", highlightthickness=0, yscrollincrement=28)
        self.scroll = ttk.Scrollbar(box, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.set_scroll)
        self.canvas.pack(fill="both", expand=True)
        self.stack = tk.Frame(self.canvas, bg="#1a252f")
        self.window = self.canvas.create_window(0, 0, window=self.stack, anchor="nw")
        self.canvas.bind("<Configure>", self.resize_content)
        self.stack.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.empty = tk.Label(self.stack, text="No triggered actions", anchor="w", font=self.body,
                              fg="#afbfca", bg="#1a252f")
        self.empty.pack(fill="x", padx=12, pady=14)
        page.bind("<Configure>", lambda _: self.layout(), add="+")

    def set_scale(self, percent):
        for face, pixels in ((self.heading, 33), (self.title, 28), (self.body, 19), (self.small, 17)):
            face.configure(size=-round(pixels * percent / 175))
        self.fit_header(self.header.master.winfo_width())

    def fit_header(self, width):
        if width < 2:
            return
        inline = self.heading.measure("Triggered actions") + self.count.winfo_reqwidth() + 38 <= width
        self.count.grid(row=0 if inline else 1, column=1 if inline else 0,
                        sticky="e" if inline else "w", padx=10, pady=(0, 0 if inline else 5))
        self.header.configure(wraplength=max(60, width-22-(self.count.winfo_reqwidth()+20 if inline else 0)))

    def layout(self):
        width = self.page.winfo_width()
        if width <= 1:
            return
        compact = width < 1320
        panel_width = min(434, max(315, round(width * .19)))
        self.rail.configure(width=panel_width)
        mode_changed = self.compact != compact
        if mode_changed:
            self.rail.pack_forget()
            self.rail.place_forget()
            self.expanded = False
            self.compact = compact
        if compact:
            if mode_changed:
                self.toggle.pack(side="right", padx=(0, 6), after=self.emergency)
            if self.expanded:
                self.rail.place(relx=1, y=0, anchor="ne", width=min(width, 434), relheight=1)
                self.rail.lift()
        elif mode_changed:
            self.toggle.pack_forget()
            self.rail.pack(side="right", fill="y", before=self.dashboard_scroll)
        self.update_caption()

    def toggle_compact(self):
        self.expanded = not self.expanded
        if not self.expanded:
            self.rail.place_forget()
        self.layout()

    def update_caption(self):
        count = len(self.rows or ())
        self.toggle.configure(text="Hide list" if self.expanded else f"Action list ({count})")
        self.count.configure(text=f"{count} action" if count == 1 else f"{count} actions")
        self.fit_header(self.header.master.winfo_width())

    def set_scroll(self, first, last):
        self.scroll.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scroll.pack_forget()
        elif not self.scroll.winfo_manager():
            self.scroll.pack(side="right", fill="y", before=self.canvas)

    def resize_content(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        for _, _, title, detail in self.cards:
            title.configure(wraplength=max(60, event.width - 54))
            detail.configure(wraplength=max(60, event.width - 54))

    def new_card(self, index, row, before=None):
        _, _, border, paper = COLORS[row.state]
        card = tk.Frame(self.stack, bg=paper, highlightbackground=border, highlightthickness=1)
        card.pack(fill="x", padx=10, pady=(10, 0), before=before)
        number = tk.Label(card, text=f"{index + 1:02}", font=self.small, bg=paper, fg="#bbcad1")
        number.grid(row=0, column=0, sticky="w", padx=(12, 0), pady=(8, 0))
        status = tk.Label(card, font=self.small, bg=paper)
        status.grid(row=0, column=1, sticky="e", padx=(0, 6), pady=(8, 0))
        card.columnconfigure(1, weight=1)
        dismiss = ttk.Button(card, name="dismiss", style="Remove.TButton", width=2,
                             command=lambda: self.dismiss(index, row))
        dismiss.grid(row=0, column=2, sticky="e", padx=(0, 8), pady=(8, 0))
        icon_hint(dismiss, f"Remove {TITLES[row.key]} from the action list", self.small, glyph="×")
        wrap = max(60, self.canvas.winfo_width() - 54)
        title = tk.Label(card, text=TITLES[row.key], font=self.title, fg="#edf4f7",
                         bg=paper, justify="left", anchor="w", wraplength=wrap)
        title.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12)
        detail = tk.Label(card, font=self.body, bg=paper, fg="#c1d0d8", justify="left",
                          anchor="w", wraplength=wrap)
        detail.grid(row=2, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 10))
        return card, status, title, detail

    def render(self, rows, retryable):
        if rows == self.rows and retryable == self.retryable:
            return
        old = self.rows or ()
        previous_retryable = self.retryable
        self.retryable = retryable
        self.rows = rows
        self.update_caption()
        if rows:
            self.empty.pack_forget()
        elif not self.empty.winfo_manager():
            self.empty.pack(fill="x", padx=12, pady=14)
        while len(self.cards) > len(rows):
            self.cards.pop()[0].destroy()
        for index, row in enumerate(rows):
            if index >= len(self.cards):
                self.cards.append(self.new_card(index, row))
            elif row.id != old[index].id:
                previous = self.cards[index][0]
                self.cards[index] = self.new_card(index, row, before=previous)
                previous.destroy()
            elif (index < len(old) and row == old[index] and
                  (row.state != "Queued" or not index or rows[index-1].key == old[index-1].key) and
                  (row.key in retryable) == (row.key in previous_retryable)):
                continue
            card, status, title, detail = self.cards[index]
            symbol, ink, border, paper = COLORS[row.state]
            if index >= len(old) or row.id != old[index].id or row.state != old[index].state:
                card.configure(bg=paper, highlightbackground=border)
                for child in card.winfo_children():
                    if isinstance(child, tk.Label):
                        child.configure(bg=paper)
                status.configure(text=f"{symbol}  {row.state}", fg=ink)
                title.configure(text=TITLES[row.key])
                card.children["dismiss"].state(["disabled" if row.state == "Stopping" else "!disabled"])
            message = row.detail
            if row.state == "Queued" and index:
                message = f"Starts after {TITLES[rows[index - 1].key]}"
            detail.configure(text=message)
            button = card.children.get("retry")
            if row.state in ("Failed", "Stopped", "Cancelled") and row.key in retryable:
                if button is None:
                    button = ttk.Button(card, name="retry", style="Compact.TButton",
                                        command=lambda position=index, expected=row: self.retry(position, expected))
                    button.grid(row=3, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 10))
                button.configure(text="Run now" if row.state == "Cancelled" else "Retry")
            elif button is not None:
                button.destroy()

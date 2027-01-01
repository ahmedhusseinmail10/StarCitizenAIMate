"""Local Tk preferences. Independent files keep concurrent edits to different settings separate."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


DEFAULT_WAKE_NAME = "AIMate"
READY_OUTLINE = "#79bdb0"


def wake_name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 40:
        raise ValueError("Enter a name with 1–40 characters.")
    if not value.isprintable() or not any(c.isalnum() for c in value):
        raise ValueError("Use a readable name with at least one letter or number.")
    return value.strip()


def store_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def load_setting(path, validate, default):
    try:
        return validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return default


# Registry keys also identify rows. Additional rows separate distinct product requests.
GROUPS = {
    "General": (
        ("activity", "Keep Active", "Experimental: one tiny mouse nudge after 60 idle seconds with game focus. AFK effect unverified."),
    ),
    "Party & Missions": (
        ("mission", "Auto Accept Shared Missions", "Press [ once when the center title reads CONTRACT SHARED."),
        ("party", "Accept Party Invitation", "Focus the game within 5 seconds of this action starting to accept one visible invitation."),
        ("mission_track", "Mission Progress", "Track the current mission."),
    ),
    "Voice": (
        ("voice", "Wake Word", "Listen for your chosen wake name."),
        ("voice_commands", "Voice Commands", "Recognize spoken requests."),
    ),
    "Mining": (
        ("laser_on", "Laser On", "Activate the mining laser."),
        ("laser_off", "Laser Off", "Switch off the mining laser."),
        ("power_up", "Power Up", "Increase mining power."),
        ("power_down", "Power Down", "Decrease mining power."),
        ("mining_seat", "Enter Station", "Take the mining operator seat."),
        ("mining_exit", "Leave Station", "Exit the mining seat."),
    ),
    "Crew & Boarding": (
        ("follow", "Follow Me", "Follow the player on foot."),
        ("hold_position", "Stop Here", "Hold position on request."),
        ("hangar", "Meet in Hangar", "Come to the player's hangar."),
        ("approach", "Approach Ship", "Walk toward a selected ship."),
        ("board_ship", "Board Ship", "Live Perseus trial. Start on foot facing the named ship in the XL hangar. Approach, ride the lift, then walk inside."),
        ("board_lower_turret", "Board Lower Turret", "Route in training. Begin where Board Ship finishes inside the RSI Perseus."),
        ("board_upper_turret", "Board Upper Turret", "Start at the ladder beside LOWER DECK in the Perseus. Climb to the catwalk and go through TORPEDO BAY to the upper turret."),
        ("exit_ship", "Leave Ship", "Exit the current ship."),
    ),
    "Turrets & Combat": (
        ("turret_seat", "Find Turret", "Reach the assigned turret."),
        ("enter_turret", "Enter Turret", "Take the turret seat."),
        ("exit_turret", "Exit Turret", "Hold Y to leave the Perseus turret and confirm you are back on foot."),
        ("turret", "Turret Control", "Operate the assigned turret."),
        ("engage", "Engage Target", "Fire on a designated target."),
        ("cease", "Cease Fire", "Stop firing on request."),
        ("track", "Track Target", "Track a designated target."),
        ("weapons", "Weapon Setup", "Configure the assigned weapons."),
    ),
    "Flight": (
        ("pilot_seat", "Pilot Seat", "Take the pilot seat."),
        ("travel", "Station Travel", "Pilot between stations."),
    ),
}


AUTO_PROMPTS = {"mission": "shared_mission"}


def restore_enabled_features(path, actions):
    """Consume the clean-close selection before arming the live controllers."""
    try:
        enabled = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    if type(enabled) is bool:  # Older releases stored only the mission switch.
        enabled = ["mission"] if enabled else []
    if not isinstance(enabled, list) or any(
            not isinstance(key, str) or key not in ("activity", "party", *AUTO_PROMPTS) for key in enabled):
        raise ValueError("Invalid saved feature selection")
    try:
        path.unlink()
    except FileNotFoundError:
        return  # Another instance already consumed this preference.
    if "activity" in enabled:
        actions.keep_active(True)
        if not actions.activity:
            return  # Starting the keyboard listener failed and stopped the session.
    for key, label in AUTO_PROMPTS.items():
        if key in enabled and actions.detector is not None and label not in actions.auto:
            actions.toggle_auto(label)
            if label not in actions.auto:
                return


def save_enabled_features(path, reason, enabled):
    enabled = set(enabled).intersection(("activity", *AUTO_PROMPTS))
    if reason == "window_closed" and enabled:
        store_json(path, sorted(enabled))
    else:
        path.unlink(missing_ok=True)


CONTINUOUS = {"activity", *AUTO_PROMPTS, "mission_track", "voice", "voice_commands"}


def icon_hint(button, description, small_font, glyph=None):
    import tkinter as tk
    from tkinter import ttk
    import sys
    timer = tip = None
    reason = ""

    def describe(name, unavailable=""):
        nonlocal description, reason
        description, reason = name, unavailable
        button.configure(text=name if glyph is None else glyph)
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.SetWindowTextW(ctypes.c_void_p(button.winfo_id()),name)
        if tip is not None:
            tip.winfo_children()[0].configure(text=caption())

    def caption():
        return description + (" · "+(reason or "Unavailable") if button.instate(["disabled"]) else "")

    describe(description)
    def hide(event=None):
        nonlocal timer,tip
        if timer is not None:
            button.after_cancel(timer)
            timer = None
        if tip is not None:
            tip.destroy()
            tip = None

    def show():
        nonlocal timer,tip
        timer = None
        if not button.winfo_viewable():
            return
        tip = tk.Toplevel(button,name="hint",takefocus=False)
        tip.withdraw()
        tip.overrideredirect(True)
        ttk.Label(tip,text=caption(),font=small_font,padding=(7,4),
                  background="#deeee9",foreground="#16272a").pack()
        tip.update_idletasks()
        x = min(button.winfo_rootx(),button.winfo_screenwidth()-tip.winfo_reqwidth())
        y = button.winfo_rooty()+button.winfo_height()+2
        if y+tip.winfo_reqheight()>button.winfo_screenheight():
            y = button.winfo_rooty()-tip.winfo_reqheight()-2
        tip.geometry(f"+{max(0,x)}+{max(0,y)}")
        tip.deiconify()

    def schedule(event):
        nonlocal timer
        hide()
        timer = button.after(400,show)

    for event in ("<FocusIn>","<Enter>"):
        button.bind(event,schedule,add="+")
    for event in ("<FocusOut>","<Leave>","<ButtonPress>","<KeyPress>","<Unmap>","<Destroy>"):
        button.bind(event,hide,add="+")

    return describe

def build_settings(panel, canvas, prefs, normal, heading, row_title, compact, phrase_font, refresh, indicators,
                   scale, apply_scale, notice, actions, schedule, logo_path, routes,
                   trigger_action=None, active_action=lambda: None, action_pending=lambda key: False,
                   releasing_action=lambda: False):
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image, ImageDraw, ImageTk

    surface = "#202a34"
    muted = "#afbfca"
    cream, sage = surface, surface
    card_states = {}
    style = ttk.Style(panel)
    sidebar = ttk.Frame(panel)
    sidebar.columnconfigure(0, weight=1)
    with Image.open(logo_path) as source:
        source.thumbnail((480, 480), Image.Resampling.LANCZOS)
        full_logo = source.copy()
    brand = tk.Frame(panel, name="brand", bg="#1a252f", highlightthickness=1,
                     highlightbackground="#455462", takefocus=False)
    logo_label = tk.Label(brand, name="logo", bg="#1a252f", bd=0, padx=0, pady=0,
                          highlightthickness=0, takefocus=False)
    logo_label.image = None
    logo_label.place(relx=.5, rely=.5, anchor="center")
    brand.grid(row=0, column=0, sticky="nw", padx=5, pady=(0,10))
    style.configure("Surface.TFrame", background=surface)
    style.configure("Switch.TCheckbutton", background=cream,foreground="#f4eff3", font=normal)
    style.layout("Switch.TCheckbutton", style.layout("Scaled.TCheckbutton"))
    style.map("Switch.TCheckbutton", background=[("disabled",sage),("focus","#584d60"),("active",cream)],
              foreground=[("disabled","#bbc3cc")])
    name_path = prefs.with_suffix(".wake-name.json")
    activity_on = tk.BooleanVar(panel,False)
    activity_text = tk.StringVar(panel,"Off")
    turret_info = tk.StringVar(panel)
    stop_captions = {
        "party": "Cancel Accept Party Invitation",
        "board_ship": "Stop live boarding",
        "board_lower_turret": "Stop Board Lower Turret",
        "board_upper_turret": "Stop Board Upper Turret",
        "exit_turret": "Stop Exit Turret",
    }

    def toggle_activity():
        actions.keep_active(activity_on.get())
        refresh()
        schedule()
    auto_feedback = tk.StringVar(panel)
    party_feedback = tk.StringVar(panel)
    auto_switches = {key: tk.BooleanVar(panel, False) for key in AUTO_PROMPTS}
    def toggle_auto(label):
        actions.toggle_auto(label)
        refresh()
        schedule()

    off, on, locked = (tk.PhotoImage(master=panel) for _ in range(3))
    indicators.extend(((off,False,False),(on,True,False),(locked,False,True)))
    sections = {}
    section_labels = {}
    split_label_parents = set()
    headers = {}
    tile_sets = {}
    controls = {}
    active_widgets = []
    live_keys_by_section = {}
    def section(title):
        name = title.lower().replace(" & ", "_").replace(" ", "_")
        box = tk.Frame(panel, name=name, background="#1a252f", highlightthickness=1,
                       highlightbackground="#665564", padx=0, pady=0)
        header = tk.Frame(box, background="#534451")
        header.pack(fill="x")

        heading_label = ttk.Label(header, text=title, font=heading, background="#534451",
                                  foreground="#eaf3f5",wraplength=200)
        heading_label.pack(fill="x", padx=10, pady=5)
        headers[box] = heading_label
        body = tk.Frame(box, background="#524853")
        body.pack(fill="x")
        tile_sets[box] = (body, [])
        sections[title] = box
        return box

    def label(parent, text, *, face=normal, paper=surface, **kwargs):
        widget = ttk.Label(parent, text=text, background=paper, font=face, wraplength=220, **kwargs)
        widget.pack(anchor="w", fill="x")
        section_labels[box].append(widget)
        return widget

    from runtime_phrases import parse_phrases, read_phrases, remove_phrase, save_phrases
    import sqlite3
    phrase_path = prefs.with_suffix(".voice-phrases.sqlite3")
    names = {key: name for rows in GROUPS.values() for key,name,_ in rows}
    summaries = {}
    cells = {}
    descriptions = {}
    for style_name in ("PlayIcon.TButton","VoiceIcon.TButton","Running.TButton"):
        style.configure(style_name,font=compact,padding=(7,3),anchor="w")
    style.configure("Running.TButton",background="#753a4b")
    style.map("PlayIcon.TButton",background=[("focus","#544b59"),("active","#4c4653")])
    style.configure("VoiceIcon.TButton",background="#443c49")
    style.configure("PartyAction.TButton", padding=(6, 4))
    style.map("PartyAction.TButton",background=[("focus","#544b59"),("active","#4c4653")])
    style.configure("Active.PartyAction.TButton", background="#882b3b")
    style.map("Active.PartyAction.TButton", background=[("pressed","#a9394b"),("active","#a9394b"),("!disabled","#882b3b")])
    style.map("TButton",foreground=[("disabled","#a5adb7")],background=[("disabled","#303943"),("active","#4c4653")])
    editors = {}
    add_buttons = {}
    action_icons = {}

    def update_action_icons():
        size = max(18, compact.metrics("linespace"))
        if not action_icons or action_icons["play"].width() != size:
            for kind in ("play", "stop", "mic"):
                icon = Image.new("RGBA", (64, 64))
                draw = ImageDraw.Draw(icon)
                color = "#eef5f6"
                if kind == "mic":
                    draw.rounded_rectangle((23, 5, 41, 37), radius=9, fill=color)
                    draw.arc((16, 15, 48, 45), 0, 180, fill=color, width=5)
                    draw.line((32, 44, 32, 55), fill=color, width=5)
                    draw.line((21, 56, 43, 56), fill=color, width=5)
                elif kind == "play":
                    draw.polygon(((17, 8), (54, 32), (17, 56)), fill=color)
                else:
                    draw.rounded_rectangle((13, 13, 51, 51), radius=3, fill=color)
                action_icons[kind] = ImageTk.PhotoImage(icon.resize((size, size), Image.Resampling.LANCZOS), master=panel)
        active = active_action()
        for key in ("party", *routes):
            running = key == active
            controls[key].configure(image=action_icons["stop" if running else "play"], compound="image",
                                    style="Active.PartyAction.TButton" if running else "PartyAction.TButton")
            add_buttons[key].configure(image=action_icons["mic"], compound="image")

    flows = {}
    ink = "#c1d4d7"
    backing = "#27303a"

    def arrange(flow):
        width = max(60,flow.winfo_width())
        x = y = line_height = 0
        for text, cross, comma in flows[flow]:
            extra = cross.winfo_reqwidth()+comma.winfo_reqwidth()+3
            text.configure(wraplength=max(24,width-extra-3))
            length = text.winfo_reqwidth()+extra
            if x and x+length > width:
                x,y,line_height = 0,y+line_height+2,0
            height = max(w.winfo_reqheight() for w in (text,cross,comma))
            for widget in (text,cross,comma):
                widget.place(x=x,y=y+(height-widget.winfo_reqheight())//2)
                x += widget.winfo_reqwidth()
            x += 3
            line_height = max(line_height,height)
        flow.configure(height=y+line_height)

    def remove(key,phrase):
        try:
            remove_phrase(phrase_path,key,phrase)
        except (OSError,sqlite3.Error):
            notice.set("Could not remove this phrase.")
            return
        update_summaries()
        add_buttons[key].focus_set()

    def update_summaries():
        try:
            phrases = read_phrases(phrase_path)
        except (OSError,sqlite3.Error):
            notice.set("Could not read saved phrases.")
            return
        flows.clear()
        for key,flow in summaries.items():
            for child in flow.winfo_children():
                child.destroy()
            flow.pack_forget()
            if not phrases.get(key):
                continue
            flow.pack(fill="x",padx=(12,9),pady=(3,2))
            flows[flow] = []
            for i,phrase in enumerate(phrases[key]):
                text = ttk.Label(flow,text=phrase,font=phrase_font,background=backing,foreground=ink)
                cross = ttk.Button(flow,text="×",width=0,style="Remove.TButton",
                                   command=lambda k=key,p=phrase: remove(k,p))
                cross.bind("<FocusIn>",lambda e: reveal(e),add="+")
                comma = ttk.Label(flow,text="," if i+1<len(phrases[key]) else "",
                                  font=phrase_font,background=backing,foreground=ink)
                flows[flow].append((text,cross,comma))
            arrange(flow)
    def edit_phrases(key):
        if key in editors:
            editors[key].lift()
            return
        try:
            original = read_phrases(phrase_path).get(key,[])
        except (OSError,sqlite3.Error):
            notice.set("Cannot open saved phrases.")
            return
        win = tk.Toplevel(panel,name="phrases_"+key)
        editors[key] = win
        win.title(names[key]+" · Voice commands")
        win.transient(panel.winfo_toplevel())
        frame = ttk.Frame(win,padding=12)
        frame.pack(fill="both",expand=True)
        wrap = max(280, min(normal.measure("M")*31, win.winfo_screenwidth()-100))
        frame.columnconfigure(1,weight=1)
        ttk.Label(frame,text=names[key],font=heading,wraplength=wrap).grid(
            row=0,column=0,columnspan=2,sticky="w")
        ttk.Label(frame,text="Add phrases separated by commas. Saving does not enable listening.",
                  wraplength=wrap).grid(row=1,column=0,columnspan=2,sticky="w",pady=(4,8))
        field = ttk.Entry(frame,name="phrases",font=normal,width=16)
        field.grid(row=2,column=0,columnspan=2,sticky="ew")
        error = ttk.Label(frame,name="validation",wraplength=wrap,foreground="#ffcba0")
        error.grid(row=3,column=0,columnspan=2,sticky="ew",pady=(6,10))

        def fit_dialog():
            # A user-sized Windows toplevel need not grow when its requested size
            # changes. Keep enough client area for the measured message and actions.
            win.update_idletasks()
            win.minsize(frame.winfo_reqwidth(),frame.winfo_reqheight())

        def show_error(message):
            error.configure(text=message)
            fit_dialog()
        def close():
            editors.pop(key,None)
            win.destroy()
            add_buttons[key].focus_set()
        def commit(event=None):
            try:
                added = parse_phrases(field.get())
                if not added:
                    raise ValueError("Enter a voice phrase.")
                save_phrases(phrase_path,key,original,", ".join(original+added))
            except ValueError as exc:
                show_error(str(exc))
                return
            except (OSError,sqlite3.Error):
                show_error("Could not save phrases. Your edits are still here.")
                return
            update_summaries()
            close()
        ttk.Button(frame,text="Add",command=commit,width=0).grid(row=4,column=0,sticky="w")
        ttk.Button(frame,text="Cancel",command=close,width=0).grid(row=4,column=1,sticky="w",padx=6)
        frame.bind("<Configure>",lambda e: win.minsize(frame.winfo_reqwidth(),frame.winfo_reqheight()))
        fit_dialog()
        field.bind("<Return>",commit)
        win.protocol("WM_DELETE_WINDOW",close)
        # The editor is modeless. Escape retains the runtime Stop shortcut here too.
        win.bind("<Escape>",lambda event: panel.winfo_toplevel().event_generate("<Escape>"))
        field.focus_force()
    order = ("General", "Party & Missions", "Voice", "Mining", "Flight",
             "Crew & Boarding", "Turrets & Combat")
    for title in order:
        rows = GROUPS[title]
        box = section(title)
        section_labels[box] = []
        for key, short, description in rows:
            body, tiles = tile_sets[box]
            cell = tk.Frame(body,name="slot_"+key,background=backing,
                            highlightthickness=2,highlightbackground=backing,highlightcolor=backing)
            paper = surface
            row = tk.Frame(body,name=key,background=paper)
            row.pack(in_=cell,fill="both",expand=True,ipady=1)
            cells[row] = cell
            tiles.append(row)
            available = key == "activity" and actions is not None
            if (key in AUTO_PROMPTS or key == "party") and actions:
                available = actions.detector is not None
            if actions and (key in AUTO_PROMPTS or key in ("party", "activity") or key in routes):
                live_keys_by_section.setdefault(box, []).append(key)
            if key in CONTINUOUS:
                button = ttk.Checkbutton(row, name="switch", style="Switch.TCheckbutton",
                                         compound="left", takefocus=available)
                if key == "activity" and available:
                    button.configure(variable=activity_on,command=toggle_activity,text=" On",
                                     image=[str(off),"selected",str(on)])
                    active_widgets.append(button)
                elif key in AUTO_PROMPTS and available:
                    button.configure(variable=auto_switches[key], command=lambda label=AUTO_PROMPTS[key]: toggle_auto(label),
                                     text=" Off", image=[str(off),"selected",str(on)])
                    active_widgets.append(button)
                else:
                    button.configure(text=" Off", image=str(locked))
                    button.state(["disabled"])
                button.pack(side="bottom", anchor="w", padx=9,pady=(1,5))
            else:
                bar = tk.Frame(row,background=paper)
                bar.pack(side="bottom",fill="x",padx=9,pady=(2,6))
                add = ttk.Button(row,name="add",text=f"Add voice phrase for {short}",
                                 width=0,style="VoiceIcon.TButton",
                                 command=lambda k=key: edit_phrases(k))
                add.pack(in_=bar,anchor="w",pady=(1,0))
                command = None
                if trigger_action and (key in routes or (key == "party" and actions)):
                    command = lambda k=key: trigger_action(k)
                button = ttk.Button(row,name="trigger",text=f"Run {short}",width=0,takefocus=bool(command),
                                    style="PlayIcon.TButton",command=command)
                button.pack(in_=bar,before=add,anchor="w",pady=(0,2))
                if key == "party" or key in routes:
                    button.configure(style="PartyAction.TButton")
                    add.configure(style="PartyAction.TButton")
                    button.pack_configure(side="left", padx=(0,6))
                    add.pack_configure(side="left")
                if command is None:
                    button.state(["disabled","user1"])
                    add.state(["user1"])
                descriptions[key] = icon_hint(button,str(button.cget("text")),compact)
                if command is not None:
                    active_widgets.append(button)
                icon_hint(add,str(add.cget("text")),compact)
                add_buttons[key] = add
                flow = tk.Frame(cell,name="phrases",background=backing)
                summaries[key] = flow
                flow.bind("<Configure>",lambda e: arrange(e.widget) if e.widget in flows else None)
                active_widgets.append(add)
            copy = tk.Frame(row,background=paper)
            copy.pack(side="top", fill="x", padx=9,pady=(5,1))
            if key in ("activity", "party") or key in AUTO_PROMPTS:
                split_label_parents.add(copy)
            if key not in CONTINUOUS or not available:
                badge = tk.Label(copy,font=phrase_font,text="Unavailable",background="#36404a",
                                 foreground="#c7ccd2",padx=5,pady=1)
                badge.pack(anchor="w",pady=(0,4))
                card_states[key] = badge
            title_label = label(copy, short, face=row_title, paper=paper, foreground="#f4eff3")
            if key in card_states:
                title_label.pack_configure(before=badge)
            if actions and key == "mission":
                description = "Press [ once for CONTRACT SHARED. Remembers On when you close the app."
            if key=="board_lower_turret" and key in routes:
                label(copy, "", face=compact, paper=paper, foreground="#c0c9d3", textvariable=turret_info)
            else:
                label(copy, description, face=compact, paper=paper, foreground="#c0c9d3")
            if actions and key == "mission":
                label(copy, "", textvariable=auto_feedback, face=compact, paper=paper, foreground="#c0c9d3")
            if actions and key == "party":
                label(copy, "", textvariable=party_feedback, face=compact, paper=paper, foreground="#c0c9d3")
            if key == "activity" and actions:
                label(copy,"",textvariable=activity_text,paper=paper,foreground="#c0c9d3")
            controls[key] = button

        if title == "General":
            display = ttk.Frame(box, name="display", style="Surface.TFrame", padding=(14,9))
            split_label_parents.add(display)
            label(display, "Text size (%)")
            def scale_changed(raw):
                value = int(raw)
                if value != int(scale.get()):
                    scale.set(str(value))
                    apply_scale(True)
            selector = tk.Scale(display, from_=100, to=250, resolution=25, orient="horizontal",
                                takefocus=True, command=scale_changed, font=normal, borderwidth=0,
                                background=surface, foreground="#eff6f8", troughcolor="#101820",
                                highlightbackground=surface, highlightcolor="#82ddc9",
                                activebackground="#82ddc9", sliderrelief="raised")
            selector.set(int(scale.get()))
            selector.pack(fill="x", pady=(4,0))
            active_widgets.append(selector)
        if title == "Voice":
            voice = ttk.Frame(box, name="name_setting", style="Surface.TFrame", padding=(14,9))
            voice.pack(fill="x",padx=3,pady=(6,3))
            label(voice,"Wake name")
            name = tk.StringVar(panel,load_setting(name_path,wake_name,DEFAULT_WAKE_NAME))
            entry = ttk.Entry(voice,name="wake_name",textvariable=name,font=normal,width=1)
            entry.pack(fill="x",pady=4)
            message = tk.StringVar(panel,"Saved locally. Listening is unavailable.")
            def save_name(event=None):
                try:
                    value = wake_name(name.get())
                    store_json(name_path,value)
                except ValueError as exc:
                    message.set(str(exc))
                except OSError:
                    message.set("Could not save the wake name.")
                else:
                    name.set(value)
                    message.set(f"Saved {value}. Listening is unavailable.")
            save = ttk.Button(voice,name="save_name",text="Save name",command=save_name)
            save.pack(anchor="w",pady=4)
            entry.bind("<Return>",save_name)
            label(voice,"",name="name_feedback",textvariable=message,foreground=muted)
            active_widgets.extend((entry,save))
    update_summaries()
    def update_category_outlines():
        thickness = round(6 * int(scale.get()) / 100)
        for category, keys in live_keys_by_section.items():
            # Only wired live features enter this collection. A temporary capture
            # lock disables its switches without removing the category's support.
            supported = ("activity" in keys or any(key in routes and (routes[key].running or routes[key].available) for key in keys)
                         or (any(key in AUTO_PROMPTS or key=="party" for key in keys) and actions.detector is not None))
            edge = READY_OUTLINE if supported else "#665564"
            category.configure(highlightthickness=thickness if supported else 1,
                               highlightbackground=edge,highlightcolor=edge)
        return thickness

    def reflect_actions():
        active = active_action()
        waiting = {key for key in ("party", *routes) if action_pending(key)}
        route_running = any(route.running for route in routes.values())
        releasing = releasing_action()

        def action_hint(key):
            if active == key:
                suffix = " and queued actions" if waiting else ""
                return stop_captions[key] + suffix
            if key in waiting:
                return f"{names[key]} is queued"
            if not active and key == "board_ship":
                return "Start live Perseus boarding"
            return f"Queue {names[key]}" if active else f"Run {names[key]}"

        if actions:
            activity_on.set(actions.activity)
            controls["activity"].configure(text=" On" if actions.activity else " Off")
            activity_text.set("On · paused during game action" if actions.activity and route_running
                              else actions.activity_status)
            pending = actions.capture_label is not None
            allowed = actions.detector is not None and not pending
            for key, label_name in AUTO_PROMPTS.items():
                auto_switches[key].set(label_name in actions.auto)
                controls[key].configure(text=" On" if auto_switches[key].get() else " Off")
                controls[key].state(["!disabled" if allowed else "disabled"])
            party_button = controls["party"]
            queued = "party" in waiting
            party_allowed = bool(trigger_action and not releasing and (active == "party" or (
                allowed and not queued and (not route_running or active is not None))))
            party_button.state(["!disabled" if party_allowed else "disabled"])
            party_button.configure(takefocus=party_allowed)
            reason = "Releasing game controls" if releasing else "Already in the action list" if queued else ""
            descriptions["party"](action_hint("party"), reason)
            party_feedback.set("" if actions.party_command_status == "Ready" else actions.party_command_status)
            if queued:
                card_states["party"].configure(text="Queued", background="#36404a", foreground="#e1eaf0")
            elif actions.party_pending:
                card_states["party"].configure(text="Waiting", background="#882b3b", foreground="#fff3f3")
            elif allowed:
                card_states["party"].configure(text="Ready", background="#c5d9ce", foreground="#295049")
            else:
                card_states["party"].configure(text="Unavailable", background="#36404a", foreground="#c7ccd2")
            selected = ", ".join(sorted(actions.auto))
            auto_feedback.set(" · ".join(filter(None, (f"Automatic: {selected or 'off'}", actions.auto_status, actions.log_error))))

        for key,route in routes.items():
            busy = active == key
            queued = key in waiting
            available = route.running or route.available
            can_trigger = not (actions.auto or actions.capture_label is not None) and (
                active is not None or not (route_running or actions.party_pending))
            allowed = bool(trigger_action and not releasing and (busy or (available and not queued and can_trigger)))
            button = controls[key]
            button.state(["!disabled" if allowed else "disabled"])
            button.configure(takefocus=allowed)
            reason = "Already in the action list" if queued else "Another game action is running"
            if releasing:
                reason = "Releasing game controls"
            descriptions[key](action_hint(key), reason if available and not allowed else "")
            if key=="board_lower_turret":
                turret_info.set("Begin where Board Ship finishes inside the RSI Perseus. Follow the two doors to the lower turret seat."
                                if available else "Route in training. Begin where Board Ship finishes inside the RSI Perseus.")
            if busy and releasing:
                state,tint,ink = "Releasing controls","#36404a","#e1eaf0"
            elif busy:
                state,tint,ink = "Running","#882b3b","white"
            elif queued:
                state,tint,ink = "Queued","#36404a","#e1eaf0"
            elif not available:
                state,tint,ink = "Unavailable","#36404a","#c7ccd2"
            else:
                arrived = {"board_ship": "Boarded", "board_lower_turret": "Seated",
                           "board_upper_turret": "Seated", "exit_turret": "Exited"}[key]
                state,tint,ink = arrived if route.boarded is True else "Experimental","#c5d9ce","#295049"
            card_states[key].configure(text=state,background=tint,foreground=ink)
        if routes:
            reserved_for_route = route_running or not waiting.isdisjoint(routes)
            controls["activity"].state(["disabled" if reserved_for_route else "!disabled"])
            if reserved_for_route:
                for key in AUTO_PROMPTS:controls[key].state(["disabled"])
        update_action_icons()
        update_category_outlines()

    def scroll_to(widget):
        top = widget.winfo_rooty()-panel.winfo_rooty()
        canvas.yview_moveto(max(0,top-8)/max(panel.winfo_height(),1))

    def reveal(event):
        widget = event.widget
        top = widget.winfo_rooty()-canvas.winfo_rooty()
        if top < 0 or top+widget.winfo_height() > canvas.winfo_height():
            scroll_to(widget)

    for widget in active_widgets:
        widget.bind("<FocusIn>",reveal,add="+")

    def arrange_section(box, available_width, wide):
        body, tiles = tile_sets[box]
        general = box is sections["General"]
        if general:
            body.pack_configure(fill="both" if wide else "x", expand=wide)
            body.rowconfigure(0, weight=int(wide))
        paired = general or box is sections["Party & Missions"]
        # Each half needs space for its text and the General slider at this scale.
        min_half = max(180, 4 * normal.metrics("linespace") + 16)
        split = paired and wide and available_width >= 2 * min_half
        half_wrap = max(80, available_width // 2 - 16)
        headers[box].configure(wraplength=available_width)
        for widget in section_labels[box]:
            wrap = half_wrap if split and widget.master in split_label_parents else available_width
            widget.configure(wraplength=wrap)

        if not paired:
            for tile in tiles:
                cells[tile].pack(fill="x", pady=(0,2))
            return

        body.columnconfigure(0, weight=1, uniform="features" if split else "")
        body.columnconfigure(1, weight=int(split), uniform="features" if split else "")
        columns = 2 if split else 1
        for index, tile in enumerate(tiles):
            row, col = divmod(index, columns)
            span = columns if tile.winfo_name() == "mission_track" else 1
            cells[tile].grid(row=row, column=col, columnspan=span, sticky="nsew", pady=(0,2))
        if general:
            display.grid(in_=body, row=0 if split else 1, column=1 if split else 0,
                         sticky="nsew", padx=3, pady=3)

    # Below the top row, the right column scrolls with the board but its card
    # heights are independent of the wide Party & Missions card on the left.
    wide_positions = {
        # container, row, column, column span, row span
        "General":          (panel,   0, 1, 2, 1),
        "Party & Missions": (panel,   1, 0, 2, 1),
        "Voice":            (sidebar, 0, 0, 1, 1),
        "Mining":           (panel,   2, 0, 1, 2),
        "Flight":           (panel,   2, 1, 1, 1),
        "Crew & Boarding":  (sidebar, 1, 0, 1, 1),
        "Turrets & Combat": (panel,   3, 1, 1, 1),
    }
    last = None
    def reflow(event=None):
        nonlocal last
        width = max(1, panel.winfo_width()-24)
        line = normal.metrics("linespace")
        layout = (width,line,scale.get())
        if layout == last:
            return
        last = layout
        update_action_icons()
        gutter = 10
        minimum = max(430, normal.measure("MMMMMMMMMM") + 52)
        count = max(1, min(3, width // minimum))
        # In a stacked layout the logo shares the viewport with the controls below it.
        slot = width // count - gutter if count > 1 else width // 3
        side = max(1, min(round(420 * int(scale.get()) / 175), slot))
        brand.configure(width=side, height=side)
        logo_width = max(1, round(side * .74))
        if logo_label.image is None or logo_label.image.width() != logo_width:
            logo_height = max(1, round(full_logo.height * logo_width / full_logo.width))
            logo = full_logo.resize((logo_width, logo_height), Image.Resampling.LANCZOS)
            logo_label.image = ImageTk.PhotoImage(logo, master=panel)
            logo_label.configure(image=logo_label.image)
        widths = [width]
        if count > 1:
            first_width = min(width // count, max(minimum, side + gutter))
            other_width = (width - first_width) // (count - 1)
            widths = [first_width] + [other_width] * (count - 1)
            widths[-1] += width - sum(widths)
        for i in range(3):
            panel.columnconfigure(i, minsize=widths[i] if i < count else 0,
                                  weight=int(i == count - 1))
        if count == 3:
            sidebar.grid(row=1, column=2, rowspan=3, sticky="new")
        else:
            sidebar.grid_remove()
        thickness = update_category_outlines()
        for index, (title, box) in enumerate(sections.items(), start=1):
            if count == 3:
                parent, row, col, span, rows = wide_positions[title]
                card_width = widths[2] if parent is sidebar else sum(widths[col:col+span])
            else:
                row, col = divmod(index, count)
                parent, span, rows = panel, 1, 1
                card_width = widths[col]
            box.grid(in_=parent, row=row, column=col, columnspan=span, rowspan=rows,
                     sticky="nsew" if count == 3 and row == 0 and parent is panel else "new",
                     padx=5, pady=(0,10))
            outline = 2 * thickness if box in live_keys_by_section else 0
            arrange_section(box, max(80, card_width - 52 - outline), count == 3)
        for style_name in ("PlayIcon.TButton","VoiceIcon.TButton","Running.TButton"):
            style.configure(style_name,wraplength=max(80, min(widths)-72))
        for flow in flows:
            arrange(flow)
        selector.configure(width=max(12,line//2),sliderlength=max(24,line))

    panel.bind("<Configure>",reflow,add="+")
    return list(controls.values()), selector, reflect_actions, reflow

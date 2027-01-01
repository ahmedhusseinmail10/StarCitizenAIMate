"""Boarding replay runtime and interactive AIMate settings."""
from dataclasses import dataclass
from enum import Enum
import math

@dataclass(frozen=True)
class Command:
    key: str
    title: str
    group: str
    implemented: bool = False

COMMANDS = (Command('board_perseus','Board Perseus (simulation)','Crew',True),) + tuple(
    Command(key,title,group) for group, entries in {
        'Crew': [('follow','Follow me'),('hangar','Come to hangar'),('approach','Approach ship'),('exit_ship','Exit ship'),('navigate','Go to location'),('doors','Operate doors and elevators'),('turret_seat','Go to assigned turret'),('enter_turret','Enter turret seat'),('exit_turret','Exit turret seat'),('return_station','Return to station'),('alternate','Alternative entrance')],
        'Combat': [('turret','Operate turret'),('engage','Engage target'),('cease','Cease fire'),('track','Track target'),('weapons','Configure weapons')],
        'Party and missions': [('party','Accept party invitation'),('mission','Accept shared mission'),('mission_track','Track mission progress'),('session','Session monitoring'),('activity','Anti-inactivity')],
        'Mining': [('mining_seat','Enter mining station'),('laser_on','Laser on'),('laser_off','Laser off'),('power_up','Increase mining power'),('power_down','Decrease mining power'),('mining_exit','Exit mining station')],
        'Pilot': [('pilot_seat','Enter pilot seat'),('travel','Station-to-station travel')],
        'Integration': [('voice','Voice and wake word'),('api','Official API integration'),('llm','Local conversation'),('lan','LAN processing'),('updates','Automatic updates')]
    }.items() for key,title in entries)
SHIPS=('RSI Perseus','RSI Polaris','Tiburon','Constellation Mk V Centaurus','Argo MOLE')
class State(str,Enum):
    IDLE='Idle'; SEARCH='Observe ship'; ENTRANCE='Observe entrance'; TRANSIT='Observe boarding'; COMPLETE='Simulated completion'; STOPPED='Stopped'; UNCERTAIN='Stopped: uncertain observation'

class Runtime:
    def __init__(self):
        self.enabled={'board_perseus'}
        self.state=State.IDLE
        self.streak=0
        self.last_time=None
    @property
    def boarding_running(self):
        return self.state in (State.SEARCH,State.ENTRANCE,State.TRANSIT)

    def configure(self,key,enabled):
        if key not in {c.key for c in COMMANDS if c.implemented}: raise ValueError('Command locked')
        if not enabled:
            self.enabled.discard(key); self.stop()
        else: self.enabled.add(key)
    def start(self,key='board_perseus'):
        if key not in self.enabled or key!='board_perseus': raise ValueError('Command unavailable')
        if self.boarding_running: raise ValueError('The Perseus boarding simulation is already running')
        self.state=State.SEARCH; self.streak=0; self.last_time=None
    def stop(self):
        self.state=State.STOPPED; self.streak=0; self.last_time=None
    def observe(self,scores,now):
        if self.state not in (State.SEARCH,State.ENTRANCE,State.TRANSIT): return self.state
        labels=('hangar','ship_exterior','approaching_ship','ship_entrance','interaction_prompt','elevator','boarding','interior')
        try:
            valid=math.isfinite(now) and (self.last_time is None or 0 < now-self.last_time <= 2) and all(math.isfinite(scores[k]) and 0<=scores[k]<=1 for k in labels)
        except (KeyError,TypeError,ValueError): valid=False
        if not valid:
            self.state=State.UNCERTAIN; return self.state
        self.last_time=now
        needed={State.SEARCH:('hangar','ship_exterior'),State.ENTRANCE:('ship_entrance','elevator'),State.TRANSIT:('interior',)}[self.state]
        good=all(scores[k]>=.8 for k in needed)
        if self.state==State.TRANSIT: good=good and scores['boarding']<.5 and scores['hangar']<.5
        self.streak=self.streak+1 if good else 0
        if not good:
            self.state=State.UNCERTAIN
        elif self.streak>=3:
            self.state={State.SEARCH:State.ENTRANCE,State.ENTRANCE:State.TRANSIT,State.TRANSIT:State.COMPLETE}[self.state]; self.streak=0
        return self.state

def preference_path():
    import os
    from pathlib import Path
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'StarCitizenAIMate' / 'runtime-ui.json'

def load_scale(path):
    import json
    try:
        value=json.loads(path.read_text(encoding='utf-8'))['scale']
        if type(value) is int and value in range(100,251,25): return value
    except (OSError, ValueError, KeyError, TypeError): pass
    return 175

def save_scale(path, value):
    from runtime_settings import store_json
    if type(value) is not int or value not in range(100,251,25): raise ValueError('Invalid scale')
    store_json(path, {'scale':value})

def build_ui(root, prefs=None, game_port=None):
    import tkinter as tk
    from tkinter import ttk
    from tkinter import font
    from pathlib import Path
    assets = Path(__file__).resolve().parents[1] / 'assets'
    if root.tk.call('tk', 'windowingsystem') == 'win32':
        root.iconbitmap(default=str(assets / 'StarCitizen-AIMate.ico'))
    prefs=preference_path() if prefs is None else prefs
    feature_pref = prefs.with_suffix(".mission-sharing.json")  # Preserve existing installations.
    from runtime_action_list import ActionList, TITLES
    from runtime_action_queue import ActionQueue
    from runtime_game_actions import GameActions, PartyInvitationSession
    from runtime_settings import AUTO_PROMPTS, restore_enabled_features, save_enabled_features
    actions = GameActions(game_port) if game_port is not None else None
    from runtime_boarding import BoardingSession, ExitTurretSession, LowerTurretSession, UpperTurretSession
    from runtime_game_actions import WindowsGamePort
    routes = {}
    if isinstance(game_port, WindowsGamePort):
        routes = {
            "board_ship": BoardingSession(wait_for_game=True),
            "board_lower_turret": LowerTurretSession(wait_for_game=True),
            "board_upper_turret": UpperTurretSession(wait_for_game=True),
            "exit_turret": ExitTurretSession(wait_for_game=True),
        }
    sessions = {"party": PartyInvitationSession(actions)} if actions is not None else {}
    sessions.update(routes)
    queue = ActionQueue(sessions)
    root.title('SC AIMate' if actions else 'SC AIMate · Offline')
    root.geometry(f'{min(2834,root.winfo_screenwidth()-80)}x{min(850,root.winfo_screenheight()-100)}')
    root.minsize(640,480)
    runtime=Runtime(); status=tk.StringVar(master=root,value=runtime.state.value)
    route_owned_input = False
    def queue_feedback():
        rows = queue.rows
        if queue.active_key:
            current = next(r for r in reversed(rows) if r.key == queue.active_key and r.state != "Cancelled")
        else:
            current = next((r for r in reversed(rows) if r.state != "Cancelled"), None)
        return current

    def refresh():
        nonlocal route_owned_input
        route_running = queue.active_key in routes
        if route_running and not route_owned_input and actions.activity:
            # The route has exclusive input until its worker exits. Reacquire
            # focused game time before allowing the next idle nudge.
            actions.keep_active(True)
        route_owned_input = route_running
        current = queue_feedback()
        status.set(TITLES[current.key] if current and current.state == "Running" else
                   current.state if current else runtime.state.value)
        reflect_actions()
        retryable = frozenset(
            row.key for row in queue.rows if row.state in ("Failed", "Stopped", "Cancelled")
            and queue.active_key is None and trigger_buttons[row.key].instate(["!disabled"]))
        action_list.render(queue.rows, retryable)
    timer = None
    def stop_session(reason):
        nonlocal timer
        remember = set()
        if actions and reason == "window_closed":
            remember.update(key for key, label in AUTO_PROMPTS.items() if label in actions.auto)
            if actions.activity:
                remember.add("activity")
        queue.stop()
        listener = actions.keys if actions is not None else None
        if timer is not None:
            root.after_cancel(timer)
            timer = None
        if actions:
            actions.stop(reason)
        if listener is not None and listener.escape:
            # A global Escape edge can arrive before the next UI poll.
            remember.clear()
        runtime.stop()
        notice.set("")
        refresh()
        if actions is None:
            return True
        try:
            save_enabled_features(feature_pref, reason, remember)
        except OSError:
            if reason == "window_closed":
                notice.set("Stopped. Could not save your selection. Re-enable the switches to save them, or close with all off.")
            else:
                notice.set("Stopped. Could not clear the saved feature settings.")
            return False
        return True

    def stop(event=None):
        stop_session("escape" if getattr(event, "keysym", None) == "Escape" else "manual_stop")
        schedule()

    def close():
        if stop_session("window_closed"):
            root.destroy()
        else:
            schedule()

    def schedule():
        nonlocal timer
        if timer is None and actions and (actions.running or queue.active_key is not None):
            timer = root.after(80, poll)

    def poll():
        nonlocal timer
        timer = None
        previous = queue.rows
        active = queue.active_key
        before = actions.display_state()
        if active is not None:
            if (queue_feedback().state in ("Running", "Stopping") and
                    (game_port.held(27) or (actions.keys and actions.keys.escape))):
                stop_session("escape")
            queue.poll()
        else:
            actions.tick()
        if previous != queue.rows or active != queue.active_key or before != actions.display_state():
            if active is not None:
                current = queue_feedback()
                notice.set(current.detail if current else "")
            refresh()
        schedule()

    def trigger_action(key):
        if queue.active_key == key:
            queue.stop()
        else:
            queue.enqueue(key)
        current = queue_feedback()
        notice.set(current.detail if current else "")
        refresh()
        schedule()

    def current_row(position, expected):
        rows = queue.rows
        return (0 <= position < len(rows) and rows[position].id == expected.id
                and rows[position].key == expected.key)

    def retry_action(position, expected):
        if (current_row(position, expected) and trigger_buttons[expected.key].instate(["!disabled"])
                and queue.retry(position)):
            notice.set(queue_feedback().detail)
            refresh()
            schedule()

    def dismiss_action(position, expected):
        if current_row(position, expected) and queue.dismiss(position):
            current = queue_feedback()
            notice.set(current.detail if current else "")
            refresh()
            schedule()
    bg='#10161d'; fg='#e3e7eb'; cyan='#55d9ef'
    style=ttk.Style(root); style.theme_use('clam'); root.configure(bg=bg)
    normal=font.Font(root=root,family='Segoe UI',size=12)
    heading=font.Font(root=root,family='Segoe UI',size=16,weight='bold')
    row_title=font.Font(root=root,family='Segoe UI',size=14,weight='bold')
    phrase_font=font.Font(root=root,family='Segoe UI',size=9)
    compact=font.Font(root=root,family='Segoe UI',size=10)
    chrome=font.Font(root=root,family='Segoe UI',size=12)
    style.configure('.',background=bg,foreground=fg,font=normal)
    style.configure('TButton',background='#263541',foreground=fg)
    style.configure('TEntry',fieldbackground='#1c2b35',foreground=fg,insertcolor=fg,padding=6)
    style.map('TButton',background=[('active','#315564')])
    style.configure('Stop.TButton',background='#783741',foreground='white',font=chrome)
    style.map('Stop.TButton',background=[('active','#c13742')],foreground=[('active','white')])
    style.map('TCheckbutton',background=[('disabled',bg),('active',bg)],foreground=[('disabled','#a9b5c0'),('active',fg)])
    style.configure('Vertical.TScrollbar',background='#526574',troughcolor=bg,arrowcolor=fg,bordercolor=bg,lightcolor='#526574',darkcolor='#526574')
    style.map('Vertical.TScrollbar',background=[('disabled','#526574'),('pressed','#405363'),('active','#607888'),('!active','#526574')],lightcolor=[('!disabled','#526574')],darkcolor=[('!disabled','#526574')])
    style.configure('TCombobox',fieldbackground='#263541',foreground=fg,arrowcolor=cyan,background='#263541')
    style.map('TCombobox',fieldbackground=[('readonly','#263541')],foreground=[('readonly',fg)],arrowcolor=[('readonly',cyan)])
    root.option_add('*TCombobox*Listbox.font',normal)
    indicators=[]
    scale=tk.StringVar(master=root,value=str(load_scale(prefs)))
    notice=tk.StringVar(master=root)
    def apply_scale(event=None):
        value=int(scale.get()); factor=value/100
        action_list.set_scale(value)
        # Keep the chosen body size stable. Window size controls card reflow only.
        base_points=min(12,20/root.winfo_fpixels('1p'))
        for f,base in ((normal,12),(heading,16),(row_title,14)):
            f.configure(size=max(1,round(base_points*factor*base/12)))
        compact.configure(size=-max(12,round(normal.metrics("ascent")*0.76)))
        phrase_font.configure(size=-max(11,round(normal.metrics("ascent")*.64)))
        style.configure("Compact.TButton",font=compact,padding=(4,2))
        style.configure("Remove.TButton",font=compact,padding=(2,1),background="#1a252f",foreground="#bdd6d5",borderwidth=0)
        style.configure('TButton',padding=max(6,round(6*factor)))
        pixels=max(24,normal.metrics('linespace'))
        style.configure('TCombobox',arrowsize=pixels,padding=max(6,pixels//5))
        style.configure('Vertical.TScrollbar',arrowsize=pixels,width=pixels)
        style.configure('TCheckbutton',indicatorsize=pixels,padding=max(4,pixels//6))
        chrome.configure(size=compact.cget('size'))
        style.configure('Stop.TButton',padding=(10,4))
        for image,checked,locked in indicators:
            from math import sqrt
            width = pixels * 2
            image.configure(width=width,height=pixels)
            image.blank()
            radius = pixels / 2
            center = width-radius if checked else radius
            for y in range(pixels):
                dy = y + 0.5 - radius
                dx = sqrt(max(0,radius**2-dy**2))
                image.put('#344450' if locked else '#248371' if checked else '#536474',
                          to=(round(radius-dx), y, round(width-radius+dx), y+1))
                if abs(dy) < radius-3:
                    dx = sqrt((radius-3)**2-dy**2)
                    image.put('#899aa6' if locked else '#f1f7f8',to=(round(center-dx),y,round(center+dx),y+1))


        reflow()
        if event is not None:
            try: save_scale(prefs,value); notice.set('')
            except OSError: notice.set('Could not save text scaling')

    def scroll_panel(tab):
        canvas=tk.Canvas(tab,bg=bg,highlightthickness=0); scroll=ttk.Scrollbar(tab,orient='vertical',style='Vertical.TScrollbar',command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); canvas.pack(side='left',fill='both',expand=True)
        panel=ttk.Frame(canvas,padding=12); window=canvas.create_window((0,0),window=panel,anchor='nw')
        def update_region(e=None):
            canvas.configure(scrollregion=(0,0,canvas.winfo_width(),max(canvas.winfo_height(),panel.winfo_reqheight())))
        panel.bind('<Configure>',update_region)
        def resize(e):
            canvas.itemconfigure(window,width=e.width)
            update_region()
        canvas.bind('<Configure>',resize)
        def wheel(e):
            if str(e.widget).startswith(str(action_list.rail)):
                action_list.canvas.yview_scroll(-1 if e.delta>0 else 1, 'units')
            elif str(e.widget).startswith(str(tab)):
                canvas.yview_scroll(-1 if e.delta>0 else 1,'units')
        root.bind('<MouseWheel>',wheel,add='+')
        return panel,canvas
    page=ttk.Frame(root)
    page.pack(fill="both",expand=True)
    footer=ttk.Frame(root,padding=(10,4))
    footer.pack(side="bottom",fill="x",before=page)
    emergency=ttk.Button(footer,text="Stop (Esc)",style="Stop.TButton",command=stop)
    emergency.pack(side="right")
    ttk.Label(footer,textvariable=status,font=chrome,wraplength=240).pack(side="left")
    issue=ttk.Label(footer,textvariable=notice,font=chrome,foreground="#efcba2")
    issue.pack(side="left",padx=6)
    footer.bind("<Configure>", lambda e: issue.configure(wraplength=max(100,e.width-emergency.winfo_reqwidth()-280)))
    root._aimate_emergency=emergency
    panel,canvas=scroll_panel(page)
    action_list = ActionList(page, footer, emergency, page.pack_slaves()[0], retry_action, dismiss_action)
    from runtime_settings import build_settings
    style.layout('Scaled.TCheckbutton',[('Checkbutton.padding',{'sticky':'nswe','children':[('Checkbutton.focus',{'sticky':'nswe','children':[('Checkbutton.label',{'sticky':'nswe'})]})]})])
    buttons,selector,reflect_actions,reflow=build_settings(panel,canvas,prefs,normal,
        heading,row_title,compact,phrase_font,refresh,indicators,scale,apply_scale,notice,actions,schedule,
        assets / 'StarCitizen-AIMate.png', routes, trigger_action,
        lambda: queue.active_key, queue.pending, lambda: queue.releasing)
    trigger_buttons = {button.master.winfo_name(): button for button in buttons
                       if button.master.winfo_name() in sessions}
    if actions is not None:
        try:
            restore_enabled_features(feature_pref, actions)
        except (OSError, ValueError):
            notice.set("Could not restore saved features.")
    refresh()
    root._aimate_indicators=indicators
    root.bind('<Escape>',stop); root.protocol('WM_DELETE_WINDOW',close)
    apply_scale()
    schedule()
    return runtime,page,selector,canvas,buttons,normal

def main():
    import sys
    if sys.argv[1:2] == ['--replay-transcripts']:
        from transcript_replay import replay_transcripts
        from mission_replay import main as replay_main
        return replay_main(sys.argv[2:], replay_transcripts)
    if sys.argv[1:2] == ['--replay-auto-party-invitation']:
        from invitation_replay import replay_auto_invitation
        from mission_replay import main as replay_main
        return replay_main(sys.argv[2:], replay_auto_invitation)
    if sys.argv[1:2] == ['--replay-party-invitation']:
        from invitation_replay import replay_invitation
        from mission_replay import main as replay_main
        return replay_main(sys.argv[2:], replay_invitation)
    if sys.argv[1:2] == ['--replay-next-mission']:
        from mission_replay import main as replay_main, replay_next
        return replay_main(sys.argv[2:], replay_next)
    if sys.argv[1:2] == ['--replay-missions']:
        from mission_replay import main as replay_main
        return replay_main(sys.argv[2:])
    if sys.platform=='win32':
        import ctypes
        # AIMate.exe requests elevation in its manifest. Enforce the same
        # requirement for direct Python launches before setting up Tk or input.
        try:
            administrator = ctypes.windll.shell32.IsUserAnAdmin()
        except (OSError, AttributeError):
            administrator = False
        if not administrator:
            raise SystemExit("AIMate requires administrator privileges. Open AIMate.exe and approve the Windows administrator prompt.")
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('StarCitizen.AIMate.Runtime')
        try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try: ctypes.windll.user32.SetProcessDPIAware()
            except Exception: pass
    import tkinter as tk
    port = None
    if sys.platform == 'win32':
        from runtime_game_actions import WindowsGamePort
        try:
            port = WindowsGamePort()
        except (ImportError,OSError,AttributeError):
            pass
    root=tk.Tk(); build_ui(root,game_port=port); root.mainloop()
if __name__=='__main__': main()

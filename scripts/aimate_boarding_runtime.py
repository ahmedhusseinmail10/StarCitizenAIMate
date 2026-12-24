"""Runtime 001 foundation. No game capture or input backend in this increment."""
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
    def configure(self,key,enabled):
        if key not in {c.key for c in COMMANDS if c.implemented}: raise ValueError('Command locked')
        if not enabled:
            self.enabled.discard(key); self.stop()
        else: self.enabled.add(key)
    def start(self,key='board_perseus'):
        if key not in self.enabled or key!='board_perseus': raise ValueError('Command unavailable')
        if self.state in (State.SEARCH,State.ENTRANCE,State.TRANSIT): raise ValueError('Task already running')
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
    import json
    if type(value) is not int or value not in range(100,251,25): raise ValueError('Invalid scale')
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps({'scale':value}),encoding='utf-8')
    temp.replace(path)

def build_ui(root, prefs=None):
    import tkinter as tk
    from tkinter import ttk
    import time
    from tkinter import font
    prefs=preference_path() if prefs is None else prefs
    root.title('StarCitizen AIMate — Runtime 001 HF04 (simulation)')
    root.geometry(f'{min(1200,root.winfo_screenwidth()-80)}x{min(850,root.winfo_screenheight()-100)}')
    root.minsize(640,480)
    runtime=Runtime(); status=tk.StringVar(master=root,value=runtime.state.value)
    def refresh(): status.set(runtime.state.value)
    def stop(event=None): runtime.stop(); refresh()
    def start():
        try: runtime.start(); refresh()
        except ValueError as exc: status.set(str(exc))
    def sample():
        labels=('hangar','ship_exterior','approaching_ship','ship_entrance','interaction_prompt','elevator','boarding','interior')
        scores=dict.fromkeys(labels,0.0)
        for k in {State.SEARCH:('hangar','ship_exterior'),State.ENTRANCE:('ship_entrance','elevator'),State.TRANSIT:('interior',)}.get(runtime.state,()): scores[k]=.95
        runtime.observe(scores,time.monotonic()); refresh()
    bg='#10161d'; fg='#e3e7eb'; cyan='#55d9ef'
    style=ttk.Style(root); style.theme_use('clam'); root.configure(bg=bg)
    normal=font.Font(root=root,family='Segoe UI',size=12)
    heading=font.Font(root=root,family='Segoe UI',size=16,weight='bold')
    large=font.Font(root=root,family='Segoe UI',size=20,weight='bold')
    style.configure('.',background=bg,foreground=fg,font=normal)
    style.configure('TNotebook.Tab',background='#263541',foreground=fg,padding=8)
    style.map('TNotebook.Tab',background=[('selected','#214956')],foreground=[('selected',cyan)])
    style.map('TNotebook.Tab',expand=[('selected',[0,0,0,0]),('!selected',[0,0,0,0])],background=[('selected','#214956')],foreground=[('selected',cyan)])
    style.configure('TButton',background='#263541',foreground=fg)
    style.map('TButton',background=[('active','#315564')])
    style.configure('Stop.TButton',background='#a52c35',foreground='white')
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
        for f,base in ((normal,12),(heading,16),(large,20)): f.configure(size=round(base*factor))
        style.configure('TButton',padding=max(6,round(6*factor)))
        style.configure('Stop.TButton',padding=max(6,round(6*factor)))
        pixels=max(24,normal.metrics('linespace'))
        style.configure('TCombobox',arrowsize=pixels,padding=max(6,pixels//5))
        style.configure('Vertical.TScrollbar',arrowsize=pixels,width=pixels)
        style.configure('TCheckbutton',indicatorsize=pixels,padding=max(4,pixels//6))
        style.configure('TNotebook.Tab',padding=(pixels//2,pixels//4))
        selector.configure(width=8)
        for image,checked,locked in indicators:
            image.configure(width=pixels,height=pixels)
            image.put(bg,to=(0,0,pixels,pixels))
            image.put('#8799a8' if locked else cyan,to=(1,1,pixels-1,pixels-1))
            image.put(bg,to=(4,4,pixels-4,pixels-4))
            if checked:
                image.put(cyan,to=(7,7,pixels-7,pixels-7))
        root.after_idle(size_actions)
        if event is not None:
            try: save_scale(prefs,value); notice.set('Text scaling saved')
            except OSError: notice.set('Could not save text scaling')
    bar=ttk.Frame(root,padding=8); bar.pack(fill='x')
    ttk.Label(bar,text='Text scale').pack(side='left')
    selector=ttk.Combobox(bar,textvariable=scale,values=list(range(100,251,25)),state='readonly',width=8,font=normal); selector.pack(side='left',padx=8); selector.bind('<<ComboboxSelected>>',apply_scale)
    ttk.Label(bar,text='%').pack(side='left')
    ttk.Label(bar,textvariable=notice).pack(side='left',padx=8)
    tabs=ttk.Notebook(root); tabs.pack(fill='both',expand=True,padx=8,pady=8)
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
            for child in panel.winfo_children():
                if isinstance(child,ttk.Label): child.configure(wraplength=max(100,e.width-48))
        canvas.bind('<Configure>',resize)
        def wheel(e):
            if str(e.widget).startswith(str(tab)): canvas.yview_scroll(-1 if e.delta>0 else 1,'units')
        root.bind('<MouseWheel>',wheel,add='+')
        return panel,canvas
    home_tab=ttk.Frame(tabs); settings=ttk.Frame(tabs); tabs.add(home_tab,text='Runtime',padding=0); tabs.add(settings,text='Settings',padding=0)
    # Keep stop outside both scrolling panels and visible on either tab.
    stop_bar=ttk.Frame(root,padding=(8,4)); stop_bar.pack(side='bottom',fill='x',before=tabs)
    emergency=ttk.Button(stop_bar,text='EMERGENCY STOP (Esc)',style='Stop.TButton',command=stop)
    emergency.pack(fill='x')
    home,home_canvas=scroll_panel(home_tab)
    ttk.Label(home,text='StarCitizen AIMate',font=large,foreground=cyan).pack(anchor='w')
    ttk.Label(home,text='RSI Perseus | Main elevator | SIMULATION ONLY',wraplength=0).pack(anchor='w',pady=8)
    ttk.Label(home,textvariable=status,font=heading,wraplength=0).pack(anchor='w',pady=12)
    actions=ttk.Frame(home); actions.pack(anchor='nw',fill='x')
    for text,command in (('Start boarding simulation',start),('Submit simulated observation',sample)):
        ttk.Button(actions,text=text,command=command).pack(fill='x',pady=6)
    def size_actions(e=None):
        width=min(home.winfo_width(),max(w.winfo_reqwidth() for w in actions.winfo_children())+24)
        actions.configure(width=max(1,width))
        actions.pack_configure(fill='none')
        actions.pack_propagate(False)
        actions.configure(height=sum(w.winfo_reqheight()+12 for w in actions.winfo_children()))
    home.bind('<Configure>',size_actions,add='+')
    root._aimate_emergency=emergency
    ttk.Label(home,text='No game input, capture or model loaded.',wraplength=0).pack(anchor='w',pady=8)
    panel,canvas=scroll_panel(settings)
    ttk.Label(panel,text='Ship support',font=heading,foreground=cyan).pack(anchor='w')
    for ship in SHIPS: ttk.Label(panel,text=ship+(' — simulation' if ship==SHIPS[0] else ' — planned / locked'),wraplength=0).pack(anchor='w')
    variables=[]; buttons=[]
    for group in dict.fromkeys(c.group for c in COMMANDS):
        ttk.Label(panel,text=group,font=heading,foreground=cyan).pack(anchor='w',pady=(12,4))
        for c in (c for c in COMMANDS if c.group==group):
            v=tk.BooleanVar(master=root,value=c.implemented); variables.append(v)
            b=ttk.Checkbutton(panel,text=c.title+('' if c.implemented else ' — planned'),variable=v,command=lambda k=c.key,v=v:(runtime.configure(k,v.get()),refresh())); b.pack(anchor='w',pady=2); buttons.append(b)
            off=tk.PhotoImage(master=root); on=tk.PhotoImage(master=root)
            indicators.extend(((off,False,not c.implemented),(on,True,not c.implemented)))
            b.configure(image=[str(off),'selected',str(on)],compound='left')
            # Remove the theme's fixed-size indicator; retain native checkbutton behavior.
            style.layout('Scaled.TCheckbutton',[('Checkbutton.padding',{'sticky':'nswe','children':[('Checkbutton.focus',{'sticky':'nswe','children':[('Checkbutton.label',{'sticky':'nswe'})]})]})])
            b.configure(style='Scaled.TCheckbutton')
            if not c.implemented: b.state(['disabled'])
    def wrap(e):
        for child in panel.winfo_children():
            if isinstance(child,ttk.Label): child.configure(wraplength=max(200,e.width-30))
    panel.bind('<Configure>',wrap,add='+')
    root._aimate_indicators=indicators
    root.bind('<Escape>',stop); root.protocol('WM_DELETE_WINDOW',lambda:(runtime.stop(),root.destroy()))
    apply_scale()
    return runtime,tabs,selector,canvas,buttons,normal

def main():
    import sys
    if sys.platform=='win32':
        import ctypes
        try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try: ctypes.windll.user32.SetProcessDPIAware()
            except Exception: pass
    import tkinter as tk
    root=tk.Tk(); build_ui(root); root.mainloop()
if __name__=='__main__': main()

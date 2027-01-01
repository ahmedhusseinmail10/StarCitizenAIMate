import ctypes as C
from ctypes import wintypes as W
from dataclasses import replace
import secrets,json,queue,sys,threading,time,traceback
import os
import subprocess
import winsound
from pathlib import Path
import tkinter as tk
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/"POC008-Live-32"))
from consensus30 import scene
from local_step import local_step,progressed as step_progressed
from buffer31 import buffered_step
from margin29 import short_step
from floor23 import classify
from decision27 import survey_decision
from survey26 import surveyable,thumbnail,projected_support
from range25 import plausible
from inputs import down
from boarding_inputs import BoardingPort,ExitTurretPort,LowerTurretPort,StartingSpeed,TurretPort
from policy import Policy,Halt,inside
from ship import ShipApproach
from range_observation import StepRangeOCR,RangeConsensus,maximum_range_change
from boarding_pace import ApproachPace,rear_gear
from marker20 import allowed
from boarding_marker import BoardingMarkerReader as MarkerReader
from compass_leg import paired
from approach import corridor, decrease, displacement
from landmarks import lower,landmarks,progressed
from vision import Eyes,game,Capture,bounds,dpi,client_rect,foreground,user,api,identity
from lifetime import Lifetime
from turn_capture import TurnCapture


ARRIVAL_LINES = {
    "board_ship": ("inside-perseus-captain.wav", "I am inside the Perseus, Captain."),
    "board_lower_turret": ("boarded-lower-turret-captain.wav", "I have boarded the lower turret, Captain."),
    "board_upper_turret": ("boarded-upper-turret-captain.wav", "I have boarded the upper turret, Captain."),
    "exit_turret": ("exited-turret-captain.wav", "I am out of the turret, Captain."),
}

# The bundled recordings use this same local voice and delivery.
OFFLINE_ARRIVAL = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voices = $speaker.GetInstalledVoices() | Where-Object { $_.Enabled }
    if ($voices.VoiceInfo.Name -contains 'Microsoft David Desktop') {
        $speaker.SelectVoice('Microsoft David Desktop')
    }
    $speaker.SpeakSsml([Console]::In.ReadToEnd())
} finally { $speaker.Dispose() }
"""


def arrival_ssml(line):
    report = line.replace(", Captain.", ',<break time="120ms"/> Captain.')
    return ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
            f'<prosody rate="+2%">{report}</prosody></speak>')


def announce_arrival(status, route_name="board_ship"):
    if status != "COMPLETE" or route_name not in ARRIVAL_LINES:
        return
    filename, line = ARRIVAL_LINES[route_name]
    try:
        winsound.PlaySound(str(ROOT / filename), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    except (OSError, RuntimeError):
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", OFFLINE_ARRIVAL],
                       input=arrival_ssml(line), text=True, capture_output=True, check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)

def close_stage(distance, hits):
    # Ship range selects the survey. The leg tracker acquires its own bearing.
    return distance <= 18 or (bool(hits) and distance < 68)

def search_approach_view(run,stream,marker,ret,ocr,previous_distance,resuming):
    from boarding_recovery import search_nearby
    from route import ready_to_call,at_personnel_console,lowered_side,upper_landing_view
    def recognize(frame):
        reading=marker.read(frame,ret,ocr)
        if reading and plausible(reading[2],None):
            if not isinstance(ocr,StepRangeOCR) or -.35<=round(ocr.previous-reading[2],8)<=ocr.max_change:
                return True
        if rear_gear(frame) is not None:return True
        if resuming or (previous_distance is not None and previous_distance<100):
            return ready_to_call(frame) or at_personnel_console(frame) or lowered_side(frame) or upper_landing_view(frame)
        return False
    # A missing range can follow an unconfirmed W. Reacquire before walking again.
    return search_nearby(run,stream,recognize)

class Cursor(C.Structure):
    _fields_=[("size",W.DWORD),("flags",W.DWORD),("handle",W.HANDLE),("pos",W.POINT)]
def pointer(rect):
    c=Cursor();c.size=C.sizeof(c)
    if not user.GetCursorInfo(C.byref(c)):raise Halt("Cannot verify pointer mode")
    if not c.flags&1:return None
    return ((c.pos.x-rect[0])/rect[2],(c.pos.y-rect[1])/rect[3])

def dashboard_source(cancel):
    deadline=time.monotonic()+30
    while not cancel.is_set() and not down(0x13) and not down(0x1b):
        try:
            source=game()
        except Halt as exc:
            left=deadline-time.monotonic()
            if left<=0:raise Halt(f"Return to a visible Star Citizen window: {exc}") from exc
            cancel.wait(min(.15,left))
        else:
            return source,max(0.,deadline-time.monotonic())
    raise Halt("Stopped before game acquisition")

class Run:
    def __init__(self,source,hud,emit,route_name="board_ship"):
        self.source=source;self.hud=hud;self.log=emit
        self.route_name=route_name
        self.retired=C.c_byte(0);self.watch=Lifetime(source,self.retired)
        self.rect=None
        self.focus_timeout=30.
        self.attempt_deadline=float("inf")
        port={"board_ship": BoardingPort, "board_lower_turret": LowerTurretPort,
              "board_upper_turret": TurretPort, "exit_turret": ExitTurretPort}[route_name]
        self.port=port(self.eligible,source.hwnd)
    def eligible(self):
        if self.retired.value or foreground()!=self.source.hwnd:return False
        if self.route_name!="board_ship" and time.monotonic()>=self.attempt_deadline:return False
        try:return bounds(self.source,self.hud)[0]==self.rect
        except Exception:return False
    def finish(self):self.port.stop()
    def navigation_heading(self):
        from boarding_navigation import read_navigation_heading
        return read_navigation_heading(self)

    def walk_on_ladder(self, stamp, seconds, finishing=False):
        from boarding_navigation import LadderRelease
        from route import walk
        release = LadderRelease(self, finishing)
        if release.is_set():
            return
        self.port.walk_interrupt = release
        try:
            walk(self, stamp, seconds)
        finally:
            self.port.walk_interrupt = None
    def execute(self):
        eyes=None;policy=Policy()
        capture_type = Capture if self.route_name == "board_ship" else TurnCapture
        stream = capture_type(self.source, self.hud)
        try:
            dpi(-4)
            if self.route_name=="board_ship":
                self.log("LOADING","Loading local models and Windows OCR.")
                eyes=Eyes()
            if self.port.cancel.is_set():raise Halt("Stopped before acquisition")
            # Dashboard triggers let the user queue more actions before returning to the game.
            if "--wait-for-game" not in sys.argv[2:] and foreground()!=self.source.hwnd:
                user.SetForegroundWindow(W.HWND(self.source.hwnd))
            self.log("WAITING FOR GAME","Return to Star Citizen now. No inputs until fresh target evidence.")
            deadline=time.monotonic()+self.focus_timeout
            since=None
            while time.monotonic()<deadline:
                if self.port.cancel.wait(.05) or down(0x13):raise Halt("Stopped")
                if foreground()!=self.source.hwnd:
                    since=None
                    continue
                if since is None:since=time.monotonic()
                if time.monotonic()-since>=1.5:break
            else:raise Halt("Game did not retain focus for acquisition")
            # A capture mismatch can occur before the first accepted frame. The
            # input guard needs the verified crop even during that read-only retry.
            self.rect, _ = bounds(self.source,self.hud)
            self.log("CROP",f"Using foreground game crop {self.rect}")
            end=time.monotonic()+600
            self.attempt_deadline=end
            if self.route_name!="board_ship":
                _,_,rect=paired(self,stream)
                if self.rect!=rect:raise Halt("Capture geometry changed")
                self.port.check()
                if self.route_name=="exit_turret":
                    from exit_turret_route import exit_turret
                    return exit_turret(self,stream)
                if self.route_name == "board_upper_turret":
                    from upper_turret_route import navigate
                    return navigate(self, stream)
                from lower_turret_route import navigate
                self.log("STAGE","Find the lower turret from inside the Perseus")
                return navigate(self,stream)
            last_confirmed=None
            chat_checked=False
            recovery_looks=0
            searched_approach=False
            starting_speed=StartingSpeed()
            aims=0
            pace=None
            self.approach_pace=ApproachPace()
            walk=True;hint=None;samples=[];pending=None;tries=0;pulses=0
            marker=MarkerReader();votes=RangeConsensus()
            probe="--probe" in sys.argv
            resume="--resume-recognized" in sys.argv and not probe
            if resume:
                self.log("STAGE","Find the ship marker, front landing gear, or lift console")
            reframed=False;original=None;prior_y=None;discards=0
            restricted_count=0
            fallback=False;support=[]
            survey=0
            expired=0
            recovery_checked=False
            while time.monotonic()<end:
                if self.port.cancel.is_set() or down(0x13) or self.retired.value:raise Halt("Stopped or source retired")
                stamp,image,rect=paired(self,stream,on_mismatch=votes.clear)
                received=time.monotonic()
                if self.rect!=rect:raise Halt("Capture geometry changed")
                if not recovery_checked and '--resume-first-interior-step' in sys.argv:
                    from route import resume_first_interior_step
                    previous=Path(sys.argv[sys.argv.index('--resume-first-interior-step')+1])
                    recovery_checked=True
                    if resume_first_interior_step(self,stream,previous):return
                    continue
                if '--resume-walk' in sys.argv:
                    from route import finish_walk
                    return finish_walk(self,stream)
                if '--finish-upper' in sys.argv:
                    from route import verify_upper,interior
                    verify_upper(self,stream)
                    return interior(self,stream,eyes)
                if '--enter-up' in sys.argv:
                    from route import enter_lowered
                    return enter_lowered(self,stream,eyes)
                if '--call-only' in sys.argv:
                    from route import call_lift
                    self.log('STAGE','Survey lift sides and verify lowering')
                    return call_lift(self,stream,eyes)
                if not probe and not chat_checked:
                    from boarding_chat import hide_open_chat
                    chat_checked=True
                    if hide_open_chat(self,stream,image):
                        continue
                x,y,w,h=client_rect(self.source.hwnd)
                ret=((x+w/2-rect[0])/rect[2],(y+h/2-rect[1])/rect[3])
                if walk is not None:
                    ocr=StepRangeOCR(eyes.reader,pending[0],ms,pace) if pending else eyes.reader
                    mark=marker.read(image,ret,ocr)
                    if pending and ocr.raw:
                        self.log("RANGE OCR",repr(ocr.raw[:12]))
                    tries+=1
                    age=time.monotonic()-stamp
                    if not self.eligible():
                        if self.retired.value:raise Halt("Game source retired")
                        if foreground()!=self.source.hwnd:raise Halt(f"Foreground changed to {foreground()}")
                        actual,_=bounds(self.source,self.hud)
                        raise Halt(f"Capture geometry changed from {self.rect} to {actual}")
                    if mark:hint=mark
                    self.log("RANGE",f"marker={mark}, age={age:.3f}s, frame={stream.ref.used}, {marker.reason}")
                    if not probe and not mark and (last_confirmed is not None or resume):
                        from route import resume_at_console,ready_to_call
                        if resume_at_console(self,stream,eyes,image):return
                        arrival=ready_to_call(image)
                        if isinstance(arrival,tuple):
                            from route import complete_route
                            return complete_route(self,stream,eyes,None,None,(image,arrival))
                        from leg import locate, references, named_elevator
                        from close_structure import reacquire
                        rear_start=rear_gear(image) is not None
                        bearing=None if rear_start else locate(image,references()) or reacquire(image) or named_elevator(image)
                        if bearing is None and not rear_start:
                            from leg_track import LegTrack
                            bearing=LegTrack().observe(image)
                        if rear_start or bearing or arrival:
                            from route import complete_route
                            if starting_speed.remaining and rear_start:
                                starting_speed.apply(self,stream,image)
                                continue
                            self.log("STAGE","Landing gear in view; rechecking approach")
                            return complete_route(self,stream,eyes,None,None)
                        if resume and recovery_looks < 4:
                            from leg import recover_leg_view
                            from route import refreshed, SceneChanged
                            adjustment=recover_leg_view(image)
                            if adjustment:
                                try:
                                    stamp=refreshed(self,stream,image)
                                except SceneChanged:
                                    continue
                                self.port.pulse("aim",stamp,*adjustment)
                                recovery_looks+=1
                                self.log("LOOK","ELEVATOR and upper strut found; bringing the foot back into view")
                                self.port.cancel.wait(.30)
                                continue
                    if tries>=7 and not mark and last_confirmed is not None and last_confirmed<100:
                        from route import complete_route
                        rate=pace or 3.9
                        estimated_start=last_confirmed-rate*ms/1000 if pending else last_confirmed
                        self.log("ESTIMATE",f"Last verified {last_confirmed:.2f} m; survey starts at estimated {estimated_start:.2f} m")
                        return complete_route(self,stream,eyes,estimated_start,rate)
                    if tries>=14 and not searched_approach and not probe and (resume or last_confirmed is not None):
                        searched_approach=True
                        self.log("RECOVERY","Looking around for the ship or the next boarding landmark")
                        found=search_approach_view(self,stream,marker,ret,ocr,last_confirmed,resume)
                        votes.clear()
                        if found:
                            tries=0
                        continue
                    if tries>16:
                        image.save(self.directory/"range-halt.png")
                        if last_confirmed is None:
                            if resume:
                                raise Halt("Boarding position unconfirmed. Face the front leg under ELEVATOR, the lift console, or the RSI Perseus name and range.")
                            raise Halt("Face the RSI Perseus until its ship name and distance are both visible")
                        raise Halt("Fresh consensus observation budget exhausted")
                    position=mark[:2] if mark else None
                    if not mark and marker.reason.startswith("fresh name-template match") and marker.box:
                        l,t,r,b=marker.box
                        position=((l+r)/(2*image.width),(t+b)/(2*image.height))
                    if not mark or not allowed(stamp,received):
                        votes.feed(stream.ref.used,stamp,received,position,None,scene(image))
                        continue
                    value=mark[2]
                    if not plausible(value,None) or (pending and not -.35 <= round(pending[0]-value,8) <= ocr.max_change):
                        votes=RangeConsensus()
                        self.log("REJECT",f"Implausible range candidate {value}; waiting for new frames")
                        if tries>=14:
                            image.save(self.directory/"range-halt.png")
                            raise Halt("Range reacquisition budget exhausted")
                        continue
                    current=lower(image)
                    distance=votes.feed(stream.ref.used,stamp,received,position,value,scene(image))
                    if distance is None:continue
                    self.log("SETTLED",f"RSI Perseus {distance:.2f} m")
                    if not probe and starting_speed.remaining:
                        starting_speed.apply(self,stream,image)
                        last_confirmed=distance
                        votes=RangeConsensus()
                        tries=0
                        continue
                    if not probe and rear_gear(image) is not None:
                        from route import complete_route
                        self.log("STAGE","Ship name and range confirmed; centering on rear landing gear")
                        return complete_route(self,stream,eyes,distance,pace)
                    if pending:
                        before,base=pending
                        n,shift=displacement(base,current)
                        self.log("AFTER W",f"{before:.2f} to {distance:.2f} m; {n} feature matches, displacement {shift} px")
                        gain=round(before-distance,8)
                        if -.15<=gain<.25 and tries<8:
                            self.log("WAIT","Range not yet changed; W stays released")
                            votes=RangeConsensus()
                            continue
                        elif not .25<=gain<=maximum_range_change(ms,pace):
                            raise Halt("No plausible settled forward range decrease")
                        elif ms>=100:
                            pace=gain/(ms/1000)
                            self.log("PACE",f"{gain:.2f} m in {ms} ms held; effective range closure {pace:.2f} m/s")
                    if pending:pending=None
                    if probe:raise Halt("No-input nearby-floor survey complete")
                    if not self.eligible() or self.port.cancel.is_set() or down(0x13):raise Halt("Eligibility lost before step")
                    last_confirmed=distance
                    from leg import locate, references
                    front_leg=locate(image,references()) if 18<distance<68 else None
                    if close_stage(distance,front_leg):
                        from route import complete_route
                        return complete_route(self,stream,eyes,distance,pace or 3.9)
                    from route import refreshed,SceneChanged
                    try:
                        dispatch_stamp=refreshed(self,stream,image)
                    except SceneChanged:
                        self.log("WAIT","Ship view changed; acquiring a new range before input")
                        votes=RangeConsensus()
                        continue
                    error=mark[0]-ret[0]
                    if abs(error)>.045:
                        if aims>=30:raise Halt("Named-marker steering budget reached")
                        dx=round(max(-32,min(32,error*image.width*.12)))
                        self.port.pulse("aim",dispatch_stamp,dx,0)
                        aims+=1
                        marker=MarkerReader()
                        self.log("STEER",f"Horizontal mouse delta {dx}; W released; reacquiring")
                        votes=RangeConsensus();tries=0;pending=None
                        self.port.cancel.wait(.20)
                        continue
                    if distance<=3 or pulses>=100:raise Halt("Approach bound reached without actionable platform")
                    fallback=False;support=[]
                    original=None;pending=distance,current
                    self.port.walk_seconds=self.approach_pace.named_hold(distance,pace)
                    with self.approach_pace.watch(self,stream,self.port.walk_seconds):
                        self.port.pulse("W",dispatch_stamp)
                    ms,held=self.port.last_pulse;pulses+=1
                    self.log("INPUT",f"W pulse {pulses} released after {ms} ms; Windows down={held}")
                    if not held:raise Halt("Windows W state unverified")
                    if self.approach_pace.recheck:
                        from route import complete_route
                        self.log("STAGE",self.approach_pace.recheck)
                        return complete_route(self,stream,eyes,distance,pace)
                    votes=RangeConsensus();tries=0
                    self.port.cancel.wait(.10)
                    continue
                raise Halt("Approach complete; close-stage survey required")
            raise Halt("Total live attempt time limit")
        except Exception as e:
            self.log("HALTED",type(e).__name__+": "+str(e))
        finally:
            try:self.finish()
            finally:
                stream.close()
                if eyes:eyes.reader.close()
                self.log("END","Attempt ended; released controller inputs.")

def main():
    directory=Path(sys.argv[1]).resolve()
    options = sys.argv[2:]
    turret_actions = {"--upper-turret": "board_upper_turret", "--lower-turret": "board_lower_turret",
                      "--exit-turret": "exit_turret"}
    selected = [name for flag, name in turret_actions.items() if flag in options]
    if len(selected) > 1:
        raise ValueError("Select one turret action")
    route_name = selected[0] if selected else "board_ship"
    dpi(-4)
    sys.path.insert(0,str(ROOT))
    from passive_hud import Hud,destroy
    q=queue.Queue()
    log_lock = threading.Lock()
    audio_started=False
    def log(kind,msg):
        with log_lock:
            with (directory/"attempts.jsonl").open("a",encoding="utf8") as out:
                out.write(json.dumps(dict(event=kind,detail=msg,at=time.time()))+"\n")
            q.put((kind,msg))
    run=None
    cancelled=threading.Event()
    def parent_stop():
        try:os.read(0,1)
        finally:
            cancelled.set()
            if run is not None:run.finish()
            log("INPUTS RELEASED", "Dashboard stop acknowledged. Game input is released.")
    threading.Thread(target=parent_stop,daemon=True).start()
    focus_timeout=30.
    if "--wait-for-game" in sys.argv[2:]:
        log("WAITING FOR GAME","Return to Star Citizen when your actions are queued.")
        try:source,focus_timeout=dashboard_source(cancelled)
        except Halt as exc:
            log("HALTED",str(exc))
            return
    else:
        source=game()
    # The native HUD is the only window. Tcl can dispatch its Windows messages
    # and timers without creating a Tk top-level that may activate on startup.
    root=tk.Tcl()
    def stop():
        if hud.status == "COMPLETE":
            if audio_started:root.after_idle(finish_close)
            return
        run.finish()
        hud.set("STOP","Inputs released")
    def close():
        if hud.status == "COMPLETE" and not audio_started:return
        stop();root.after(20,finish_close)
    def finish_close():
        if thread.is_alive():root.after(30,finish_close);return
        destroy(hud.hwnd)
        root.setvar("aimate_hud_closed",1)
    x,y,_,_=client_rect(source.hwnd)
    hud=Hud(x+14,y+8,stop,close)
    run=Run(source,hud.hwnd,log,route_name)
    run.focus_timeout=focus_timeout
    if cancelled.is_set():run.finish()
    run.directory=directory
    if route_name == "board_lower_turret" and "--resume-lower-station" in sys.argv[2:]:
        run.lower_station_resume = Path(sys.argv[sys.argv.index("--resume-lower-station") + 1])
    if route_name == "board_upper_turret" and "--resume-upper-station" in sys.argv[2:]:
        run.upper_station_resume = Path(sys.argv[sys.argv.index("--resume-upper-station") + 1])
    thread=threading.Thread(target=run.execute)
    def play_report():
        try:
            announce_arrival("COMPLETE",route_name)
        except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
            print(f"Arrival audio unavailable: {exc}",file=sys.stderr,flush=True)
            q.put(("AUDIO_FAILED",ARRIVAL_LINES[route_name][1]+" Arrival audio unavailable."))
        else:
            q.put(("AUDIO_DONE",""))

    def poll():
        nonlocal audio_started
        if down(0x13) or down(0x1b):stop()
        while not q.empty():
            kind,msg=q.get()
            if kind=="END":
                run.watch.close()
                # END follows input release for both fresh and resumed routes.
                if hud.status=="COMPLETE" and not audio_started:
                    audio_started=True
                    threading.Thread(target=play_report,daemon=False).start()
                elif not audio_started:
                    root.after(100,finish_close)
                    return
            elif kind=="AUDIO_DONE":
                root.after(200,finish_close)
                return
            elif kind=="AUDIO_FAILED":
                hud.set("COMPLETE",msg)
                root.after(3750,finish_close)
                return
            else:hud.set(kind,msg)
        root.after(15,poll)
    log("START",f"game={source.hwnd}, passive HUD={hud.hwnd}")
    root.after(15,poll);thread.start()
    root.tk.call("vwait","aimate_hud_closed")
if __name__=="__main__":
    import ctypes
    if not ctypes.windll.shell32.IsUserAnAdmin():raise SystemExit("Start AIMate as administrator")
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
    kernel.CreateMutexW.restype=ctypes.c_void_p
    mutex=kernel.CreateMutexW(None,False,r"Local\AIMateBoardingRoute")
    if not mutex or ctypes.get_last_error()==183:raise SystemExit("Boarding route already running or unavailable")
    main()

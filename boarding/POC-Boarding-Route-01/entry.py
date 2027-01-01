from select_up import panel,glyph,button_word,same_lettering
import numpy as np
def survey(run,stream,eyes,*_):
    from compass_leg import paired,stationary,scene,Halt
    from boarding_recovery import search_nearby
    from route import lowered_platform, refreshed, SceneChanged
    prev=None
    tilts=0
    unchanged=0
    unreadable=0
    searched=False

    def readable_up(frame):
        box=panel(frame,wide=True)
        if box:
            if glyph(frame,box)>=.70:return box
            word=button_word(frame,box)
            if word=="up" or (word!="open" and distant_platform(frame,box)):return box

    def distant_platform(frame,box):
        # At the far end of the entry path the letters occupy a few pixels.
        # Use the deployed deck and rails only to approach the physical screen.
        return box[2]<.035 and lowered_platform(frame,box)

    def recover(reason,old_size=None):
        nonlocal searched,prev,tilts,unreadable,unchanged
        if searched:raise Halt(reason)
        searched=True
        def target(frame):
            box=readable_up(frame)
            if box and (old_size is None or box[2]>=old_size[0]+.0008 or box[3]>=old_size[1]+.002):
                return box
        def short_step(frame):
            box=readable_up(frame)
            return bool(box and abs(box[0]-.5)<=.03 and box[1]<=.70 and box[2]<.055)
        run.log("RECOVERY","Looking around the lowered lift for its UP console")
        if not search_nearby(run,stream,target,short_step if old_size else None):
            raise Halt(reason)
        prev=None
        tilts=unreadable=unchanged=0

    for i in range(36):
        stamp,im,rect=paired(run,stream)
        im.save(run.directory/f"step-{i}.jpg",quality=93)
        b=panel(im,wide=True)
        if b is None:
            # Entry starts only after the lowered lift is verified twice.
            # Scan down its rails with walking released to bring UP into view.
            prev=None
            if tilts>=5:
                recover("UP console not found on the lowered lift after looking around")
                continue
            stamp,fresh,r=paired(run,stream)
            if r!=rect:raise Halt("Capture geometry changed")
            if not stationary(scene(im),scene(fresh)):continue
            run.port.pulse("aim",stamp,0,145)
            run.log("LOOK","Looking down the lowered lift for UP")
            run.port.cancel.wait(.35)
            tilts+=1
            continue
        x,y,width,height=b
        if width>=.055 and abs(x-.5)<=.045 and y<=.79:
            if glyph(im,b)>=.74 or button_word(im,b)=="up":
                run.log("PANEL","UP visible and centered for selection")
                return
            prev=None
            unreadable+=1
            if unreadable>=4:recover("Cannot read UP on the lowered console")
            continue
        if prev is not None:
            old_width, old_height = prev
            if width < old_width+.0008 and height < old_height+.002:
                unchanged += 1
                if unchanged >= 4:
                    recover("UP panel stayed the same size after the entry step",prev)
                    continue
                run.port.cancel.wait(.20)
                continue
            prev = None
            unchanged = 0
        # Center early so a forward step keeps the console in front of the
        # character. Leave room below it for the panel to grow on approach.
        aligned = y <= .70 and abs(x-.5) <= .030
        by_platform=False
        if aligned and glyph(im,b)<.70:
            word=button_word(im,b)
            if word!="up":
                by_platform=word!="open" and distant_platform(im,b)
                if not by_platform:
                    unreadable += 1
                    if unreadable >= 4:
                        recover("Cannot verify the lowered console or its UP label")
                        continue
                    run.port.cancel.wait(.20)
                    continue
        unreadable = 0
        stamp,fresh,r=paired(run,stream)
        if r!=rect:raise Halt("Capture geometry changed")
        if not stationary(scene(im),scene(fresh)):continue
        fresh_box = panel(fresh,wide=True)
        if not fresh_box or max(abs(a-b) for a,b in zip(fresh_box,b))>.008:
            continue
        if not aligned:
            dx = round(np.clip((x-.5)*1500,-340,340))
            dy = round(np.clip((y-.53)*860,-130,200))
            run.port.pulse("aim",stamp,dx,dy)
            run.log("LOOK","Centered the lift console with W released")
            prev=None
        else:
            if by_platform or (glyph(fresh,fresh_box)<.70 and not same_lettering(im,fresh,b)):
                if not ((by_platform or distant_platform(im,b)) and distant_platform(fresh,fresh_box)):continue
                # Reacquire the short-lived input timestamp after recognition.
                # A moving or disappearing console must preempt this step.
                def same_console(frame):
                    box=panel(frame,wide=True)
                    return box is not None and max(abs(a-b) for a,b in zip(box,fresh_box))<.004
                try:
                    stamp=refreshed(run,stream,fresh,check_frame=same_console)
                except SceneChanged:
                    continue
            # Inverse apparent width falls with forward travel. The recorded
            # entries closed about 32–48 inverse-width units per second.
            # Re-read UP and check expansion after every bounded movement.
            remaining = (1/width - 1/.055)/46
            run.port.walk_seconds=float(np.clip(remaining,.09,.62))
            run.port.pulse("W",stamp)
            run.log("W",str(run.port.last_pulse))
            if not run.port.last_pulse[1]:raise Halt("Input state unverified")
            prev=(width,height)
            unchanged=0
        run.port.cancel.wait(.25)
    raise Halt("Entry observation budget reached")

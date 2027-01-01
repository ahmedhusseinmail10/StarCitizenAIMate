"""A single short step and a local camera survey after losing a route cue."""
from compass_leg import Halt


def search_nearby(run, stream, recognize, can_step=None):
    """Return (settled frame, evidence) as soon as a stage cue is found."""
    from route import SceneChanged, refreshed, settled_side, walk

    def read():
        run.port.check()
        _, frame = settled_side(run, stream)
        evidence = recognize(frame)
        run.port.check()
        return frame, evidence

    frame, evidence = read()
    if evidence:
        return frame, evidence
    if can_step is not None and can_step(frame):
        # Stage-specific evidence must independently authorize the step on
        # two views. Refresh once more after any slow recognition.
        frame, evidence = read()
        if evidence:
            return frame, evidence
        if can_step(frame):
            try:
                stamp = refreshed(run, stream, frame)
            except SceneChanged:
                pass
            else:
                run.port.check()
                walk(run, stamp, .18)
                run.log("RECOVERY", "Took one short step along the confirmed path")
            frame, evidence = read()
            if evidence:
                return frame, evidence

    # Absolute offsets from the starting direction. Return to center on
    # exhaustion, and leave the camera on the target on early success.
    x = y = 0
    for name, tx, ty in (("right",95,0), ("left",-95,0), ("up",0,-62),
                         ("down",0,62), ("center",0,0)):
        try:
            stamp = refreshed(run, stream, frame)
        except SceneChanged:
            frame, evidence = read()
            if evidence:
                return frame, evidence
            stamp = refreshed(run, stream, frame)
        run.port.check()
        run.port.pulse("aim", stamp, tx-x, ty-y)
        x, y = tx, ty
        run.log("RECOVERY", f"Looking {name} for the route")
        if run.port.cancel.wait(.25):
            raise Halt("Stopped during the recovery search")
        frame, evidence = read()
        if evidence:
            return frame, evidence
    return None

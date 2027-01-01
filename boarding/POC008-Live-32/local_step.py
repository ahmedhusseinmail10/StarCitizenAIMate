import numpy as np

def local_step(mask):
    h,w=mask.shape
    far=mask[int(h*.68):int(h*.82),int(w*.46):int(w*.54)]
    near=mask[int(h*.82):int(h*.93),int(w*.45):int(w*.55)]
    if not near.size or not far.size:return False,"empty region"
    near_floor=(near==1)
    detail=f"near floor={near_floor.mean():.3f}; min row={near_floor.mean(axis=1).min():.3f}; far unknown={(far==255).mean():.3f}"
    if np.any(far==0) or np.any(near==0):return False,"non-floor in path; "+detail
    # A compact unknown cluster can conceal an obstacle even if the row average passes.
    if np.any(~near_floor):return False,"uncertain nearby surface; "+detail
    return True,detail

def progressed(before,after):
    return .25<=before-after<=2.2

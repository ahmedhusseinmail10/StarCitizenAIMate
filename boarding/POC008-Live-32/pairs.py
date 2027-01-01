import numpy as np

def metrics(a,b):
    diff=np.abs(a.astype(np.int16)-b.astype(np.int16))
    cells=(diff.max(2)>14).reshape(12,16,20,16).mean(axis=(1,3))
    return float(diff.mean()),float(cells.max()),tuple(map(int,np.unravel_index(int(cells.argmax()),cells.shape)))

def agrees(a,b):
    mean,worst,_=metrics(a,b)
    return mean<=3.5 and worst<=.22

def bracket(first,window,last,start,end_first,receipt,start_last,now):
    return (start<=end_first<=receipt<=start_last<=now and now-start<.25
            and agrees(window,first) and agrees(window,last))

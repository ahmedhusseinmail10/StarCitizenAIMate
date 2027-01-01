from pathlib import Path
import sys,os
sys.path.insert(0,os.getcwd())
from marker20 import *
from vision import Reader as OCR

def destripe(patch):
    a=np.asarray(patch,dtype=np.float32)
    bg=np.median(a,axis=1,keepdims=True)
    # Text may have either polarity after the inherited contrast pass.
    delta=a-bg
    if np.percentile(delta,96)<-np.percentile(delta,4):delta=-delta
    ink=np.clip(255-delta*3,0,255).astype('uint8')
    # The crop starts immediately below the name; trim residual name descenders.
    return Image.fromarray(ink[round(len(ink)*.12):])
if __name__=="__main__":
    reader=OCR()
    try:
        seen=set();results=[]
        for f in sorted(Path("../POC008-Live-21/live").rglob("*.png")):
            frame=int(f.name[:6])
            if frame<74 or frame in seen:continue
            seen.add(frame)
            patch=destripe(Image.open(f))
            words=reader.words(patch);value=meters(words,*patch.size);results.append(value)
            print(frame,[w["word"] for w in words],value)
        assert len(results)==14 and any(v is not None for v in results)
    finally:reader.close()

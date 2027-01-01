"""HF02 CPU-only spatial inference. No PyTorch import, training, or game input."""
from __future__ import annotations
import hashlib, json, math
from pathlib import Path
import numpy as np
from PIL import Image

WIDE_CLASSES=('elevator_platform','elevator_call_panel','elevator_control_panel','ship_entry_opening')
DETAIL_CLASSES=('elevator_call_panel','elevator_control_panel')
PROFILE=dict(zip(WIDE_CLASSES,(.47,.35,.24,.55)))
SOURCE_HASHES={
 'wide':'4f118ce246c09ac78fbb3b09f2477d9fc564bd6e508c5fedf71b110f5243cd0f',
 'detail':'9f07352978c8d1363bcb08bc8cc91628fa83ed31ee5aa51bbff4803c4b76e011',
 'surface':'053e3c97ce4f2ff89c696d235296770dbfd949d2bf93aec700278d75680baee2'}
PLAN_HASH='b154696ecf6ddd32205656d2e18ca465bf56634de02809ae86c87838f7d4ee3a'
REVIEWS_HASH='1e34b98dd487211097cefd98d4e2b5717771c9a53c58047ca4a92e2329847ea6'
SCENE_HASH='67d019ca26ca4fb752683f3a7fd7148ba22299f66d0d768467bdf85901ce691e'
NAMES=('wide','detail','surface')
FILES={k:k+'.onnx' for k in NAMES}
SURFACE_SCORE=.8
# Error envelope follows the existing allclose(reference, ONNX) gate.
SURFACE_ATOL=.002
RAW_RTOL=.0001
SURFACE_ROUNDING_SLACK=.00001
SURFACE_MAX_ABSTENTION_FRACTION=.01
SURFACE_POLICY={
 'name':'logit_interval_abstention_v1','base_confidence':SURFACE_SCORE,
 'per_logit_atol':SURFACE_ATOL,'per_logit_rtol':RAW_RTOL,
 'logit_gap_rounding_slack':SURFACE_ROUNDING_SLACK,
 'max_added_unknown_fraction_per_frame':SURFACE_MAX_ABSTENTION_FRACTION,
 'unknown_label':255,'scope':'observation_only'}
SCHEMA=2

def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def require(ok,message):
    if not ok:raise ValueError(message)

def geometry(w,h,size):
    require(min(w,h)>0,'Invalid geometry')
    r=min(size[0]/w,size[1]/h);nw=max(1,round(w*r));nh=max(1,round(h*r))
    return nw,nh,(size[0]-nw)//2,(size[1]-nh)//2

def prepare(im,size=(320,320)):
    """Original RGB/PIL bilinear letterbox, before SSD's internal normalization."""
    w,h,x,y=geometry(*im.size,size); canvas=Image.new('RGB',size,(0,0,0))
    canvas.paste((im if im.mode=='RGB' else im.convert('RGB')).resize((w,h),Image.Resampling.BILINEAR),(x,y))
    return np.ascontiguousarray((np.asarray(canvas,dtype=np.float32)/np.float32(255)).transpose(2,0,1)[None]),(w,h,x,y)

def from_box(coords,g):
    w,h,x,y=g;a,b,c,d=map(float,coords)
    clamp=lambda q:max(0.,min(1.,q))
    box=[clamp((a-x)/w),clamp((b-y)/h),clamp((c-x)/w),clamp((d-y)/h)]
    return box if box[0]<box[2] and box[1]<box[3] else None

def starts(length,size):
    if length<=size:return [0]
    n=math.ceil((length-size)/(size*.75))+1
    return [round(i*(length-size)/(n-1)) for i in range(n)]

def tiles(w,h):
    require(min(w,h)>0,'Invalid image dimensions')
    side=max(1,round(max(w,h)/3));a,b=min(w,side),min(h,side)
    grid=[(x,y,x+a,y+b) for y in starts(h,b) for x in starts(w,a)]
    full=(0,0,w,h);return grid if full in grid else grid+[full]

def full_box(box,rect,w,h):
    x,y,r,b=rect;a,c,e,f=box
    return [(x+a*(r-x))/w,(y+c*(b-y))/h,(x+e*(r-x))/w,(y+f*(b-y))/h]

def nms(boxes,scores,threshold):
    """Float32 class-local greedy NMS, no background boxes. Stable ties; parity gate checks decisions."""
    b=np.asarray(boxes,np.float32).reshape(-1,4);s=np.asarray(scores,np.float32)
    order=np.argsort(-s,kind='stable');out=[]
    area=np.maximum(0,b[:,2]-b[:,0])*np.maximum(0,b[:,3]-b[:,1])
    while len(order):
        i=int(order[0]);out.append(i);rest=order[1:]
        lo=np.maximum(b[i,:2],b[rest,:2]);hi=np.minimum(b[i,2:],b[rest,2:]);wh=np.maximum(0,hi-lo)
        intersection=wh[:,0]*wh[:,1];union=area[i]+area[rest]-intersection
        ratio=np.divide(intersection,union,out=np.zeros_like(intersection),where=union>0)
        order=rest[ratio<=threshold]
    return out

def raw_outputs(values,kind):
    if kind=='surface':
        require(len(values)==1,'Unexpected surface outputs');z=np.asarray(values[0]);require(z.shape==(1,2,192,320) and z.dtype==np.float32 and np.isfinite(z).all(),'Invalid surface logits');return (z,)
    require(len(values)==2,'Unexpected SSD outputs')
    b,p=map(np.asarray,values);c=len(WIDE_CLASSES if kind=='wide' else DETAIL_CLASSES)+1
    require(b.ndim==3 and b.shape[0]==1 and b.shape[2]==4 and b.shape[1]==3234 and p.shape==(1,b.shape[1],c),'Invalid SSD shape')
    require(b.dtype==p.dtype==np.float32 and np.isfinite(b).all() and np.isfinite(p).all() and np.all((0<=p)&(p<=1)) and np.all((0<=b)&(b<=320)) and np.max(np.abs(p.sum(-1)-1))<1e-4,'Invalid SSD values')
    return b,p

def ssd_filter(boxes,probs,kind):
    """Equivalent stock top-k / NMS / global cap for predictions that can meet operating scores.
    Retain ALL classes above the lowest relevant threshold until the stock global cap.
    Below-cutoff boxes cannot suppress higher-scoring ones or displace them in top-k.
    """
    classes=WIDE_CLASSES if kind=='wide' else DETAIL_CLASSES
    used=(WIDE_CLASSES[0],WIDE_CLASSES[3]) if kind=='wide' else classes
    cutoff=min(PROFILE[c] for c in used)
    out=[]
    for label in range(1,len(classes)+1):
        sc=probs[:,label];idx=np.flatnonzero(sc>=cutoff);idx=idx[np.argsort(-sc[idx],kind='stable')[:300]]
        keep=nms(boxes[idx],sc[idx],.55)
        out.extend((int(idx[j]),label,float(sc[idx[j]])) for j in keep)
    out.sort(key=lambda v:-v[2]);return out[:300]

def crop_detections(values,kind,g):
    b,p=raw_outputs(values,kind);b,p=b[0],p[0];classes=WIDE_CLASSES if kind=='wide' else DETAIL_CLASSES;out=[]
    for i,label,score in ssd_filter(b,p,kind):
        name=classes[label-1]
        if kind=='wide' and name not in (WIDE_CLASSES[0],WIDE_CLASSES[3]):continue
        if score<PROFILE[name]:continue
        box=from_box(b[i],g)
        if box is not None:out.append({'label':name,'xyxy':box,'score':score})
    return out

def merge_detail(boxes):
    out=[]
    for label in DETAIL_CLASSES:
        group=[b for b in boxes if b['label']==label]
        out.extend(group[i] for i in nms([b['xyxy'] for b in group],[b['score'] for b in group],.40))
    return sorted(out,key=lambda b:-b['score'])

def legacy_surface_mask(values,g):
    z=raw_outputs(values,'surface')[0][0];e=np.exp(z-z.max(axis=0));p=e/e.sum(axis=0);mask=p.argmax(axis=0).astype(np.uint8);mask[p.max(axis=0)<SURFACE_SCORE]=255
    w,h,x,y=g;return mask[y:y+h,x:x+w]

def surface_gap_and_bound(values,g):
    """Float64 logit difference and conservative numerical error envelope.

    The frozen 0.8 probability threshold for two classes is equivalent to
    abs(logit1-logit0) >= log(4). A class is exposed only if the entire
    interval around the ONNX gap clears that boundary. This is a numerical
    abstention policy, NOT a calibrated traversability or accuracy guarantee.
    """
    z=raw_outputs(values,'surface')[0][0].astype(np.float64)
    w,h,x,y=g
    require(w>0 and h>0 and x>=0 and y>=0 and x+w<=320 and y+h<=192,'Invalid surface geometry')
    z=z[:,y:y+h,x:x+w]
    return z[1]-z[0],2*SURFACE_ATOL+RAW_RTOL*(np.abs(z[0])+np.abs(z[1]))+SURFACE_ROUNDING_SLACK


def surface_mask(values,g):
    gap,bound=surface_gap_and_bound(values,g)
    cutoff=math.log(SURFACE_SCORE/(1-SURFACE_SCORE))
    mask=np.full(gap.shape,255,np.uint8)
    mask[gap-bound>=cutoff]=1
    mask[gap+bound<=-cutoff]=0
    return mask


def new_session(path,kind,threads):
    import onnxruntime as ort
    require(threads in (1,2),'Invalid spatial CPU thread count')
    o=ort.SessionOptions();o.intra_op_num_threads=threads;o.inter_op_num_threads=1;o.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL;o.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    o.enable_cpu_mem_arena=False;o.enable_mem_pattern=False
    for k in ('intra','inter'):o.add_session_config_entry(f'session.{k}_op.allow_spinning','0')
    s=ort.InferenceSession(str(path),sess_options=o,providers=['CPUExecutionProvider'])
    require(s.get_providers()==['CPUExecutionProvider'],'Unexpected execution provider')
    inputs=s.get_inputs();outs=s.get_outputs();shape=[1,3,192,320] if kind=='surface' else [1,3,320,320]
    require(len(inputs)==1 and inputs[0].name=='images' and inputs[0].shape==shape and inputs[0].type=='tensor(float)','Unexpected model input')
    names=['logits'] if kind=='surface' else ['boxes','probabilities']
    require([x.name for x in outs]==names and all(x.type=='tensor(float)' for x in outs),'Unexpected model outputs')
    raw_outputs(s.run(None,{'images':np.zeros(shape,np.float32)}),kind)
    return s

class SpatialSessions:
    def __init__(self,paths,threads=1,detail_mode='adaptive'):
        self.sessions={k:new_session(paths[k],k,threads) for k in NAMES if k!='detail' or detail_mode!='off'}
    def infer(self,kind,im):
        session=self.sessions[kind]
        if kind=='surface':
            x,g=prepare(im,(320,192));return {'mask':surface_mask(session.run(None,{'images':x}),g)}
        if kind=='wide':
            x,g=prepare(im);return {'objects':crop_detections(session.run(None,{'images':x}),kind,g)}
        if kind!='detail':raise ValueError('Unknown spatial model')
        w,h=im.size;grid=tiles(w,h);out=[]
        for rect in grid:
            x,g=prepare(im.crop(rect));boxes=crop_detections(session.run(None,{'images':x}),kind,g)
            for b in boxes:b['xyxy']=full_box(b['xyxy'],rect,w,h)
            out.extend(boxes)
        return {'objects':merge_detail(out),'detail_views':len(grid)}

def verify_package(folder):
    folder=Path(folder);p=folder/'manifest.json';require(p.is_file() and not p.is_symlink(),'Missing runtime manifest; run offline preparation first')
    m=json.loads(p.read_text(encoding='utf-8'))
    require(m.get('schema')==SCHEMA and m.get('status')=='PARITY_PASSED_EXPERIMENTAL' and m.get('recognition_acceptance')=='NOT_GRANTED' and m.get('navigation_acceptance')=='NOT_GRANTED','Unapproved runtime disposition')
    require(m.get('source_hashes')==SOURCE_HASHES and m.get('scene_sha256')==SCENE_HASH and m.get('profile')==PROFILE and m.get('surface_threshold')==SURFACE_SCORE and m.get('surface_policy')==SURFACE_POLICY and m.get('plan_sha256')==PLAN_HASH and m.get('reviews_sha256')==REVIEWS_HASH,'Frozen source contract mismatch')
    require(m.get('threads') in (1,2) and m.get('parity_frames')==58 and m.get('parity_failures')==0,'Missing successful parity evidence')
    require(set(m.get('files',{}))==set(FILES.values())|{'parity.json','benchmark.json'},'Unexpected package manifest entries')
    require({p.name for p in folder.iterdir()}==set(m['files'])|{'manifest.json'},'Unexpected package inventory')
    for name,h in m['files'].items():
        f=folder/name;require(f.is_file() and not f.is_symlink() and sha(f)==h,'Package fingerprint mismatch: '+name)
    parity=json.loads((folder/'parity.json').read_text(encoding='utf-8'));bench=json.loads((folder/'benchmark.json').read_text(encoding='utf-8'))
    require(parity.get('frames')==58 and parity.get('failures')==0 and parity.get('threads')==m['threads'] and bench.get('selected_threads')==m['threads'],'Runtime evidence does not match manifest')
    require(len(parity.get('operating_decisions',[]))==58 and all(set(r.get('results',{}))==set(NAMES) and all(x.get('pass') is True for x in r['results'].values()) for r in parity['operating_decisions']),'Incomplete operating parity evidence')
    require(set(parity.get('raw_outputs',{}))==set(NAMES) and all(parity['raw_outputs'][k].get('failed_outputs')==0 and parity['raw_outputs'][k].get('calls')==n for k,n in {'wide':58,'detail':522,'surface':58}.items()),'Incomplete raw output parity evidence')
    require(parity.get('surface_policy')==SURFACE_POLICY,'Surface decision policy evidence missing')
    for r in parity['operating_decisions']:
        q=r['results']['surface']
        require(all(q.get(k)==0 for k in ('unexplained_legacy_mismatches','reference_mask_mismatches','new_confident_pixels','unexplained_abstentions','policy_mask_mismatches','raw_bound_violations')) and isinstance(q.get('added_unknown_fraction'),(int,float)) and 0<=q['added_unknown_fraction']<=SURFACE_MAX_ABSTENTION_FRACTION,'Surface uncertainty gate evidence missing')
    return m

class ONNXSpatialModels(SpatialSessions):
    def __init__(self,folder,detail_mode):
        self.folder=Path(folder);m=verify_package(self.folder);self.manifest_hash=sha(self.folder/'manifest.json')
        self.paths={k:(self.folder/v,m['files'][v]) for k,v in FILES.items()}
        super().__init__({k:p for k,(p,h) in self.paths.items()},m['threads'],detail_mode)
    def verify(self):
        verify_package(self.folder);require(sha(self.folder/'manifest.json')==self.manifest_hash,'Runtime manifest changed')

"""Offline experimental training; test recording is never loaded by the model."""
import argparse, csv, hashlib, json, random, time, sys
from pathlib import Path

EXPORTS = [("Perseus-Boarding-002", "Perseus-Boarding-002-Elevator-v02-Final-Annotations.csv", "9d0185ae8c6c4a34d77c7a7a263e2115e08ed9535c578dbc2b68b70cf104b887"), ("Perseus-Boarding-003", "Perseus-Boarding-003-Final-Annotations.csv", "906a7791333a93d6e301e3f20a05e0fd1142b0a75978796f9c5da86b21ed96c7")]
ASSIGN = {"rec02_elevator":"train","rec05_elevator":"train","rec06_elevator":"train","rec03_elevator":"validation","rec07_elevator":"validation","rec08_elevator":"test"}
def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def save_json(p, value):
    tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_text(json.dumps(value,indent=2),encoding='utf-8'); tmp.replace(p)
def samples(workspace, labels):
    groups={'train':[], 'validation':[]}; seen=set()
    for name, filename, expected in EXPORTS:
        export=workspace/'Exports'/filename
        if digest(export)!=expected: raise ValueError('Export fingerprint mismatch: '+filename)
        root=(workspace/'Datasets'/name).resolve()
        with export.open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f):
                split=ASSIGN.get(row['recording'])
                if split not in groups or row['quality'].lower()!='keep': continue
                rel=Path(row['image']); path=(root/rel).resolve(); tags=set(json.loads(row['labels']))
                if rel.is_absolute() or not path.is_relative_to(root) or not path.is_file() or path in seen or not tags or tags-set(labels): raise ValueError(f'Invalid sample: {path}')
                seen.add(path); groups[split].append((path,[float(l in tags) for l in labels]))
    if [len(groups[k]) for k in groups]!=[385,200]: raise ValueError('Unexpected split counts')
    return groups

def main():
    p=argparse.ArgumentParser(); p.add_argument('--workspace',type=Path,required=True); p.add_argument('--processing',type=Path,required=True); p.add_argument('--output',type=Path,required=True); p.add_argument('--smoke',action='store_true'); a=p.parse_args()
    import torch, torchvision, numpy as np, PIL, psutil
    from PIL import Image, ImageOps
    from torch.utils.data import Dataset, DataLoader
    from torchvision import transforms as T
    cfg=json.loads((Path(__file__).resolve().parents[1]/'configs/perseus-boarding-v02.json').read_text()); labels=cfg['labels']; groups=samples(a.workspace,labels)
    weights=a.processing/'Cache/torch/hub/checkpoints/mobilenet_v3_small-047dcff4.pth'
    if digest(weights)!=cfg['weights_sha256']: raise ValueError('Weights fingerprint mismatch')
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported(): raise RuntimeError('CUDA BF16 required')
    random.seed(cfg['seed']); np.random.seed(cfg['seed']); torch.manual_seed(cfg['seed']); torch.cuda.manual_seed_all(cfg['seed'])
    torch.backends.cudnn.benchmark=False; torch.backends.cudnn.deterministic=True
    class Images(Dataset):
        def __init__(self, rows, train):
            self.rows=rows; self.transform=T.Compose(([T.ColorJitter(.15,.15,.10)] if train else [])+[T.ToTensor(),T.Normalize([.485,.456,.406],[.229,.224,.225])])
        def __len__(self): return len(self.rows)
        def __getitem__(self,i):
            path,y=self.rows[i]
            with Image.open(path) as im: x=ImageOps.pad(im.convert('RGB'),(cfg['image_size'],)*2,method=Image.Resampling.BILINEAR,color=(0,0,0))
            return self.transform(x),torch.tensor(y,dtype=torch.float32)
    loaders={k:DataLoader(Images(v,k=='train'),batch_size=cfg['batch_size'],shuffle=k=='train',num_workers=0,pin_memory=True) for k,v in groups.items()}
    model=torchvision.models.mobilenet_v3_small(weights=None); model.load_state_dict(torch.load(weights,map_location='cpu',weights_only=True)); model.classifier[-1]=torch.nn.Linear(model.classifier[-1].in_features,len(labels)); model.cuda()
    opt=torch.optim.AdamW([{'params':model.features.parameters(),'lr':cfg['backbone_lr']},{'params':model.classifier.parameters(),'lr':cfg['classifier_lr']}],weight_decay=cfg['weight_decay'])
    positives=torch.tensor([y for _,y in groups['train']]).sum(0); loss_fn=torch.nn.BCEWithLogitsLoss(pos_weight=((385-positives)/positives.clamp_min(1)).clamp(.5,10).cuda())
    a.output.mkdir(parents=True,exist_ok=False); save_json(a.output/'config.json',{**cfg,'smoke':a.smoke,'python':sys.version,'torch':torch.__version__,'torchvision':torchvision.__version__,'numpy':np.__version__,'pillow':PIL.__version__,'gpu':torch.cuda.get_device_name(0),'pos_weight':loss_fn.pos_weight.tolist()}); save_json(a.output/'dataset-fingerprints.json',{filename:h for _,filename,h in EXPORTS})
    history=[]; best=-1.; stale=0; start=time.perf_counter(); torch.cuda.reset_peak_memory_stats(); peak_ram=0
    for epoch in range(1, (1 if a.smoke else cfg['epochs'])+1):
        model.train(); total=0.; n=0
        for x,y in loaders['train']:
            x,y=x.cuda(non_blocking=True),y.cuda(non_blocking=True); opt.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=torch.bfloat16): loss=loss_fn(model(x),y)
            if not torch.isfinite(loss): raise RuntimeError('Nonfinite loss')
            loss.backward(); opt.step(); total+=loss.item()*len(y); n+=len(y); peak_ram=max(peak_ram,psutil.Process().memory_info().rss)
            if a.smoke: break
        model.eval(); pred=[]; truth=[]
        with torch.inference_mode():
            for x,y in loaders['validation']:
                pred.append((model(x.cuda()).sigmoid().cpu()>=cfg['threshold'])); truth.append(y.bool())
                if a.smoke: break
        q=torch.cat(pred); y=torch.cat(truth); tp=(q&y).sum(0).float(); fp=(q&~y).sum(0).float(); fn=(~q&y).sum(0).float(); f1=2*tp/(2*tp+fp+fn).clamp_min(1)
        metrics={'epoch':epoch,'train_loss':total/n,'macro_f1':f1.mean().item(),'exact_match':(q==y).all(1).float().mean().item(),'label_accuracy':(q==y).float().mean().item(),'per_label':{l:{'f1':f1[i].item(),'precision':(tp[i]/(tp[i]+fp[i]).clamp_min(1)).item(),'recall':(tp[i]/(tp[i]+fn[i]).clamp_min(1)).item(),'support':int(y[:,i].sum())} for i,l in enumerate(labels)}}
        history.append(metrics); save_json(a.output/'history.json',history); line=json.dumps(metrics); print(line,flush=True)
        with (a.output/'training.log').open('a',encoding='utf-8') as f: f.write(line+'\n')
        checkpoint={'model_state_dict':model.state_dict(),'optimizer_state_dict':opt.state_dict(),'epoch':epoch,'labels':labels,'config':cfg}
        def checkpoint_save(name):
            tmp=a.output/(name+'.tmp'); torch.save(checkpoint,tmp); tmp.replace(a.output/name)
        checkpoint_save('last.pt')
        if metrics['macro_f1']>best+0.0001:
            best=metrics['macro_f1']; stale=0; checkpoint_save('best.pt'); save_json(a.output/'best-metrics.json',metrics)
        else: stale+=1
        if stale>=cfg['patience']: break
    save_json(a.output/'resource-metrics.json',{'elapsed_seconds':time.perf_counter()-start,'peak_cuda_allocated_bytes':torch.cuda.max_memory_allocated(),'peak_cuda_reserved_bytes':torch.cuda.max_memory_reserved(),'peak_sampled_process_rss_bytes':peak_ram}); print('FINAL RESULT: PASS')
if __name__=='__main__': main()

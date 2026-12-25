import importlib.util, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('training',ROOT/'scripts/train_perseus_boarding_v02.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def test_split_isolation():
    assert [k for k,v in m.ASSIGN.items() if v=='test']==['rec08_elevator']
    assert len(m.ASSIGN)==6
def test_config():
    c=json.loads((ROOT/'configs/perseus-boarding-v02.json').read_text()); assert len(set(c['labels']))==16; assert c['epochs']==50 and c['patience']==10 and c['image_size']==320
def test_digest(tmp_path):
    p=tmp_path/'x'; p.write_bytes(b'abc'); assert m.digest(p)=='ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
def test_atomic_json(tmp_path):
    p=tmp_path/'x.json'; m.save_json(p,{'a':1}); assert json.loads(p.read_text())=={'a':1}; assert not p.with_suffix('.json.tmp').exists()

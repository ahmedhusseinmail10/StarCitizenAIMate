import importlib.util
from pathlib import Path
import cv2
import numpy as np
import pytest
spec = importlib.util.spec_from_file_location('collector', Path(__file__).parents[1]/'scripts'/'prepare_perseus_dataset.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def test_extract(tmp_path):
    video = tmp_path/'sample.avi'
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'MJPG'), 10, (64,48))
    assert writer.isOpened()
    for i in range(20):
        writer.write(np.full((48,64,3), i, np.uint8))
    writer.release()
    rows, fps, count = m.extract(video, tmp_path/'frames')
    assert count == 20 and len(rows) == 4
    assert [r[1] for r in rows] == [0,5,10,15]
    assert all(r[3:] == (64,48) for r in rows)
    with pytest.raises(FileExistsError):
        m.extract(video, tmp_path/'frames')

def test_hash(tmp_path):
    f=tmp_path/'file'; f.write_bytes(b'abc')
    assert m.digest(f)=='ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'

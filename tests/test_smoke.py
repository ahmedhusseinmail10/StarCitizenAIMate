import pytest
import numpy as np
import cv2
import torch
import onnx
import onnxruntime as ort
from onnx import helper, TensorProto

def test_cv():
    a=np.zeros((1080,1920,3),dtype=np.uint8)
    assert cv2.resize(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),(640,640)).shape==(640,640)

def test_cpu():
    x=helper.make_tensor_value_info('x',TensorProto.FLOAT,[1,3])
    y=helper.make_tensor_value_info('y',TensorProto.FLOAT,[1,3])
    g=helper.make_graph([helper.make_node('Relu',['x'],['y'])],'test',[x],[y])
    m=helper.make_model(g,opset_imports=[helper.make_opsetid('',17)],ir_version=9)
    onnx.checker.check_model(m)
    s=ort.InferenceSession(m.SerializeToString(),providers=['CPUExecutionProvider'])
    assert np.array_equal(s.run(None,{'x':np.array([[-1,2,-3]],dtype=np.float32)})[0],[[0,2,0]])

@pytest.mark.skipif(not torch.cuda.is_available(),reason='CUDA unavailable')
def test_gpu():
    a=torch.rand((4096,4096),device='cuda')
    assert torch.isfinite(a@a).all().item()
    m=torch.nn.Linear(1024,256).cuda()
    o=torch.optim.AdamW(m.parameters())
    loss=m(torch.randn(64,1024,device='cuda')).square().mean()
    assert torch.isfinite(loss).item()
    loss.backward(); o.step(); torch.cuda.synchronize()

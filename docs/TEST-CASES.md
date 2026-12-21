# Environment test cases
- AIM-ENV-TC-001: Python isolation. Observed: Python 3.12.10; executable and pip in .venv.
- AIM-ENV-TC-002: Workspace creation. Observed: 10 directories created across G F D E.
- AIM-ENV-TC-003: Git sync. Observed: 3eff3fd pushed; main clean and synchronized before snapshot.
- AIM-ENV-TC-004: PyTorch installation. Observed: 2.12.0+cu130; torchvision 0.27.0+cu130.
- AIM-ENV-TC-005: Supporting libraries. Observed: pip reported successful installation.
- AIM-ENV-TC-006: Dependency compatibility. Observed: No broken requirements found.
- AIM-ENV-TC-007: Imports. Observed: All imports passed; CUDA True; Azure and CPU providers listed.
- AIM-GPU-TC-001: CUDA detection. Observed: RTX 4080 SUPER; CUDA 13.0; True.
- AIM-GPU-TC-002: GPU properties. Observed: 15.99 GiB; capability 8.9; 1 GPU; BF16 True.
- AIM-GPU-TC-003: Matrix calculation. Observed: 4096x4096; finite; 60.51 ms; 136.12 MiB allocated.
- AIM-GPU-TC-004: Training step. Observed: AdamW step completed; loss 1.345979928970337; cuda:0.
- AIM-VIS-TC-001: OpenCV. Observed: 1080x1920x3 to 640x640 grayscale.
- AIM-INF-TC-001: CPU inference. Observed: ReLU [-1,2,-3] -> [0,2,0]; CPUExecutionProvider.

Product cases: tests/acceptance-cases.csv.

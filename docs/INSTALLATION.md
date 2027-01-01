# Windows setup

## Run the dashboard

Use a Windows x64 checkout with Python 3.12 and Tk installed. Keep `AIMate.exe`, `scripts`, `assets` and `installer` together. From PowerShell in the checkout root, create the environment the launcher expects. The dashboard and live routes use CPU inference.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install numpy pillow opencv-python psutil onnxruntime
.\AIMate.exe
```

Approve the Windows administrator prompt to open AIMate. Windows Graphics Capture and the installed English Windows OCR language support are used for screen-based actions. The launcher and Windows capture and OCR helpers can be rebuilt from the [installer sources](../installer/README.md).

## Enable live boarding

Restore the recognition images and voice clips from your authorized Development folder. The restore command copies only the files listed in the [local asset inventory](../boarding/local-assets.json). These files stay on your machine. Replace the example path with the folder containing `POC-Boarding-Route-01` and its sibling training folders.

```powershell
.\.venv\Scripts\python.exe scripts\boarding_assets.py --source 'G:\AIMate-Deployment\Development'
.\.venv\Scripts\python.exe scripts\boarding_assets.py
```

The second command checks that every runtime reference is present. Add `--include-tests` to both commands to restore and check local replay fixtures as well. An existing complete installation can also select an external route pack with `AIMATE_BOARDING_ROOT`. That option runs the workers from the selected pack. Use the copy command above to run the workers from this checkout.

Install FFmpeg with the Windows `gfxcapture` filter and put `ffmpeg.exe` on PATH. Check the filter with `ffmpeg -filters | Select-String gfxcapture`. Set `AIMATE_SPATIAL_MODEL_DIR` to the folder containing your authorized spatial model pack before starting the dashboard. It contains `wide.onnx`, `detail.onnx`, `surface.onnx`, `manifest.json`, `parity.json` and `benchmark.json`. The worker checks the expected package before use. Model weights and gameplay captures are distributed separately from this source checkout.

Once the local components are in place, follow the [boarding guide](BOARDING.md). You can run the public dashboard tests without playing the game.

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q tests/test_runtime_action_queue.py tests/test_boarding_trigger.py tests/test_boarding_assets.py
```

## Training environment

For the original CUDA training environment, use Windows x64, Git, Python 3.12 and Visual Studio Community with the .NET desktop workload where its license applies. Run `scripts/Setup-Environment.ps1`, then `scripts/Validate-Environment.ps1` from PowerShell. Setup installs the pinned CUDA PyTorch wheels and the remaining packages in `requirements-lock.txt`. Review dependency licenses before redistribution.

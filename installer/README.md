# installer
Open `AIMate.exe` in the checkout root to launch the runtime with the project's existing Windows Python environment. Keep the executable alongside `.venv`, `scripts` and `assets`.

The dashboard looks for the boarding worker and its visual references together under `boarding\POC-Boarding-Route-01`. The two turret training folders and the shared vision workers belong alongside that folder. Existing installations can continue using the route pack under `G:\AIMate-Deployment\Development`. To use a trusted complete pack elsewhere, set `AIMATE_BOARDING_ROOT` to its parent directory before opening the dashboard. For example, use this in PowerShell:

```powershell
$env:AIMATE_BOARDING_ROOT = 'D:\AIMate\routes'
.\AIMate.exe
```

The source distribution omits private reference images. Live boarding requires a local pack containing those images.

The training runtime also uses `installer\WindowSample.exe`. Rebuild it from the checkout root with `.\installer\build-window-sample.ps1`. It uses the installed x64 .NET Framework compiler and Windows metadata. Its `--self-test` writes a cropped synthetic BMP to standard output without opening a window or starting a capture session.

Build the on-device English Windows OCR helper with `.\installer\build-prompt-ocr.ps1`. Keep both helpers in the installer folder.

Rebuild the launcher with `.\installer\build-launcher.ps1`. Its embedded manifest requests administrator privileges through Windows UAC. The runtime inherits the launcher's token.

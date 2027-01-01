# Architecture

## Windows companion

`AIMate.exe` starts the Python/Tk dashboard in `scripts/aimate_boarding_runtime.py` using the checkout's Windows environment. The dashboard owns the action list, settings, and party and mission controls. The action queue starts one boarding action at a time and displays the result reported by its worker.

`scripts/runtime_boarding.py` selects the local route pack and manages worker processes. Workers under `boarding/` combine screen capture, reference matching, OCR and spatial inference to find waypoints, decide on the next movement and check the resulting view. Boarding recognition data, model weights and diagnostic frames remain local. See the [Windows setup](INSTALLATION.md) and the [boarding guide](BOARDING.md).

## Research and proposed components

The independent simulator supplies synthetic frames and configurable profiles. The desktop training tools use Python and PyTorch. Research proposals include a .NET/WPF interface, a patch manager with checksums and rollback, optional authenticated LAN processing and an embedded SQLite database. These proposals are documented in the [roadmap](../ROADMAP.md).

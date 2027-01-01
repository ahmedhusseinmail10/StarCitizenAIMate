# Perseus crew and boarding actions

Use the Crew & Boarding controls in the AIMate dashboard to queue these actions. Return focus to the Star Citizen game window after queuing. The live route was trained on the RSI Perseus in the Levski XL hangar with a 3840 × 2160 client. The four actions use landmarks and an on-foot or seated HUD to confirm arrival before the queue advances.

| Action | Starting position | Verified endpoint |
| --- | --- | --- |
| Board Ship | On foot, facing the RSI Perseus with its name and distance visible | Inside the cargo room, about five meters beyond the personnel lift |
| Board Lower Turret | On foot in the cargo room facing LOWER DECK, beside the yellow ladder | In the lower seat, after the two automatic doors and stairs |
| Board Upper Turret | On foot in the same starting room | In the upper seat, after the yellow ladder, catwalk, TORPEDO BAY and upper station doors |
| Exit Turret | Seated at a verified turret station | Back on foot after holding Y |

On the exterior approach, the worker centers on the rear landing gear, follows the front leg to the ELEVATOR marker, and slows near the calling position. It checks the lift between exterior F taps, enters when it recognizes the lowered platform, then holds F and left-clicks UP once. Once it recognizes the raised lift, it turns toward the interior and walks into the ship. Distance inside is estimated from the walking time.

On the upper route, W is released at the ladder crest. The character turns left on the upper landing, follows the blue railing all the way to the end wall and turns left again. At the middle TORPEDO BAY door, the worker uses lateral alignment and shorter forward steps to open the door. The worker proceeds down the red corridor, enters the upper seat with F and checks the seated view. The [upper route guide](../Perseus-Upper-Turret-Training/route-notes.md) and [lower route guide](../Perseus-Lower-Turret-Training/route-notes.md) document the demonstrated landmarks.

Confirmed arrivals have spoken feedback. Pause or Stop releases the action's inputs. The dashboard and worker also check game focus, window identity, capture consistency and input ownership. Local diagnostics for a run are written to its temporary AIMate action directory. A change to the game's HUD, geometry, resolution or camera position can prevent a landmark from matching.

## Running the checked-out worker

Use the repository's Windows dashboard and its Python environment. Restore the authorized local asset pack using the repository's setup instructions before running the actions. The relative paths under `boarding/` are listed in [the asset inventory](../local-assets.json). The two turret training packages include additional checkpoint lists. Existing installations can select their own boarding directory with `AIMATE_BOARDING_ROOT`.

The ship approach uses a Windows FFmpeg build with `gfxcapture` on PATH, Windows English OCR and the private spatial model package. Set `AIMATE_SPATIAL_MODEL_DIR` to the directory containing `wide.onnx`, `detail.onnx`, `surface.onnx`, `manifest.json`, `parity.json` and `benchmark.json`. The detector validates the model package and authored helper locally at startup. The pinned LIVE-11 files and the B1 helper retain their original bytes for these checks.

## Replaying the tests

Restore the test assets in the asset inventory as well as the runtime references. For tests that replay the independent full walkthrough, set `PERSEUS_FRAME_DIR` to the directory containing the `lower/` and `upper/` numbered JPEG sequences. The replay uses the included Windows OCR helper in `installer/PromptOcr.exe`. To rebuild it, run `installer/build-prompt-ocr.ps1`. Run the tests from the repository root with the application's Python environment.

```powershell
.\.venv\Scripts\python.exe -m pytest -q boarding/POC-Boarding-Route-01 boarding/Perseus-Lower-Turret-Training boarding/Perseus-Upper-Turret-Training
```

The replay tests read existing views and exercise the route logic. A live boarding trial also depends on the current game session, frame timing and the character's starting pose.

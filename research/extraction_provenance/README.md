# Synthetic clip-to-frame provenance

Run these commands from this directory with Python 3.11 or later, NumPy and an OpenCV build with FFmpeg MJPEG/AVI and PNG support. Tested on Windows with Python 3.12.10, OpenCV 5.1.0 and NumPy 2.5.5.

```powershell
python -I -B test_synthetic_extract.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
python -I -B synthetic_extract.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

The experiment generates a 12-frame, 64 × 48, single-video-stream AVI in a fresh temporary directory. It hashes the finished source and keeps that pin in memory. The plan fixes indices 2 and 9 before generation. A sequential decode exports each selection as a lossless PNG. A second capture reopens the AVI, starts counting from zero and regenerates the selections without using the manifest to choose frames or paths. Verification compares the complete manifest, the exact export membership, each PNG's bytes and its decoded pixels. The program prints a JSON receipt only after verification. The temporary source and exports are removed when the run exits normally.

Each row identifies the zero-based index, native dimensions, BGR8 interleaved row-major pixel format, SHA-256 of decoded pixel bytes and separate SHA-256 of encoded PNG bytes. Stream 0 is known from construction. The receipt identifies OpenCV, its version, backend, build-information hash and the build's libavcodec report when available. Container PTS and timebase are unmeasured and recorded as null. The writer's nominal frame rate supplies neither measurement.

### Independent index check

The tests read fixed PNG filenames and check a background patch below the moving rectangle (rows 32–39, columns 16–47). The generator gives adjacent frames blue levels 12 units apart. The tests specify the expected levels directly: 44 and 128 at the default selections 2 and 9, and 20 and 152 at the boundaries 0 and 11 in a separate test plan. The median blue level may differ by up to 5 units to allow for lossy MJPEG and color conversion. This keeps adjacent acceptance ranges disjoint. A different codec build can fail this fixture tolerance.

In a disposable copy, inserting `index = (index - 1) % FRAME_COUNT` immediately before the selection check shifted both decode passes identically and preserved the number of exports. The six original tests passed. The index tests rejected all four exported identities. This checks the mapping from generated frame content to export labels at those four positions. It adds no independent decoder, checks no other positions or timestamps, and makes no claim about real footage or reviewer independence.

The tests include a same-size frame substitution with its own correct PNG hash, replacement of the source, an incorrect index or pixel hash, missing and extra outputs, and a repeat in a fresh directory. Both passes use the same decoder implementation and encoder settings. Byte reproducibility is scoped to this environment. The experiment assumes a private, stable temporary directory; it does not lock inputs against concurrent replacement. Its in-memory source pin supplies no external chain of custody. Success establishes repeatable extraction for this generated clip only. Real acquisition provenance, authoritative timing and reviewer independence require separate controlled records and custody.

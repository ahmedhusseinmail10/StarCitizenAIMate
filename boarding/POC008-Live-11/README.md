# LIVE-11 | Alongside lift finder

Double-click Start-Live.cmd and explicitly choose a windowed source with free space beside it. Press Start and return focus to that source. The coverage line and overview refer to its entire eligible client. VERIFYING clears the evidence while screen and window paint are being checked. NO CANDIDATE means a fresh, accepted image produced no qualifying platform. Focus loss, ordinary obstruction, overlap and Stop retain the LIVE-10 behavior. Locations and scores remain unverified.

## What changed

The detector and threshold (0.47) are unchanged. When the ordinary pass reports a platform, keep its output. Otherwise, run the same detector on a slightly shifted copy of the current RGB image. A single interior platform box triggers a second pass with the opposite offset. Undo both shifts in image coordinates. Only two single boxes with at least 0.60 IoU, each qualifying at the existing threshold, can supply a fallback candidate. Use the higher-scoring mapped box. Reject border/padding contacts and disagreements. The offsets correspond to roughly four horizontal and two vertical input pixels at the 320-pixel model scale. Neither inference nor matching uses any previous frame. This may introduce false positives elsewhere or abstain near a border. Longer processing can reduce live throughput or cause an already-old capture to expire.

## Separate capture and detection evidence

The paired direct-pixel test used the rec07 development still 00001859.jpg in the same 1216x684 composition as the slow demonstration. The fixed sequence used 120 indexed translations, horizontal amplitude 70 and vertical amplitude 20 pixels (Pillow wraparound, as in the fixture). No GUI capture or verification ran in this comparison. For every baseline miss the highest raw platform score fell below 0.47 (range 0.28474 to 0.46926). This isolates a detector response to translation.

- Sequence: LIVE-10 had 84 candidate frames/84 boxes and 36 empty. LIVE-11 had 90 candidate frames/90 boxes and 30 empty. Six were newly recovered; all original hits were preserved. On/off changes were 23 and 19. Every emitted box overlapped the correspondingly translated unshifted detector box at IoU >=0.50. This measures self-consistency; the anchor is not independent truth.
- Separate original views: 0/23 candidate frames for both builds on validation images marked confirmed empty and 0/22 for both on other-class-only images. With two fixed translations per image the counts were 0/46 and 0/44, respectively. Both also returned empty on the bare stripe fixture. These 135 negative-control presentations represent 45 distinct, correlated game views with AI-first-pass references. No additional false candidate was observed on those controls. A true general false-positive rate is unknown.
- Detector-only median/P95 on the translated sequence: 10.95/11.78 ms baseline and 11.23/35.66 ms revised. Full-resolution unshifted empty controls: 21.91/22.80 ms and 49.69/50.73 ms. Other-class unshifted controls: 21.68/23.75 ms and 49.31/50.52 ms. Includes current-image transformations, preprocessing, inference and decoding; excludes disk, desktop capture and widget presentation. The helper can make up to three model calls. Paired runs alternated execution order. Repeated inputs are not independent trials.
- The native prerecorded fixture passed candidate/blank/return, focus loss and explicit re-arm, overlap, ordinary cover, expiry and Stop during verification. Paint differences kept the display clear in all 266 sampled checks over a 1.5-second painted-layer test; after removal the candidate returned in 156 ms without manual re-arm. This does not measure recognition in live gameplay.

## Inspect and reproduce

With the visible fixture focused, press M to pause/resume motion, Space to hide/show the still and Esc to close both windows. The adjacent POC008-Live-11-Study directory contains study.py, summary.json, raw.json (each view, box, score and timing), contract_check.py, demo.py and test-result.json. The study uses the LIVE-10 baseline and a byte-identical copy of the LIVE-11 fallback. From that directory:

~~~powershell
$py='G:\StarCitizenAIMate\.venv\Scripts\python.exe'
& $py -B -I .\study.py
& $py -B -I .\contract_check.py
& $py -B -I .\demo.py test
& $py -B -I .\demo.py
~~~

Close the existing demo before rerunning windowed tests. No reserved imagery, human labels, new training, game capture or game inputs were used. These measurements support this development fixture only.

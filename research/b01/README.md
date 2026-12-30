# B01 synthetic observation and scoring

Run `python -B -m unittest -v test_contract` from this directory with Python 3.10 or later, NumPy and OpenCV. The suite was exercised with Python 3.12.10, NumPy 2.5.5 and OpenCV 5.1.0.

The optical reader accepts a calibration provider, typed glyphs and template rectangles. The adapter records name hits, chevron search bounds, range text and rival components. A skipped search, an empty search and a hit have different meanings. The sequence compares decoded BGR bytes across ordered observations. A lone chevron yields a diagnostic point only. Rival boxes or multiple name candidates can produce conflict. Neither repeated geometry nor a changing pixel digest establishes ownership.

Use `Sequence.at(source, profile, time)` to query current evidence. Stop, seek, expiry, source or profile changes, gaps, rejected observations and adapter failures clear prior evidence. The tests include a paused clock and differently encoded copies of identical synthetic pixels.

In this synthetic contract, a negative, NaN, or infinite numeric time clears both the evidence and the sample-order watermark. The next call can accept an older sample without an explicit seek.

The scorer consumes an ordered frame inventory, adjudicated encounter partition and prediction for every frame. Its caller supplies expected inventory, key and release digests separately. The second observation (or only observation) anchors each encounter. The scorer distinguishes abstention, assignment to a wrong object, false association and unresolved overlap. Tests generate their own truth and pins; they exercise scoring mechanics without making an independent custody claim.

The original Windows verifier, path allowlist, release seals, recording-specific calibration and review evidence are outside this extraction. It measures synthetic contract behavior only.

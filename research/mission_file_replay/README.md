# Observe supplied notification frames

This Windows CLI runs the desktop `WindowsPromptOCR.classify` on individual RGB PNGs. It writes one historical observation per supplied frame as JSON Lines on stdout. There is no action, capture, settings or live-state API. The earlier mission-preview experiment is a separate program.

## Inputs and trust

### Preparing pre-extracted frames

On Windows, in a private local working directory, supply the source by canonical absolute path and choose a new JSON filename beside the PNGs. Pass a UTF-8 JSON plan on stdin. This example uses synthetic clock values. For a recording, supply documented times in the adapter's millisecond clock convention. If either time is unavailable, defer preparation.

```json
{"lane":"generated","mode":"still","session":"example","frames":[{"file":"panel.png","index":19,"source_ms":41,"available_ms":78}]}
```

```powershell
$planJson | & $python -I -B research/mission_file_replay/prepare.py --source $source --output $newManifest
if ($LASTEXITCODE -ne 0) { throw "Check destination and receipt before retrying" }
```

The command prints the published manifest's SHA-256. Use it as the expected manifest digest on replay and retain its provenance separately. Optional `source_sha256` on the plan and `png_sha256` on each frame check independently supplied prior digests. Without prior pins a changed, otherwise valid input produces its current hash. The preparer hashes the entire nonempty source as opaque bytes and each named PNG as encoded bytes and decoded RGB. It copies the index, source/availability times, lane and session from the plan. It performs no extraction, infers no clocks, and cannot establish video membership, split permission, labels, identity or outcome. Replay rechecks the PNGs but does not reopen the source.

Input handles remain pinned through publication. The sole output is published using a flushed same-directory staging file and Windows no-overwrite rename. Use a private directory without untrusted writers. Normal validation/write failures leave the final output absent or preserve an existing destination; an abrupt process or host loss may leave a staging file. Large plans can fail on local handle limits. No recursive cleanup is used by the preparer. Run `python -I -B research/mission_file_replay/test_prepare.py --reader $reader` for generated-only tests.

### Recovering a missing digest

Publication and digest delivery are separate. Earlier versions could exit 120 during interpreter shutdown after publication or verification. If the CLI detects a digest write failure after either operation succeeds, it attempts a diagnostic on stderr and exits 3 even if that pipe is also closed. With both pipes closed the caller receives no digest or diagnostic. An interrupted process, a missing receipt or a nonzero exit alone cannot establish which bytes are present. Use the read-only recovery procedure below.

1. Preserve the destination, exact original plan, inputs and any independently retained pins. If the destination exists, run the following with a working stdout. Verification rechecks supplied pins and compares the existing bytes with the exact serialization produced from the supplied plan and current inputs. It never creates, repairs or replaces the destination.

   ```powershell
   $planJson | & $python -I -B research/mission_file_replay/prepare.py --source $source --output $newManifest --verify-existing
   ```

2. Use the returned digest only after exit 0 and receipt of the full SHA-256. Compare it with an independently retained manifest pin if available. Without independently preserved prior pins, a match establishes present consistency only. It cannot identify the original publisher or historical inputs, connect a PNG to a recording, or establish measured timing.
3. On mismatch, malformed output, unreadable inputs or uncertain destination status, preserve everything and resolve the discrepancy. Only after confirming that the intended destination is absent, rerun ordinary preparation with the original plan and available pins. A concurrent winner remains protected by the no-overwrite rename. Recovery requires no deletion.

Supply an absolute canonical local manifest path, its expected SHA-256 from a trusted inventory, and the canonical path to the inspected desktop reader. Use an existing Python environment with Pillow, NumPy and Windows English OCR. Use opaque session aliases. Keep the manifest and its approved PNGs together. No wildcard discovery occurs.

```powershell
& $python -I -B research/mission_file_replay/observe.py --reader $reader --manifest $manifest --manifest-sha256 $expected
& $python -I -B research/mission_file_replay/test_observe.py --reader $reader
```

Required manifest structure (replace the digest placeholders before use):

```json
{"schema":"ocr-files-v1","lane":"generated","mode":"still","session":"example-1",
 "source_sha256":"<declared source digest>","frames":[
  {"file":"example.png","index":0,"source_ms":0,"available_ms":0,
   "png_sha256":"<encoded PNG digest>","rgb_sha256":"<native row-major RGB bytes digest>"}]}
```

An independent still has exactly one row. Only for a standalone untimed still may both clocks be zero by convention, with a separate manifest for each still. Those zeros express a local replay origin and provide no timing measurement. A still extracted from a recording with unknown source or availability time must be deferred, even in one-row mode. Sequence mode requires strictly increasing source indices and millisecond timestamps, nondecreasing supplied availability and availability at or after source time. An index skip or source-clock gap above 1200 ms opens a new segment. Availability lag of 500 ms or more yields unknown without OCR. These are replay conventions. Acquisition, continuity, pixel extraction, true event onset and clock synchronization require separate evidence.

The adapter checks the manifest digest before parsing, rejects extra fields and duplicate names/keys, accepts only generated or development manifests, and checks both digests against the same bytes it decodes. The source digest and lane are **declarations**. Manifest integrity cannot establish the source relationship, development authorization or independent labels. An operator must establish membership and permission externally before supplying a development manifest. Full client (3840 × 2160) and cropped viewport (980 × 525) PNGs must already contain the intended layout. Geometry alone cannot verify crop origin. Single-image RGB PNG only. Inputs are bounded to 2048 rows, 1 MiB of JSON and 40 MiB per PNG.

The adapter reuses the review package's Windows handle checks to reject redirected paths and hard-linked files. The manifest, reader, helper and PNGs must be on fixed local drives. It hashes and compiles the inspected reader bytes directly. It verifies the helper and keeps the executable and its ancestor handles pinned against write/delete while classifying.

| Executable dependency | Required SHA-256 |
| --- | --- |
| `scripts/prompt_ocr.py` | `1c4bd30e804d700671a0032ca6386e4c971530490c3500979301026ab08b44d7` |
| `installer/PromptOcr.exe` | `b8ae46fbdbf4590f0b19847c37e5a2b4d4dd212d0d1647c40b0fe9ce5f77e595` |

The inspected reader crops the panel and compass, uses in-memory BMP stdin, and performs layout/retry and clear-HUD checks. Inspection of `installer/PromptOcr.cs` found stdin bitmap decoding and Windows OCR. The binary pin identifies the installed executable used here. Reproducible binary-to-source correspondence and the transitive Windows/Python environment are outside this check.

The context-managed classifier retires before releasing the helper pin, waits for an in-flight classification to finish, and rejects subsequent calls. The general Replay API can instead receive a test callback. Its result must be an exact pair of plain strings in the classifier's state/diagnostic vocabulary. Matching this vocabulary is a format check. Only the CLI constructs and invokes the pinned classifier by design.

## Reading the observations

States are shared-mission banner, party-invitation banner, no prompt, unknown, conflict or failure. Conflict requires both recognized heading texts at their respective locations in the same primary panel read. The wrapper observes that read without running a second OCR pass. Unreadable contradictions may yield unknown. Each output identifies its manifest, declared source, session, row, timestamps, verification status and classifier pins. The classifier supplies a diagnostic code. Raw OCR strings, filenames and private paths are omitted. A file, decode or OCR failure emits a stage code and the next frame starts independently.

There is no provisional sender or offer identity, party membership, accepted-list observation, or cross-frame confirmation. No borrowed OCR rows or image references escape into reports. Stop prevents another step. Reset rewinds into a new epoch. The API is sequential. A retired result is discarded on return, and Stop does not interrupt a native OCR invocation already in flight. CLI interruption exits 130. Normal completion exits 0, any per-frame failure exits 1, and rejected setup exits 2.

Each step consumes exactly one row before attempting file access. Ordinary per-row exceptions, including callback errors and invalid returns, produce a sanitized stage failure. The next step starts at the following row. Reset is the explicit rewind. Process-level interruptions abort and may leave the interrupted row without a report.

`pixels_verified` requires an encoded-digest match, PNG signature, bounded chunk lengths, CRCs, initial unique IHDR, empty terminal IEND with no following bytes, supported Pillow layout and a decoded RGB digest match. These are envelope and pixel checks, not exhaustive PNG-spec conformance. Digests supplied together do not establish custody or extraction.

Tests generate all files in disposable directories. They cover real Windows OCR on a native full frame and viewports, malformed manifests, pin failures, digest substitution, malformed/missing PNGs, stale frames, clock gaps, Stop/reset, injected OCR failure and CLI exit behavior. Recorded evaluation still needs independently scoped development evidence and independent labels. This adapter supplies no accuracy, acceptance or live-readiness result.

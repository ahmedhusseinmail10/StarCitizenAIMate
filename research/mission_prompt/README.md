# Mission prompt replay

This RB-000 experiment asks whether two generated English banner observations can support an inspectable, time-limited `mission.accept` preview. The CLI draws every panel in memory. Its only result is JSON on stdout. It has no command adapter, live setting, capture backend or saved action to resume.

## Run on Windows

From the research worktree, use the existing Python environment with Pillow, NumPy and Arial. Supply the trusted product checkout's `scripts/prompt_ocr.py` with its existing sibling-tree `installer/PromptOcr.exe` and English Windows OCR. The Python module executes when imported. These external working-copy dependencies are required for both commands. The report fingerprints the module and helper. Font and Windows OCR versions can affect recognition.

```powershell
& $python -I -B research/mission_prompt/test_replay.py --ocr-module $reader
if ($LASTEXITCODE -ne 0) { throw "Mission prompt tests failed" }
& $python -I -B research/mission_prompt/replay.py --ocr-module $reader
if ($LASTEXITCODE -ne 0) { throw "Mission prompt replay failed" }
```

## What the trace means

| Virtual ms | Generated panel or clock event | Expected observation |
| ---: | --- | --- |
| 0 | Shared contract, Amber, Sender Nova | Mission banner candidate, first citation |
| 200 | Same panel, new observation index | Mission banner, one preview citing indices 0 and 1 |
| 400 | Party invitation | Party banner, current proposal cleared |
| 600 | Both headings | Conflict |
| 800 | Empty panel | Unknown |
| 1300 | Advance clock to expiry | Unknown, no active evidence |

The fixed profile describes panel geometry (940 × 310 RGB), shared/party heading and aligned button rules from the existing classifier, and an **invented** sender row. The expected fixture string is `nova`. Neither the profile nor the replay learns an identity. Citations contain the epoch, index, acquisition time, dimensions, raw RGB SHA-256 and positioned, normalized OCR rows. Identical panels legitimately have the same hash. Two indices are two scheduled observations of those pixels.

The replay-only “next preview” setting starts off. Arming clears pending evidence. A preview consumes the setting and requires two matching observations at least 180 virtual ms apart with both citations younger than 500 virtual ms. The oldest citation sets the deadline. Missing or misplaced sender yields unknown, competing senders or headings yield conflict, and a different well-formed sender cannot qualify. A short prompt seen only once never produces a preview. State expires when the caller advances the clock through `tick` or `observe`. Stop disarms and retires current evidence. Reset starts a disarmed epoch and rejects observations tagged with a retired epoch. The API is sequential and has no asynchronous or wall-clock freshness guarantee.

The per-epoch history keeps up to 16 previews with their issuance times, deadlines and frame references. It only suppresses repeats. Even after a blank interval, two offers with the same fixture sender and title cannot be distinguished, so a second preview is withheld. At capacity, new previews are withheld until reset. Stop preserves the history for inspection, reset forgets it, and a returned report cannot authorize any action.

## Connection to the desktop diagnosis

| Static source in the product checkout | What it establishes |
| --- | --- |
| `scripts/aimate_boarding_runtime.py`, UI poll, and `scripts/runtime_game_actions.py`, `poll_auto` / capture port | Tk requests an 80 ms poll. Auto mode gates the next frame by 200 ms. Window capture uses an in-memory BMP path. Foreground and observation age are checked around recognition and dispatch. These constants do not measure end-to-end delay. |
| `scripts/prompt_ocr.py`, `read_regions`, `panel_result`, `WindowsPromptOCR`, and `installer/PromptOcr.cs` | The experiment reuses the BMP-to-Windows-OCR subprocess and heading/button geometry. Desktop classification also handles client/viewport cropping, retries and clear-HUD evidence. This slice starts at the panel and skips those paths. |
| `scripts/prompt_events.py`, `PromptEvents`, and `scripts/runtime_settings.py`, `AUTO_PROMPTS` | Desktop distinguishes shared missions from party invitations, debounces observations and rearms after clear HUD evidence. Its Auto Accept Shared Missions setting can lead directly to OS input. The experiment never imports or toggles it. |
| `scripts/mission_replay.py`, `PartyMissionTask` | The separate task replay receives party, offer ID and sequence data from its caller. The desktop classifier establishes banner type/layout only. There is no verified source here for sender identity, current party membership, unique offer identity or accepted-list outcome. |

The emitted host microseconds use a monotonic counter for pixel hashing, the OCR helper round trip, and in-process interpretation/state update. The acquisition and availability fields use a separate, scripted clock. The OCR time includes BMP serialization, subprocess startup and recognition. This run cannot attribute those costs individually or measure capture, UI contention, live deadlines, dispatch, outcome or the cause of a missed notification. No accuracy estimate follows from these fixtures.

## Coverage and next test

Four tests exercise generated pixels through the actual OCR helper, including a second sender rendered with a space before the colon. Sender-like rows count toward ambiguity even when malformed. Only the original strict fixture grammar can supply the candidate. The remaining tests inject rows, reader errors or schedule faults. Citations snapshot reader-owned rows, including their contents, before retaining them. No recordings, evaluation assignments, party roster or populated action ledger are inputs.

The conflict rule counts rows beginning with the word `sender`. A generated panel with both `Sender: Nova` and `From: June` can still produce a fixture preview. A person may read these as competing identity cues. Other labels, names, languages and OCR errors are outside this rule. A preview establishes no real sender.

The loader sets a descriptive reader-origin field. Direct callers can supply unrelated rows and self-assert exactly the same origin string as the loader. The field cannot attest that OCR ran. The CLI fingerprints the local module and helper files, without enforcing either digest or attesting to their build, image origin or label independence. The separate file observation adapter enforces pins.

A late duplicate in the same epoch is treated as an ordering failure. Even before expiry it clears newer active evidence and the current preview. The ordering watermark, consumed setting and historical preview record survive. This trades availability for an empty current state after invalid input. A retired-epoch observation is rejected before changing current state.

For the next RB-000 measurement, first establish a permitted, provenance-linked **development** sequence and split, with independently annotated visibility intervals for short shared missions, party invites, repeated titles and ambiguous senders. Replay without input. Report misses against annotated intervals and separate capture/queue, OCR and decision costs. Leave identity fields unknown wherever the source cannot independently establish them. Separately test distinct mission/party intents against an isolated mock recipient with independent outcome observation. OS submission alone cannot establish an accepted-list change. The v6 proposal §§3.1–3.4 and the project checklist C02, C03, C05 and D05 keep the owner-reviewed G0 decision and live authorization open.

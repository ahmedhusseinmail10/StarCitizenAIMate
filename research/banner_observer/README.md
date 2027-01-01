# Foreground banner observer — research review only

**Live use remains unready.** The [one-shot research console](operator-trial.md) has been exercised with generated fixtures only. No game window was selected. This slice has no desktop launcher, settings reader, action adapter, automatic rearm or journal ingestion. The existing Auto Accept Shared Missions switch can dispatch input and must remain untouched. Before considering even observation, the owner must separately establish the absence of an armed input-capable runtime and approve the scope. See the [receiving-player handoff](../mission_memory/recording-handoff.md).

## Isolation and identified files

Static desktop trace: `scripts/runtime_game_actions.py` defines the window identity and GUI checks in `WindowsCapturePort`, followed by a subclass that binds `SendInput`. `scripts/runtime_key_edges.py` combines foreground events with a keyboard hook. This slice imports neither module. It queries the foreground HWND, process executable basename, PID, thread ID, process creation time, title, class, visibility, minimized state, GUI focus, menu/caret/capture state and 3840 × 2160 client dimensions. Escape is queried read-only. The supervisor starts a single fixed isolated Python worker. Both independently check the foreground binding.

| Dependency in the inspected checkout | Required SHA-256 |
| --- | --- |
| `installer/WindowSample.exe` | `e1b6d33a86aa76e51f50521428fc923a1e7afabcb2d5220a4702e56d596c1592` |
| `scripts/prompt_ocr.py` | `1c4bd30e804d700671a0032ca6386e4c971530490c3500979301026ab08b44d7` |
| `installer/PromptOcr.exe` | `b8ae46fbdbf4590f0b19847c37e5a2b4d4dd212d0d1647c40b0fe9ce5f77e595` |

The capture path derives its executable from the explicit local reader checkout. It verifies the file using the file adapter's canonical fixed-drive, ancestor, reparse and hardlink checks. The read handle denies write/delete and stays open through launch and use. The executable argument is that same absolute path. Its only permitted arguments are the qualifying HWND, PID and `--prompt`. The inspected `WindowSample.cs` checks foreground/ownership, client bounds and captured surface size, returning a 980 × 525 BMP and a capture-start QPC value. Full-window and self-test variants are excluded from this worker. The scoped OCR classifier independently checks its reader/helper pins. A worker-side subprocess audit gate checks the executable, exact argument string, environment and working-directory options before capture and each OCR launch, including retries. A grant requires a fresh supervisor focus check. These restrictions concern ordinary execution of trusted local Python and dependencies. This is not a sandbox for hostile Python or native code.

The capture digest identifies inspected bytes. The source, executable and build script lack a verified build receipt. No source-to-binary correspondence, installation provenance, trusted game signer or match to another installed copy was established.

## What is observed

The console delegates selection to the supervisor. Both the supervisor and the isolated worker use `windows.Foreground.snapshot()`. For each eligible HWND they measure the client rectangle in a temporary per-monitor-aware-v2 context on the calling thread. They verify entry, require a zero-origin positive rectangle, and restore and verify the prior context before returning a size. An API or context error fails the check. Only a physical 3840 × 2160 client qualifies. At 250% a virtualized 1536 × 864 reading can represent that client; multiplying a logical size by an assumed scale is insufficient.

The thread saves its prior DPI context before switching. Cleanup uses the setter's token only after verifying that it is equivalent to the saved context. A missing or inequivalent token leaves the saved context as the recovery target. The first interruption can occur during cleanup itself, even after a successful rectangle read. On `KeyboardInterrupt` the outer handler checks the current awareness, attempts restoration if needed, and propagates the interruption if recovery succeeds. No size escapes that interrupted call. The check establishes equivalent awareness through the documented API. A native failure, an interruption of recovery itself or process termination can leave restoration unverified.

The separate capture process has its own coordinate context. In `installer/WindowSample.cs`, `Main` requests per-monitor-aware-v2 or checks for existing per-monitor awareness. `ClientBounds` aligns the client with the capture surface, using the client origin and extended frame bounds when needed. `Capture` rechecks content, bitmap and client bounds. `PromptBounds` requires 3840 × 2160 and crops 980 × 525 at client offset (1430, 20). The Python worker accepts only that bitmap size. Generated coordinate doubles exercise qualification and restoration; they cannot establish alignment on the intended desktop.

The controller and worker each register out-of-context foreground and object-focus notifications on their own threads. A delivered transition advances a monotonic epoch, including a return to the same HWND. The controller pumps its queue during blocked helper work. It compares the whole target before granting a sample, after capture, on each child launch and before publication. The worker also checks around capture/OCR and after grants. Loss, queue overflow, invalid timing, helper failure or a stale result retires the session. An unrelated focus event can conservatively retire it.

Rows explicitly qualify focus as sampled checks plus **delivered** events. A native notification can be delayed; the last foreground check and appending a row are separate operations. Generated away-and-back tests compare the same HWND/PID/thread/creation time before and after while advancing the callback epoch twice between polls. They establish rejection after delivery. They do not establish lossless native delivery, its latency, or uninterrupted focus in the game. Window/DPI behavior, effective physical geometry and held-Escape detection on the intended Windows desktop also remain unverified.

Each historical sample records the target binding, epoch, viewport, monotonic capture-start, interval since the prior start (unknown for the first sample), capture-call duration, BMP decode duration, OCR duration including retries/grants, and age at decision. The helper's QPC frequency must agree with the host and its ticks must fall inside the measured call. Age at or above 500 ms is rejected; this is a conservative experiment rule. Capture-start precedes frame retrieval and does not establish displayed-frame time, source onset, or end-to-end game latency. Failed/incomplete samples yield no observation. The terminal status and phase identify the interruption. Sender, party, offer ID and outcome stay unknown. Rows carry no action or generated-journal lane.

## Stop and containment

Every sample, phase grant, helper launch grant and row uses a monotonic decision timestamp sampled under the retirement lock. Equality with the deadline rejects the decision. The row's capture start plus publication age recovers that same timestamp. The reported OCR interval must start after or at the phase grant, contain the first through last OCR launch grants (including retries), and end by the row decision. This checks the chronology supplied by the worker; it does not independently time OCR process execution.

The decision timestamp orders an admitted operation relative to Stop and the deadline. Scheduling can delay a pipe write, a helper start, a row append or a caller seeing the row beyond that timestamp, even past the deadline. A Stop request or timer callback waiting on the lock takes effect when it obtains the lock. An earlier admitted row remains in history.

An external caller can invoke Stop without a worker acknowledgement. An operator holding **Escape** while the game has focus is sampled on the independent supervisor thread. A short tap between polls can be missed. There is no keyboard hook, input synthesis or requirement to focus a settings window. A separate timer requests retirement at the configured deadline. Retirement serializes with sample/child grants and publication, rejects restart, discards unfinished results and requests termination of the Windows job. A sleeping helper never has to cooperate.

The worker blocks on initial stdin before helper work, is assigned to a fresh no-breakaway, kill-on-close job, and checks its membership in that specific job. Retirement requests termination of the worker and its active child. A true `wait(seconds)` confirms supervisor exit, exit of any started worker, empty job accounting where applicable, and completion of supervisor cleanup for the timer and successfully acquired pipes, handles and focus listener. A false return leaves teardown unconfirmed. A cleanup exception sets `teardown_failed`; `reap_ms` measures elapsed time through the completed cleanup attempt even on failure. While cleanup or OS spawn is blocked, that duration can remain unavailable. Stop/deadline can retire during bootstrap spawn; if spawn later returns, the worker cannot receive its initialization grant after retirement. There is no demonstrated bound on OS spawn, lock scheduling or native teardown. The one-second bound and separate child-exit handle checks apply to the generated sleeping-child trials only.

## Generated checks

Timer construction and thread startup run under the grant lock. A setup exception retires the session as `startup_failure`. A startup interrupt retires it as `startup_interrupted` before releasing that lock and propagates the original interruption to the caller. A supervisor that enters late checks retirement before foreground access. The console also checks for a delivered host Stop before launch and at startup admission. A signal delivered after admission uses the ordinary Stop path.

An interruption inside a thread launch can leave its native start uncertain while Python still exposes no thread identifier. In that case `startup_unconfirmed` stays true and `wait()` cannot confirm teardown, even if no worker was observed. A timer construction failure before any launch can have confirmed cleanup. A cancellation, join or finalizer error leaves cleanup unconfirmed even if later operations succeed. Inspect retirement reason and teardown separately. None of these paths can restart the session.

From the research worktree, with the existing 64-bit Windows environment:

```powershell
& $python -I -B research/banner_observer/test_observer.py $reader
& $python -I -B research/banner_observer/test_deadline.py
& $python -I -B research/banner_observer/test_startup.py
& $python -I -B research/banner_observer/test_operator_trial.py
```

`$reader` is the inspected local `scripts/prompt_ocr.py`. Tests include static native/import checks, generated qualification results, simulated transitions and operator Stop, deadlines, actual sleeping child processes in capture/OCR/retry, helper exit, malformed QPC, viewport and stale results, and successive-sample gaps. The actual scoped OCR helper reads a generated blank BMP through the contained worker. Its capture grant uses a generated image and checks the original executable is pinned at grant time. The live capture executable is never launched by these tests. Further independent review and a separately authorized native focus/Stop validation are required before a live observation trial.

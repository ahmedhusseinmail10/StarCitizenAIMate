# Foreground banner observer — research review only

**Live use remains unready.** The only exercised entry point is the generated test below. No game window was selected. This slice has no desktop launcher, settings reader, action adapter, automatic rearm or journal ingestion. The existing Auto Accept Shared Missions switch can dispatch input and must remain untouched. Before considering even observation, the owner must separately establish the absence of an armed input-capable runtime and approve the scope. See the [receiving-player handoff](../mission_memory/recording-handoff.md).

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

The controller and worker each register out-of-context foreground and object-focus notifications on their own threads. A delivered transition advances a monotonic epoch, including a return to the same HWND. The controller pumps its queue during blocked helper work. It compares the whole target before granting a sample, after capture, on each child launch and before publication. The worker also checks around capture/OCR and after grants. Loss, queue overflow, invalid timing, helper failure or a stale result retires the session. An unrelated focus event can conservatively retire it.

Rows explicitly qualify focus as sampled checks plus **delivered** events. A native notification can be delayed; the last foreground check and appending a row are separate operations. Generated away-and-back tests compare the same HWND/PID/thread/creation time before and after while advancing the callback epoch twice between polls. They establish rejection after delivery. They do not establish lossless native delivery, its latency, or uninterrupted focus in the game. Window/DPI behavior, effective physical geometry and held-Escape detection on the intended Windows desktop also remain unverified.

Each historical sample records the target binding, epoch, viewport, monotonic capture-start, interval since the prior start (unknown for the first sample), capture-call duration, BMP decode duration, OCR duration including retries/grants, and age at decision. The helper's QPC frequency must agree with the host and its ticks must fall inside the measured call. Age at or above 500 ms is rejected; this is a conservative experiment rule. Capture-start precedes frame retrieval and does not establish displayed-frame time, source onset, or end-to-end game latency. Failed/incomplete samples yield no observation. The terminal status and phase identify the interruption. Sender, party, offer ID and outcome stay unknown. Rows carry no action or generated-journal lane.

## Stop and containment

An external caller can invoke Stop without a worker acknowledgement. An operator holding **Escape** while the game has focus is sampled on the independent supervisor thread. A short tap between polls can be missed. There is no keyboard hook, input synthesis or requirement to focus a settings window. A separate timer retires the session at its configured deadline. Retirement serializes with sample/child grants and publication, rejects restart, discards unfinished results and requests termination of the Windows job. A sleeping helper never has to cooperate.

The worker blocks on initial stdin before helper work, is assigned to a fresh no-breakaway, kill-on-close job, and checks its membership in that specific job. The worker and active child are terminated together. The supervisor waits for worker exit and checks job active-process accounting. Inspect both `wait()` and `reap_ms`; an unfinished wait or a budget miss is unverified shutdown. The generated tests use a one-second retirement-to-confirmation bound and separately wait on a synchronization handle to the actual sleeping child. This is a measured fixture bound. OS scheduling, process startup, native queries and shutdown are outside a hard real-time guarantee.

## Generated checks

From the research worktree, with the existing 64-bit Windows environment:

```powershell
& $python -I -B research/banner_observer/test_observer.py $reader
```

`$reader` is the inspected local `scripts/prompt_ocr.py`. Tests include static native/import checks, generated qualification results, simulated transitions and operator Stop, deadlines, actual sleeping child processes in capture/OCR/retry, helper exit, malformed QPC, viewport and stale results, and successive-sample gaps. The actual scoped OCR helper reads a generated blank BMP through the contained worker. Its capture grant uses a generated image and checks the original executable is pinned at grant time. The live capture executable is never launched by these tests. Further independent review and a separately authorized native focus/Stop validation are required before a live observation trial.

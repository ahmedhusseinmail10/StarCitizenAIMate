# One foreground observation on Windows

**Pending independent review and separate owner permission.** The console is a research entry point. Starting it does not launch the game. These instructions authorize neither a trial nor an action.

## Before opening the console

1. Obtain owner approval for one receiving-player observation and participant permission for the console output. Agree on who watches it and who can stop it. Use a controlled machine with a known software inventory. Verify the absence of an armed input runtime for the whole trial.
2. With the host owner, inspect Task Manager **Details** for all users. Enable executable path and command line locally. Check for `AIMate.exe`, the boarding runtime (`scripts/aimate_boarding_runtime.py`), Python/Pythonw or packaged copies, launchers, tray/background instances and other game-input automation. Identify ambiguous processes by their path, parent and launch arguments. Inspect Startup apps, running services and scheduled tasks for anything able to start or restart such a runtime. Account for other signed-in sessions. Record who checked, when, and the basis privately. Avoid copying process command lines into trial output.
3. Defer if anything input-capable is running, could rearm, or cannot be accounted for. A name search or a closed settings window cannot establish absence. Auto Accept Shared Missions can dispatch on two fresh matches at least 180 ms apart, including an already-visible prompt. Leave the switch untouched. This entry point neither audits nor changes the host.
4. Use the reviewed research checkout and the existing 64-bit Windows checkout environment containing the inspected reader and both pinned executables. Confirm the intended game client, HUD/geometry and target focus conditions are known and there is only one intended qualifying target. Before any game trial, verify physical held-Escape with disposable owned windows and a generated blocked worker on the intended desktop. The automated tests simulate the key state or console signal. Confirm that the host can distinguish retirement from teardown and defer on an unconfirmed result.

## One-shot console

The geometry prerequisite is a **physical 3840 × 2160 client**. A default-context logical size alone cannot establish it. The observer checks physical client dimensions on each qualifying snapshot. If the API or thread context cannot be verified, defer the trial; no display or application setting change is required by this protocol.

From the isolated research worktree, in a dedicated interactive PowerShell console, set `$python` to the **existing desktop checkout's** `.venv\Scripts\python.exe`. Run only after the prerequisites above:

```powershell
& $python -I -B research/banner_observer/operator_trial.py
```

The program accepts no arguments, commands, helper paths or redirected input/output. It locates the fixed reader relative to that environment. The worker enforces the reviewed byte pins and launch arguments. Those pins identify the inspected files; source-to-binary provenance is unverified.

Read the conditions. Explicitly choose 15, 30 or 60 observation seconds. Enter cancels. To attest to the conditions and start once, type `START ONE OBSERVATION` and press Enter. Manually foreground the intended game client. The program does not activate a window. There are **10 seconds to bind a qualifying foreground**, then the full chosen observation interval begins at binding. Worker startup uses part of the observation interval. The deadline cuts off admission decisions. A row append, pipe delivery, helper start or caller seeing output can occur later. In independent generated probes an admitted row appended 12.46 ms past cutoff and an admitted child started 121.83 ms past cutoff and was reaped. Neither delay is an upper bound. An unqualified foreground can wait only during initial selection. Once the controller binds the first qualifying foreground and its event epoch, a mismatch or delivered transition ends observation. There is no second selection. A fresh invocation requires a fresh operator decision.

Hold **Escape** while the game is foreground to request Stop during foreground polling. The game can itself receive that physical key. A short tap or a press entirely during a blocked native call can be missed. **Ctrl+C** requests Stop when delivered to the host console and serviced by its loop. Returning focus to the console after target binding can itself retire the session. A deadline independently requests retirement. Lock scheduling, console delivery, blocked OS spawn and native teardown have no proven wall-clock bound.

The console displays elapsed time and phase, then the retirement reason and last phase. It waits up to two seconds for teardown confirmation. On an unconfirmed result, defer further trials; the supervisor can keep the process alive. After confirmation it prints the required helper/reader hashes and historical rows with target, focus epoch, monotonic capture-start, gap, stage durations, decision age, classifier state and reason. Output goes to the console; the entry point writes no images, logs or settings. Treat console history as local session data.

Exit 1 means cancelled before observation. Exit 2 covers rejected setup, a boundary/staleness failure or confirmed shutdown without any rows. Exit 3 means shutdown was unconfirmed at the check. Exit 0 means confirmed shutdown with historical rows and no reported boundary/staleness failure. Inspect the retirement reason even on exit 0. Capture start does not establish displayed-frame time or event onset. Sender, party membership, unique offer identity and accepted outcome remain unknown. Rows establish neither accuracy, independent labels nor authority for action.

See the [controller guarantees and generated tests](README.md) and the [receiving-player handoff](../mission_memory/recording-handoff.md).

During startup the console reports `startup_interrupted` for an interruption caught by the controller, or `startup_failure` for a setup exception. If no thread was launched, cleanup can still be confirmed. If an interrupted native launch cannot be accounted for, the console shows `startup_unconfirmed=True`; a cancellation or cleanup error shows `cleanup_error=True`. Either leaves teardown unconfirmed (exit 3). Defer further trials in that case.

A required observer dependency that fails to import is a setup rejection (exit 2) before the start prompt. Exit 1 is reserved for cancellation before observation.

A `KeyboardInterrupt` in the supervisor's observation work retires an active session as `supervisor_interrupted`. An earlier row remains historical. Confirmed teardown means the supervisor and its resources finished closing; the interrupted observation still exits 2. Unconfirmed teardown takes precedence (exit 3).

`worker_acquisition_unconfirmed=True` means the supervisor cannot account for the worker launch. Once acquisition begins, only receipt of the worker handle clears the flag. An exception from the launcher, including a permission or timeout error, gives no evidence about whether creation already occurred. The controller can close an empty job but cannot verify the exit of a process never attached to it. Teardown remains unconfirmed (exit 3), including when Stop retired the session first. A setup failure before the launcher was called can still have confirmed teardown. Defer further trials after an unconfirmed result. The flag alone establishes neither a leak nor a successful reap.

A `SystemExit` in the supervisor's observation work records `supervisor_exited` if the session was active, preserves any earlier retirement reason, and propagates on the supervisor thread. The console reports its own teardown verdict independently of the exception code.

Read `stop_error` alongside `controller_wait`. A Stop exception or a failed job termination during retirement sets `stop_error=True`. The console still calls `wait(2)` and reports its result as `confirmed`, `unconfirmed` or `error` (wait raised). If Stop raised before retirement, the console makes one further Stop request. An error remains visible even if that retry succeeds or the controller confirms shutdown. In that case the overall verdict remains `teardown=UNCONFIRMED` and the console exits 3.

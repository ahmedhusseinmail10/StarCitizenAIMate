# Annotator 002 Hotfix 01

BUG-004 mitigation: seven GUI tests execute in separate Python processes using the active interpreter. Existing assertions retained; nonzero exits fail the parent test with captured output; 60-second timeout fails the test. No retries or skips. GUI smoke test now guarantees cleanup and checks repeated close. Application cancels pending render, releases preview before destroying Tk, explicitly owns PhotoImage and closes SQLite in finally. No schema or taxonomy changes.

Run `python -m pytest tests/test_aimate_annotator.py tests/test_prepare_perseus_dataset.py -v`. Windows acceptance pending: five consecutive runs, full suite, manual GUI and actual database preservation. Keep historical failures and independent-process evidence. Root cause remains unknown. Linux virtual display does not validate Windows DPI or physical monitors.

Dedicated diagnostic: `python scripts/diagnose_tk_lifecycle.py` (50 cycles in one process; nonzero exit on failure). Run separately from regression suite. No production data accessed.

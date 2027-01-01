"""Interactive one-shot console for the Windows research observer."""
import json
from pathlib import Path
import signal
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    from controller import Observer
    from worker import CAPTURE
    from observe import HELPER, READER
except (ImportError, OSError):
    if __name__ != "__main__":
        raise
    print("Setup rejected. A required observer dependency could not be loaded. "
          "Use the documented checkout environment.", file=sys.stderr)
    raise SystemExit(2)

SELECTION_SECONDS = 10
START = "START ONE OBSERVATION"
BRIEF = """One foreground banner observation. Owner approval and participant permission required.
Verify and record absence of an armed input runtime before starting. Check all users'
processes (image, executable path and command line), launchers, services and scheduled
restarts. Defer on an unknown host or inaccessible process. A closed settings window
proves nothing. Leave Auto Accept Shared Missions untouched. See operator-trial.md.
After Start, manually foreground the intended 3840 x 2160 Star Citizen client.
10 seconds to select; observation has a separate chosen admission interval.
Hold Escape to stop during focus polling;
Ctrl+C requests Stop in this host console when available. No automatic restart.
Output stays in this console by default. Rows are non-actionable historical classifier readings.
Sender, party, offer identity and acceptance remain unknown."""


def trial(reader, seconds):
    session = Observer(reader, seconds, selection_s=SELECTION_SECONDS)
    started = time.monotonic()

    def request_stop(_sig, _frame):
        session.host_stop_requested = True  # Signal handler never acquires the controller lock.

    previous = signal.signal(signal.SIGINT, request_stop)
    try:
        if session.host_stop_requested:
            return 1
        try:
            session.start()
        except KeyboardInterrupt:
            session.host_stop_requested = True
        except Exception:
            if session.status != "startup_failure":
                raise
        while not session.retired.is_set():
            if session.host_stop_requested:
                break
            elapsed = "" if session.bound_at is None else (
                f"  observation={(time.perf_counter_ns()-session.bound_at)/1e9:.2f}s/{seconds}s")
            print(f"total={time.monotonic()-started:.2f}s  {session.phase}{elapsed}", flush=True)
            session.retired.wait(.25)
    finally:
        stop_error = False
        try:
            try:
                session.stop()
            except (Exception, KeyboardInterrupt):
                stop_error = True
                if not session.retired.is_set():
                    try:
                        session.stop()
                    except (Exception, KeyboardInterrupt):
                        pass  # Keep the first failure and still consult wait().
            retirement = f"retired: {session.status}" if session.retired.is_set() else "retirement unconfirmed"
            try:
                print(f"{time.monotonic()-started:.2f}s  {retirement}; "
                      f"last phase: {session.phase}; checking teardown", flush=True)
            finally:
                try:
                    wait_result = "confirmed" if session.wait(2) else "unconfirmed"
                except (Exception, KeyboardInterrupt):
                    wait_result = "error"
        finally:
            signal.signal(signal.SIGINT, previous)
    stop_error = stop_error or session.termination_failed
    cleanup_error = stop_error or session.teardown_failed or wait_result == "error"
    confirmed = wait_result == "confirmed" and not cleanup_error
    print(f"teardown={'confirmed' if confirmed else 'UNCONFIRMED'} "
          f"cleanup_error={cleanup_error} stop_error={stop_error} controller_wait={wait_result} "
          f"startup_unconfirmed={session.startup_unconfirmed} "
          f"worker_acquisition_unconfirmed={session.worker_acquisition_unconfirmed} "
          f"reap_ms={session.reap_ms}", flush=True)
    if not confirmed:
        print("Defer further trials. A blocked native spawn or teardown can keep this host alive.")
        return 3
    print("Non-actionable historical rows; required byte pins (SHA-256): "
          f"WindowSample={CAPTURE} prompt_ocr={READER} PromptOcr={HELPER}")
    rows = session.rows
    print(f"rows={len(rows)}")
    for row in rows:
        print(json.dumps(row, allow_nan=False))
    if session.status in ("supervisor_interrupted", "supervisor_exited", "worker_or_boundary_failure", "stale") or not rows:
        return 2
    return 0


def main():
    print(BRIEF, flush=True)
    env = Path(sys.prefix)
    reader = env.parent / "scripts" / "prompt_ocr.py"
    if (len(sys.argv) != 1 or not sys.stdin.isatty() or not sys.stdout.isatty()
            or not sys.flags.isolated or not sys.dont_write_bytecode
            or env.name.lower() != ".venv" or sys.prefix == sys.base_prefix
            or not reader.is_file()):
        print("Setup rejected. Use the documented checkout .venv and an interactive console, without arguments.")
        return 2
    try:
        choice = input("Choose 15, 30 or 60 observation seconds. Enter cancels.\n> ")
        if choice not in ("15", "30", "60"):
            print("Cancelled before start.")
            return 1
        print(f"Selection: 10s. Observation admission cutoff: {choice}s after binding. "
              "Scheduling and teardown can extend beyond the cutoff.")
        response = input(f"Type {START} to confirm the prerequisites and start once. Enter cancels.\n> ")
    except (EOFError, KeyboardInterrupt):
        response = ""
    if response != START:
        print("Cancelled before start.")
        return 1
    return trial(reader, int(choice))


if __name__ == "__main__":
    raise SystemExit(main())

# AIMate V1 independent wake-gate recheck

**Disposition.** All three prior issues were resolved on the fingerprinted snapshot: denied cancellation reports surviving mission authority, the inclusive last eligible turn is distinguishable from next-turn readiness, and invalid suffixes are rejected before replay or task execution.

## Scope and test accounting

The review exercised the standalone, single-session, headless synthetic wake replay in the project checkout. Wake events, phrases, identities and sequence numbers were supplied by fixtures.

- **Packaged wake suite:** 35 passed, 9 deselected. The nine cases in two test families use temporary files. Their failure paths were exercised separately in memory. The nine retain their deselected status.
- **Independent probes:** 8 denied-cancel paths, 2 successful-cancel controls, 3 timeout settings, 6 invitation probes, single-use and redelivery controls, and 22 invalid CLI streams with call instrumentation. These counts describe separate checks and should not be added to the pytest total.
- **Actual CLI subprocess:** the shipped fixture exited 0 with a report and empty stderr. Passing the existing wake script as malformed JSON exited 2 with zero stdout bytes.
- Builder-reported test totals are separate. This recheck did not independently rerun the full project suite.

## Observed behavior

| Check | Result |
|---|---|
| Denial and later offers | Armed `auto` and `next` separately. In each mode, cancellation was attempted with the gate already closed, after `reset`, after `cancel_wake`, and after expiry. All 8/8 denied rows reported `dispatched=false`, `mission_cancellation=not_forwarded`, the surviving mode and request ID `enable`. Reset and cancel-wake rows also showed surviving authority. The next two eligible offers returned `would_accept, would_accept` in auto and `would_accept, no_request` in next-only. The first next-only offer's own row showed `off` and a null request. |
| Successful cancellation | In both modes, a fresh wake and fresh cancel reported `forwarded`, `off` and a null request on the cancel row. The next eligible offer returned `no_request`. |
| Inclusive expiry | At timeouts of 1, 2 and 4 turns, a matching command on the last eligible turn was forwarded. An observation in that position instead showed `expired=false`, retained `last_valid_seq` and cleared `wake_id`. Both row and top-level report showed `gate=closed` and `next_turn_eligible=false`. A command one turn later was denied as `expired`. |
| Single use and invitation binding | Unsupported text, a wrong wake ID, a stale command and invalid invitation context each spent the window. Redelivery after re-arm caused no second dispatch. A new wake or reset/re-arm retired earlier invitation selections. After repeat sightings only the latest reference could accept. A replacement blocked the old selection, and an already accepted offer produced a duplicate outcome. |

## Whole-stream rejection and positive control

The instrumented probes ran the CLI entry point with fixture reads supplied from memory and observed actual function entries. A minimal valid prefix was wake on turn 1, auto-enable on turn 2, then eligible offer `P/x` issued on turn 3 and expiring at 70. Appending `{"kind":"party_mission","seq":4}` produced `Invalid replay: Unexpected or missing fields for party_mission`. Repeating the identity with expiry 4 produced `Invalid replay: Conflicting lifetime for an offer identity`. Changed issue time, conflicting lifetime on an uncertain observation, and conflicting known offer type were also rejected.

**22/22 invalid streams** exited 2 with zero stdout bytes, zero transcript replay entries, zero mission `apply` or `skip` calls, and zero invitation replay entries. A valid control (wake, auto-enable, eligible X, absence, eligible Y) exited 0 and returned two `would_accept` outcomes. Instrumentation saw three observation validations, then one transcript replay entry, three mission `apply` calls, two mission `skip` calls and one invitation replay entry. This establishes that the probes could detect downstream execution.

## Fingerprinted snapshot

SHA-256 matched before and after for all seven files. Paths are relative to the project root.

| File | SHA-256 |
|---|---|
| `scripts/wake_replay.py` | `d297b2168441a8c828e49df54987efa0df543549d1d52649414147059ec71964` |
| `tests/test_wake_replay.py` | `e6e6e523023c94874630731b791317c688820eecf3dd7d1ef34fd2aec2f50145` |
| `tests/fixtures/synthetic_wake_turns.json` | `526dcb0f8145fca1818dee30496bdee4f5a4047f85e86ef19c06056df9f66a6c` |
| `scripts/transcript_replay.py` | `d442fb51db77d69d0a7640f2af4cb6d63e12befbd13ba124b68c2965abaf7083` |
| `scripts/mission_replay.py` | `865ddb84475ea8a9944d510221ce659e59440f822b322b1f2940e53e061aa26c` |
| `scripts/invitation_replay.py` | `4f1f95e4eedc5fbfed7f3a2fc4cf22e2913b06cceb94415cb420b9ac9dff1a2f` |
| `scripts/aimate_boarding_runtime.py` | `ea6ed92195b39155096f2d0864c611b755eda3dee57521fb1c00f510142e7100` |

Aggregate SHA-256: `c0b3ed7d5396395d214593e8f3692e5cf90e4a4c562dc50a89afa6d9a5c7ad4f`. Input was the seven lines sorted by relative path, each containing the lowercase digest, two spaces, the path as printed and LF.

**Limit.** Closing the wake gate can leave mission authority armed. The observed decisions are synthetic replay outcomes. Acoustic wake detection, real-time expiry, live game behavior and emergency stopping remain untested.

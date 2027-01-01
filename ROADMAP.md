# Roadmap
- M00: Repository setup (initial commit verified)
- M01: Development environment (smoke tests verified)
- M02: Requirements and test baseline (review pending)
- M03: Ship/turret/weapon database
- M04: Patch management
- M05: Visual model
- M06: Independent turret simulator
- M07: Training optimization
- M08: Lightweight utility
- M09: Two-PC and low-spec testing
- M10: Alpha release

## Current workbench scope

The production workbench uses the eight groups in the [UI feature inventory](scripts/runtime_settings.py). Next Mission, Session Monitor, Simulator, Next Observation, Local Chat, Alternate Entry, Go to Location, Return to Station, Doors & Lifts, and the Integrations card (Official API, Second PC, Updates) are retired from the user-facing plan. The historical requirements and replay evidence below record earlier scope.

Start Boarding remains a manual offline start/stop action. The legacy boarding-enabled preference is preserved for rollback. Shared mission acceptance, party acceptance, and Keep Active have their own startup-off switches.

## Provisional local reconciliation

**Discussion baseline at `c20974a` on `develop`.** The milestones above retain their original scope. This inventory includes working-copy sources and separately deployed research evidence. A command can be registered, a component can pass tests, and its parent product requirement can still await acceptance.

Two sources remain unlocated: `AIMate-Project-Review.md` and a project-wide feature catalogue. Reconcile the review finding by finding when it becomes available. The [M03 catalogue](docs/m03/README.md) describes game data. The [annotator matrix](docs/annotator/requirements-and-acceptance.csv) covers that component. Neither establishes a project-wide inventory. Additional future items may emerge from the missing sources.

### Original product gates (M02)

All 40 rows below are **PROPOSED** in the [requirement register](requirements/requirements.csv). Their [traceability rows](requirements/traceability.csv) and [product cases](tests/acceptance-cases.csv) all say **NOT_RUN**. The acceptance text below comes from the register. The milestone column is a provisional planning cross-reference.

| Requirement | Feature | Original acceptance gate | Related milestones |
|---|---|---|---|
| AIM-CORE-001 | Lightweight Windows utility | Install and launch on supported Windows 11 host | M08, M10 |
| AIM-CORE-002 | CPU-only inference | Run exported model with CPUExecutionProvider | M05, M08 |
| AIM-CORE-003 | NVIDIA AMD Intel compatibility | Test CPU fallback on each hardware family; acceleration optional | M09 |
| AIM-CORE-004 | Offline operation | Run core features with network disconnected | M08 |
| AIM-CORE-005 | Adaptive resources | Enforce configured resource limits and degrade gracefully | M07, M08 |
| AIM-CORE-006 | Two-PC operation | Authenticated LAN inference with local fallback | M09 |
| AIM-TUR-001 | Universal ship profiles | Load two distinct versioned ship profiles | M03, M06 |
| AIM-TUR-002 | Configurable turret stations | Validate mount and station constraints | M03, M06 |
| AIM-TUR-003 | Weapon size and type | Reject incompatible weapon size/type | M03, M06 |
| AIM-TUR-004 | Multiple weapon groups | Simulate independent group selection | M03, M06 |
| AIM-TUR-005 | Energy and ballistic simulation | Verify energy recharge and ammunition depletion | M03, M06 |
| AIM-TUR-006 | Missile and torpedo profiles | Validate bespoke and ordnance metadata in simulator | M03, M06 |
| AIM-TUR-007 | Shared visual model | Evaluate held-out simulated HUDs across ship profiles | M05, M06 |
| AIM-UPD-001 | Versioned game data | Record source and game build for each profile | M03, M04 |
| AIM-UPD-002 | LIVE PTU EPTU isolation | Switch channels without cross-contamination | M03, M04 |
| AIM-UPD-003 | Incremental training | Compare candidate against frozen regression set | M05, M07 |
| AIM-UPD-004 | Independent model and data updates | Update either artifact without replacing the other | M04 |
| AIM-UPD-005 | Rollback | Restore last verified compatible manifest | M04 |
| AIM-PERF-001 | FPS impact below 5 percent target | Compare repeated paired runs on target PC; no automated game control | M08, M09 |
| AIM-PERF-002 | Lite RAM below 1 GiB target | Measure peak process-tree working set during representative run | M08, M09 |
| AIM-PERF-003 | Lite VRAM below 1 GiB target | Measure incremental GPU memory during representative run | M08, M09 |
| AIM-UI-001 | Approved logo and black silver cyan theme | Owner approves UI and exact logo asset | M08 |
| AIM-REL-001 | Standalone Windows installer | Install and uninstall on clean Windows VM without Python | M10 |
| AIM-COST-001 | No mandatory paid APIs | Audit runtime network and dependencies | M08, M10 |
| AIM-COST-002 | No mandatory cloud services | Demonstrate offline operation | M08, M10 |
| AIM-COST-003 | SQLite instead of SQL Server | Inspect database dependencies | M08, M10 |
| AIM-COST-004 | Free eligible development tools | Verify applicable license terms | M08, M10 |
| AIM-COST-005 | No mandatory runtime subscription | Install on clean host without paid account | M08, M10 |
| AIM-COST-006 | Approval before paid dependency | Review dependency change policy | M08, M10 |
| AIM-COST-007 | Distribution license review | Inventory licenses and notices before release | M08, M10 |
| AIM-STOR-001 | Configurable datasets | Override dataset path | M01, M08 |
| AIM-STOR-002 | Configurable models | Override model path | M01, M08 |
| AIM-STOR-003 | Configurable temp | Override temp path | M01, M08 |
| AIM-STOR-004 | Separate drives | Test distinct workspace and cache volumes | M01, M08 |
| AIM-STOR-005 | Free space monitoring | Warn and stop safely at configured threshold | M01, M08 |
| AIM-STOR-006 | Checkpoint retention | Prune only eligible old checkpoints | M01, M08 |
| AIM-STOR-007 | Automated backup | Restore sample backup and verify hash | M01, M08 |
| AIM-STOR-008 | No hardcoded drive letters | Run with alternate root | M01, M08 |
| AIM-STOR-009 | Single drive support | Run all paths on one volume | M01, M08 |
| AIM-STOR-010 | Exclude large files | Verify git ignore rules and CI size check | M01, M08 |

### Command scope (M08)

The [runtime registry and state machine](scripts/aimate_boarding_runtime.py) define 35 keys. Only `board_perseus` is enabled, with synthetic observations and simulated completion. The remaining 34 are locked. The discussion gates below are proposals for independent offline replay or simulation. Product acceptance remains with its original case.

| Group | Registered keys | Evidence still needed |
|---|---|---|
| Crew, enabled | `board_perseus` | Independently distinguish platform, entry and destination. Synthetic completion exercises only the state machine. |
| Crew, locked | `follow`, `hangar`, `approach`, `exit_ship`, `navigate`, `doors`, `turret_seat`, `enter_turret`, `exit_turret`, `return_station`, `alternate` | Exercise each target, loss, cancellation and arrival independently. Door state, seat occupancy and route completion need separate observations. |
| Combat, locked | `turret`, `engage`, `cease`, `track`, `weapons` | Use versioned station/loadout fixtures for selection, tracking, loss, cessation and incompatible equipment. |
| Party and missions, locked | `party`, `mission`, `mission_track`, `session`, `activity` | Distinguish invitation types, mission-state changes and session loss. Verify a game-bound inactivity response and the conditions under which it may run. |
| Mining, locked | `mining_seat`, `laser_on`, `laser_off`, `power_up`, `power_down`, `mining_exit` | Verify station identity, occupancy, power bounds, duplicate actions, on/off state and exit in a mining fixture. |
| Pilot, locked | `pilot_seat`, `travel` | Verify seat occupancy separately from trip origin, destination, arrival and interruption. |
| Integration, locked | `voice`, `api`, `llm`, `lan`, `updates` | Verify offline intent handling, supported official API, bounded local conversation, authenticated two-host fallback and compatible update/rollback independently. |

### Evidence and dependencies by milestone

| Milestone | Available local evidence | Remaining work or dependency |
|---|---|---|
| M00–M02 | [Environment cases](docs/TEST-CASES.md), the 40-case register and local setup exist. | Keep formal product acceptance separate from environment smoke tests and component regressions. |
| M03 | [SQLite increment](docs/m03/README.md) covers synthetic channel/build identities, ships, stations, mounts, compatibility, loadouts, groups, JSON round-trip and no-overwrite import. | Expand to verified build data, five weapon categories, multiple ships/stations, per-record provenance, licensing, migration and recovery. The five names in the runtime selector do not validate five ship profiles. |
| M04 | [Patch design](docs/PATCH-MANAGEMENT.md) specifies build/channel manifests, hashes and compatibility. | Demonstrate discovery, staging, regression, independent activation and restoration of the previous compatible version. |
| M05, M07 | [Perseus training](docs/poc/PERSEUS-BOARDING-V02.md) and the [CPU benchmark disposition](tests/results/perseus-boarding-v02-benchmark-acceptance.json) document separate training and performance work. | Retain recording/ship splits, dataset hashes, parity, frozen thresholds and recognition gates. Resolve consumer contracts below before connecting a model to a task. |
| M06 | The separate Development B4.1 increments cover clock/capture, perspective rendering, scripted movement, static collision, synthetic pixel detection and recorded walkthroughs. | Preserve per-increment scope. Test the independent turret simulator, energy/ammunition behavior and cross-profile synthetic HUDs separately. [Turret requirements](modules/01-turret/REQUIREMENTS.md) |
| M08 | [Checkpoint 003](docs/poc/VISUAL-ANNOTATOR-CHECKPOINT-003.md) records 98/98 dedicated, 610/610 integrated across five runs, and 122/122 post-installation checks. | Historical component results. Retain annotation undo/history, classification reference guide, dataset correction, tester visual/performance work, live vision integration and the unresolved Tcl root cause. Preserve the 15 [annotator gates](docs/annotator/requirements-and-acceptance.csv), including recovery, export and original protection. |
| M09 | CPU-first replay has component evidence. The [architecture](docs/ARCHITECTURE.md) proposes optional authenticated LAN processing and local fallback. | Validate disconnected single-PC operation, then authenticated two-PC operation, interruption/fallback, low-spec and multi-vendor hosts. Measure paired FPS, process-tree RAM and incremental VRAM under the [performance criteria](docs/PERFORMANCE.md). |
| M10 | Component installation, manual checks and fingerprint evidence exist in Checkpoint 003. | Standalone clean-VM install/uninstall, dependency/licence review, approved assets and product acceptance remain release gates. |

The runtime hotfix deferred additional **category navigation**. The current [settings panel](scripts/runtime_settings.py) uses one v1.0.0 page with functional cards. Persistent modes have switches. On-demand features have local phrase preferences and a manual trigger. Only the offline demo can start boarding or submit a synthetic observation. Saved phrases do not enable listening or authorize game actions. The Vision Tester 001 development preview records **AIM-VT-001..020** as pending full component acceptance, including playback and seeking, Windows scaling, export protection and resource checks. Those gates remain outside the owner's V1–V4 selections. [Runtime hotfix 01](docs/poc/RUNTIME-001-HOTFIX-01.md) · [Vision Tester gates](docs/vision/README.md)

### Perception contract at the boarding boundary

The local ONNX graphs have different input and output contracts. Neither graph embeds class names in its custom metadata. Select the versioned mapping before interpreting a score.

| Package | Graph input → logits | Class order source and consumer |
|---|---|---|
| Perseus v0.1 | `image [1,3,320,320]` → `[1,8]` | The [legacy tester](scripts/aimate_vision_tester.py) requires the fixed input shape and eight finite logits. Its order is hangar, ship_exterior, approaching_ship, ship_entrance, interaction_prompt, elevator, boarding, interior. |
| Perseus v0.2 | `images [batch,3,320,320]` → `[batch,16]` | The [training configuration](configs/perseus-boarding-v02.json) and local model package specify corridor, door, elevator, elevator_call_panel, elevator_closed, elevator_control_panel, elevator_exit, elevator_lowered, elevator_partially_open, hangar, inside_elevator, interaction_prompt, interior, ladder, ship_entrance, ship_exterior. |

The legacy boarding runtime checks all eight named scores and its transit decision reads `boarding`. Six names overlap, at different indices. Neither `approaching_ship` nor `boarding` has a direct v0.2 counterpart. Truncation, positional remapping and filling an absent score with zero can change the task outcome. A future integration needs an explicit versioned observation contract, unavailable-state handling, and independent replay of task transitions. The staged v0.2 tester validates output width against its selected specification and supports version-specific display/export. That work supplies no eight-label task adapter.

Boarding PoC 002 candidate 07 also consumes v0.2 directly. In `G:/AIMate-Deployment/Staging/AIMate-Boarding-PoC-002-candidate-07`, `aimate_vision_model.py` loads the model specification, `aimate_vision_inference.py` checks tensor names, dimensions and label count, and `boarding.py` pairs 16 threshold decisions with the ordered labels and rejects conflicting elevator states. These checks apply to this staged consumer. Adapting the legacy eight-score policy and verifying successful boarding remain separate gates.

Local evidence: `G:/AIMate-Workspace/Models/Perseus-Boarding-v0.2/{model-config.json,model-disposition.json,threshold-profile.json}` and `G:/AIMate-Deployment/Staging/Vision-Tester-v02-Candidate-02-20261225-181247-346-5c8ad32c/scripts/{aimate_vision_model.py,aimate_vision_inference.py}`. The disposition records 89/119 independent-recording exact matches, optimized macro-F1 0.8195 against a proposed 0.90, recognition acceptance `NOT_MET` and full-model acceptance `NOT_GRANTED`. The CPU performance pass has its own scope.

### Cross-cutting work retained for discussion

- Preserve the lightweight CPU/offline runtime, separate training dependencies, SQLite, configurable paths, single- and multi-drive operation, optional two-PC processing and data-driven ship profiles. The [storage plan](docs/STORAGE.md) includes free-space checks, retention and verified restore. Paths above identify evidence on this machine, not defaults for other hosts.
- Plan shared perception and task-management services across capabilities: versioned frame-bound observations, explicit uncertainty, cancellation, task state and replay. A proposed reuse gate is two distinct tasks consuming these interfaces independently. Autonomous hangar navigation is unnecessary for testing an invitation, a session event or a station control.
- Preserve the separately deployed work under `G:/AIMate-Deployment/Development`: 03E-R2 recorded evidence/provenance, 03E2-R1 blind review, Coord-R1 independent-return comparison, recorded/synthetic integration and the live assistance experiments. Human judgments, model candidates, scripted outcomes and observed game events require separate evidence. LIVE-83 issued six camera adjustments without F, entry or lift travel. In `POC008-Live-84`, `Start-Live.cmd` launches `controller.py`, whose execution method dispatches `attempt83.execute`. That path uses `panel83.Panel.locate`. Spatial-model code is available in `vision.py`; the panel-alignment path does not invoke it. The conversation records a pause; the independent review could not verify LIVE-84 execution status from local artifacts.
- **MoGe-2 spatial perception — completed local inference research.** MoGe-2 ViT-S produced estimated depth, normals, masks and intrinsics on five retained stills covering panel, full-client, floor and hull views. Both devices ran FP32 at batch one, 1,200 tokens and a maximum input edge of 768 px. Across three timed calls per still (15 per device, warm-up excluded), median latency was 461.41 ms on the eight-thread Ryzen 9 9950X3D run and 23.50 ms on the RTX 4080 SUPER. Timing spans a preloaded tensor to CPU-accessible outputs and excludes decoding, resizing, tensor preparation and saving. The CPU run peaked at 1,441.4 MiB of Windows process working set, including Python and libraries. The trial establishes local geometry execution. Semantic recognition, calibrated distance or clearance, navigation, boarding and sustained end-to-end performance remain unvalidated. [Research report](../AIMate-Deployment/Development/POC-MoGe2-02-Local-Inference/RESULT.md) · [CPU measurements](../AIMate-Deployment/Development/POC-MoGe2-02-Local-Inference/trial-cpu/measurements.json) · [CUDA measurements](../AIMate-Deployment/Development/POC-MoGe2-02-Local-Inference/trial-cuda/measurements.json)
- Revisit this provisional inventory when the missing review and catalogue (if one exists) are available.

### Preliminary release choices

Source: the owner's preliminary V1–V4 choices in the project discussion. The numbers below refer to the numbered discussion inventory; command keys refer to the [runtime registry](scripts/aimate_boarding_runtime.py). V1–V4 express desired release scope. M00–M10 remain engineering milestones. All unmentioned features and original requirements retain their existing status as unprioritized future work. CPU-first/offline operation, optional two-PC support, configurable storage, versioned ship profiles and reusable perception/task services continue to constrain the design.

| Release | Owner's wording | Registry and discussion links | Open scope |
|---|---|---|---|
| V1 | “keep the game active” | #22 `activity`; #21 `session` is related | The owner requested minimal activity such as a small mouse movement to avoid AFK. The inactivity interval and eligible game states remain open. |
| V1 | “auto accept all missions in a party”; “on request accept only the next mission” | #19 `mission`, two distinct modes | Define eligible party offers, how automatic mode is turned off, and which mode takes precedence. Both modes have offline replay evidence below. Switching behavior is provisional. |
| V1 | “on request accept a party invitation” | #18 `party` | Clarify whether the request selects a pending invitation, a named inviter or the next invitation. |
| V1 | “wake word, voice commands and at least partial local conversation” | #31 `voice`, #33 `llm` | The wake-up name defaults to **AIMate** and the user can change it in Settings. Saving the preference does not enable listening. Acoustic detection, model selection and conversation acceptance remain open. |
| V2 | “basic mining helper: laser on/off and increase/decrease power” | #24–27 `laser_on`, `laser_off`, `power_up`, `power_down` | Define power-step size and valid station state. Seat entry/exit remain unprioritized. |
| V3 | “turret combat, follow me, stop here” | #13–17 combat group; #2 `follow`; “stop here” has no exact registry key | Identify the combat subcommands needed. Clarify movement hold versus task cancellation; retain the independent emergency Stop. |
| V4 | “come to my hangar and board ships” | #3 `hangar`; #1 `board_perseus` is simulation-only. Related #4 `approach`, #7 `doors` and #42 `AIM-TUR-001` | Define the first ship profiles, entrance and observable boarding endpoint. Related commands are dependencies to discuss, not separately committed scope. |

### V1 release status

**V1 runtime scope.** The 35-command replay registry enables simulated boarding. Separately, the Windows UI now offers opt-in Keep Active and labeled party training capture, through a [foreground game port](scripts/runtime_game_actions.py). Both start idle. The Windows runtime also has separate opt-in invite and shared-mission acceptance through the `[` binding. Both controls require a locally approved detector from independently reviewed sessions. See the [capture and evaluation workflow](docs/party-invites.md). Live acceptance and the AFK effect of mouse activity are unverified. The 40 original product acceptance cases remain `NOT_RUN`. The V1–V4 choices above define release intent, and every unselected feature remains unprioritized future work. [Command registry](scripts/aimate_boarding_runtime.py) · [Product acceptance cases](tests/acceptance-cases.csv)

| Player-facing V1 feature | Demonstrated locally | Still needed for the player |
|---|---|---|
| Keep the game active (#22) | Experimental Windows switch. One relative mouse unit after 60 seconds of observed foreground eligibility and desktop inactivity; alternate direction on successive nudges. Focus loss restarts the wait. Mock input and Stop tested. | Confirm game-side AFK behavior. A focus change between the last check and system mouse dispatch can redirect one nudge. |
| Accept party mission shares (#19) | Authored replay separates automatic acceptance from a one-shot request. Next-only disarms after one eligible share; cancellation disarms either mode. The owner reports that `[` accepts a shared mission in their configuration. | Verify real incoming shares, membership, identity, freshness, target-bound delivery and game-side outcome. The reported key does not identify the prompt. Mode precedence remains provisional. [Mission task](scripts/mission_replay.py) · [Boundary regressions](tests/test_replay_boundaries.py) |
| Accept a party invitation on request (#18) | F8 saves a labeled foreground game frame during explicit training capture. The separate offline auto replay confirms consecutive labeled observations and makes one decision per offer after enable. | Automatic input is unavailable pending a validated visual detector, event boundaries, verified binding and outcome evidence. See the [local capture and evaluation procedure](docs/party-invites.md). |
| Voice commands and wake word (#31) | The [Tk settings panel](scripts/runtime_settings.py) saves a validated wake-up name locally. Four authored transcript phrases route to the replay tasks. Separate CPU WAV trials ran on local synthetic speech. | Human speech, acoustic wake detection, microphone operation, second-PC behavior and reliable spoken cancellation are unverified. [Transcript router](scripts/transcript_replay.py) · [WAV experiment](experiments/synthetic_wav/README.md) |
| Partial local conversation (#33) | One deterministic typed question, “What are you waiting for?”, reads the mission task's off, next-only or auto state, including after consumption or cancellation. | Free-form conversation and a local chat backend remain unverified. [Typed status](scripts/typed_status.py) · [Status tests](tests/test_typed_status.py) |

**Independently scored synthetic speech baseline.** The frozen guard activated on **0/16 supported takes** and falsely activated on **0/32 negative clips**. The already-armed cancellation-only fixture completed **0/4 intended cancellations**. All 48 clips were rejected in each guarded context, including the separate explicitly selected invitation context. In the cancellation fixture, rejection discarded the synthetic transaction before publishing a decision; it did not demonstrate a spoken stop. The holdout used the familiar David and Zira synthesized voices. In the separate development set, David's “Accept party invitation” was the only guard pass among eight supported takes. It produced `would_accept_invitation` only with an explicitly selected synthetic invitation; the default context had no selection and produced no action. There is no human, microphone or live-stop evidence. [Development WAV result](experiments/synthetic_wav/README.md) · [Challenge composition](../AIMate-Deployment/Development/POC-ASR-Heldout-Synthetic-01/README.md) · [Sealed outputs and counts](../AIMate-Deployment/Development/POC-ASR-Heldout-Synthetic-01-Blind-Baseline/verification.json) · [Output manifest](../AIMate-Deployment/Development/POC-ASR-Heldout-Synthetic-01-Blind-Baseline/MANIFEST.sha256)

**Evidence provenance.** The sealed run records per-file outcomes in `observations.jsonl`. Reproducing the scored denominators (16 supported, 32 negative, four intended cancellations within the supported set) requires joining the appropriate condition's rows to the separate reviewer key by opaque WAV filename and SHA-256. The key was withheld from recognition. At independent review, seven distinct linked targets were outside the checkout and 16 were untracked inside it. The key link below brings the external count to eight. HEAD alone cannot reproduce the linked evidence. [Local reviewer key for scoring](../AIMate-Deployment/Development/POC-ASR-Heldout-Synthetic-01/challenge/review/expected.csv)

**Review findings and fix evidence.** The independent WAV audit found malformed recognizer values could route or raise an exception. The corrected adapter checks the full schema and finite, nonboolean numeric fields. Rejection emits off/null and CLI exit 1; completion emits exit 0. PCM span coverage cannot validate the words **inside** the span: a well-formed, high-confidence wrong result injected over negation, silence or noise still routed. The independent typed-status audit found that a cancellation typed at the question prompt left authority intact without telling the player. The corrected reply explicitly says nothing was cancelled and reports the actual mode. A question preserves mission authority and retires an invitation selection. Documented headless fix runs passed 93/93 WAV/transcript and 35/35 status/transcript cases. The 35/35 count is the builder's status/transcript test run. The [saved independent typed-status review](experiments/independent-roadmap-and-typed-status-review.md) records 6/6 CLI output checks, 30/30 subsequent mission-offer outcomes and 45/45 invitation-binding outcomes. The independent observations were recorded in the conversation and later summarized in that report. No standalone raw probe log was saved. [WAV correction and native controls](experiments/synthetic_wav/README.md) · [WAV regressions](tests/test_synthetic_wav.py) · [Typed CLI and authority regressions](tests/test_typed_status.py)

**Separate spatial research.** MoGe-2 ran locally on CPU and CUDA and showed relative depth ordering in selected views. Crop changes shifted estimated depth and a known opening yielded a reversed range ordering. Metric accuracy, semantic recognition, clearance, navigation and boarding remain unvalidated. V1 has no dependency on this research. [MoGe-2 research summary](../AIMate-Deployment/Development/POC-MoGe2-03-Hangar-Geometry/RESEARCH-SUMMARY.md)

### V1 implementation evidence by increment

**V1 evidence — next shared mission.** The [offline task](scripts/mission_replay.py) consumes an ordered synthetic event stream through the existing runtime's `--replay-next-mission` entry point. For this fixture, “next” means the first newly identified mission offer from the selected party after an explicit request. It emits one `would_accept` decision with the request and offer IDs, then disarms. Cancellation clears the pending request; another request while armed does not queue a second acceptance. Previously seen offers (including uncertain observations), other parties and invitations cannot consume the request. This assumes stable IDs and an already identified party within one replay. Perception, speech, game input and confirmation of actual mission acceptance remain open. The GUI registry lock and all product acceptance rows retain their prior values.

From the repo root, run `.\.venv\Scripts\python.exe -B scripts\aimate_boarding_runtime.py --replay-next-mission tests\fixtures\next_party_mission.json`. The [seven-event fixture](tests/fixtures/next_party_mission.json) expects exactly one decision for `request-1` / `next`; the [regression tests](tests/test_mission_replay.py) cover replay, cancellation, rearming and invalid streams.

**Local regression record:** the existing suite passed 126/126 with an isolated pytest temp root. The first expanded run passed 135/136, with one failure in the existing annotator layout case `test_large_preview_layout[size6]`. That case and all ten replay cases passed together (11/11); the unchanged full recheck passed 136/136. These are component and simulation results. The product acceptance registers still record 40/40 cases as `NOT_RUN`.

**Separate research:** the completed MoGe-2 still-image trial above supplies research evidence only. V1 has no dependency on this research.

**V1 evidence — automatic party mission shares (#19).** Both modes use the same [session-scoped replay task](scripts/mission_replay.py) and typed event contract. The synthetic source supplies the current party ID, offer ID and classification. A fresh `request_auto` selects automatic mode: each newly eligible share produces one `would_accept` decision tied to the enabling request ID. Invitations, uncertain observations and other parties' offers are ineligible. No perception model or game backend is invoked.

For this increment, a fresh request for a different mode **replaces** the current mode. Switching to next-only consumes at most one eligible offer and ends in off; automatic mode does not resume underneath it. Repeated requests for the same mode do not reset its start. Cancel disarms either mode. Offer and request identity survive mode changes within the session so redelivery cannot accept an offer twice or undo cancellation. Party changes require a separate replay session.

Freshness uses fixture sequence numbers. An optional `issued_seq` identifies when an offer originated (default: the observation's sequence); it must be later than mode activation. Optional `expires_seq` is exclusive. Malformed lifetimes or gaps in the ordered stream reject the replay. Without source-provided timing, an unseen delayed offer cannot be distinguished from a new offer. Real offer identity, classification, expiry, party membership, exact eligibility rules, user approval of mode precedence and game-side confirmation remain open.

Run from the repo root: `.\.venv\Scripts\python.exe -B scripts\aimate_boarding_runtime.py --replay-missions tests\fixtures\auto_party_missions.json`. The [15-event fixture](tests/fixtures/auto_party_missions.json) expects two automatic decisions, then one next-only decision, and ends off. [Automatic-mode regressions](tests/test_auto_party_missions.py) exercise both switch directions, request/offer duplicates, cancellation, first-seen stale offers, expiry, uncertain offers, invitations and wrong parties. This adds simulation evidence only; the live mission lock and product acceptance cases remain unchanged.

Validation for the automatic-mode increment: 87/87 targeted mission and boarding-runtime tests passed in 8.01 s; the full offline suite passed 145/145 in 32.43 s (136 previous cases plus nine new cases). The CLI fixture assertions check every event outcome and the final off state.

**V1 evidence — on-request party invitation (#18).** The [invitation decision task](scripts/invitation_replay.py) uses the mission replay's ordered-event validation and the same headless runtime entry point. For this demo, a request selects one currently visible invitation. It must identify its party, offer and exact latest observation. Expiry is exclusive. Replacement, cancellation, disappearance or ambiguity retires the observation. Multiple plausible offers in a single view must be represented as uncertain. A fresh observation and request are needed to retry. Repeated requests and accepted offer IDs cannot authorize another acceptance in the same session. A mission share is ineligible. No request arms a future invitation. Named-inviter and next-invitation behavior remain undecided. Automatic/next-only mission switching remains provisional.

Run from the checkout root:

```powershell
.\.venv\Scripts\python.exe -B scripts\aimate_boarding_runtime.py --replay-party-invitation tests\fixtures\party_invitation.json
```

The [nine-event fixture](tests/fixtures/party_invitation.json) expects one `would_accept_invitation` decision at event 7 for group-B's invitation observed at event 6. All source IDs, issue and expiry positions are authored within one synthetic stream. They provide neither game identity nor wall-clock freshness. The [regressions](tests/test_party_invitation_replay.py) cover the CLI decision record, replacement, uncertainty, cancellation, redelivery, expiry and malformed references. Live party and mission commands remain locked. Speech, real offer recognition, membership verification and a game-side response remain open.

**Retained perception evidence.** Under `G:\AIMate-Workspace\Recordings\LIVE-5.0.0-13468618\RSI-Perseus`, three frames per recording (25%, 50%, 75% by frame index) were inspected in Dataset-001 (2 recordings), Boarding-002 (4) and Boarding-003 (4). No verified invitation or mission share was found in the 30 samples. Two notification crops showed channel-join notices. Across the three workspace annotation databases, 0 of 1,003 annotation rows had label text containing `mission`, `invit`, `party` or `share`. The boarding perception classes supply no verified offer identity or lifetime. Sampling can miss brief events. A real adapter remains pending.

**Evidence needed for a perception replay.** Use receiving-player clips spanning before appearance through resolution: a mission share from a verified current party member, an incoming party invitation, and similar-looking channel/chat/mission updates with no actionable offer. Include replacement, overlap, expiry, unreadable/partial text and repeat observations; retain separate independently labeled recordings for validation. Record clip identity/hash, game build, resolution/HUD settings, native frame index and presentation timestamp/time base. Label event type, visible region, onset/end, uncertainty, and only those sender/party/offer or outcome details the source supports. Record the evidence for current-party membership separately. Leave unavailable identity, timestamps or resolution outcomes unknown; do not generate them from replay order.

Invitation increment validation: 107/107 targeted invitation, mission and runtime cases passed in 8.06 s. The full offline suite passed 165/165 in 32.53 s, including all 145 prior cases and 20 new invitation cases. The 40 product acceptance cases remain NOT_RUN.

**V1 transcript demo (#31 voice, #18 party, #19 mission).** The headless runtime now routes four English phrases via the registered command keys to the existing offline tasks. No recorded transcript fixture or existing transcript interpreter was identified in the inspected local sources. The [demo session](tests/fixtures/transcript_party_session.json) contains authored text and typed synthetic observations in one sequence.

| Transcript | Replay behavior |
|---|---|
| Accept the next shared mission | Arm next-only for the session's current party. |
| Accept all mission shares from my party | Enable automatic decisions for eligible new offers from that party. |
| Cancel mission acceptance | Disarm either mission mode. |
| Accept party invitation | Require the request's separate party ID, offer ID and reference to the immediately preceding visible invitation. A transcript alone cannot supply that binding. |

Run from the checkout root:

```powershell
.\.venv\Scripts\python.exe -B scripts\aimate_boarding_runtime.py --replay-transcripts tests\fixtures\transcript_party_session.json
```

The fixture produces mission decisions at events 2 and 7 and an invitation decision at event 4. Event 8 (“Accept it.”) dispatches nothing. Cancellation at event 10 disarms automatic mode; redelivery of the earlier enable request cannot rearm it. The [router](scripts/transcript_replay.py) matches whole phrases, allowing case, internal whitespace and a final period. Unsupported or compound text leaves the mission mode as it was. Every intervening turn retires the previous invitation observation. Request IDs are single-use across both tasks in this replay. Mission mode precedence remains provisional.

The [tests](tests/test_transcript_replay.py) exercise decisions using authored request IDs, party/offer IDs and sequence positions. Microphone input, wake word detection, speech recognition, real notification recognition, real request-to-invitation binding, conversation and game-side acceptance remain open. The GUI commands remain locked and product acceptance remains NOT_RUN. V1 has no MoGe-2 dependency.

Transcript increment validation: 123/123 targeted cases passed in 8.19 s. The full offline suite passed 181/181 in 33.01 s, including all 165 prior cases and 16 new transcript cases.

**Replay review corrections.** The one-shot entry rejects an entire stream containing `request_auto`. The separate two-mode entry and the transcript entry retain their provisional switching and cancellation rules. All four replay CLIs reject duplicate JSON object keys at any depth before routing. An invalid file emits no decision report.

Within a mission replay, the first observation pins the effective issue sequence for its (party, offer ID), using the observation sequence only when the synthetic source omitted issuance. Repeats inherit omitted fields. A supplied issue must match, and an explicit expiry cannot change. A previously unknown expiry may be supplied only if it comes after first observation. Compatible repeats cannot produce another acceptance. Contradictory lifetimes invalidate the replay. These rules do not establish source freshness for a previously unseen delayed offer. Real adapters and input remain locked. [CLI and lifetime regressions](tests/test_replay_boundaries.py)

Review correction validation: 144/144 targeted replay and runtime cases passed in 9.03 s; the full offline suite passed 202/202 in 33.23 s (181 prior cases and 21 added regressions). Product acceptance remains NOT_RUN.

**Transcript cancellation recheck.** Both reported failures reproduced in the local working tree after the mission fixes. A transcript request ID now binds to its normalized phrase and original selection (party, offer ID and observation sequence, or no selection). An identical redelivery has no effect. Conflicting reuse invalidates the entire offline replay and the CLI emits no decision report. A fresh “Cancel mission acceptance” disarms either mission mode even if the caller attached a complete, well-formed invitation selection. It performs no invitation action. A malformed selection rejects the replay. Each transcript row records the mission mode and enabling request after processing. In particular, bare “stop” is unsupported and leaves an existing auto mode armed; use “Cancel mission acceptance” with a fresh request ID.

Source limits still apply. Sequence order cannot prove the freshness of an unseen delayed event. Across views A/B/A, a new observation sequence distinguishes the two sightings of A, but cannot establish whether they depict the same real offer or a new one with a reused identifier. Requests bind to the selected observation; accepted offer IDs stay deduplicated within the synthetic session. Real notification recognition, real identity binding and game input remain locked or unimplemented.

Cancellation validation: 152/152 targeted replay and runtime cases passed in 9.27 s. The full offline suite passed 210/210 in 32.85 s, including all 202 prior cases and eight new regressions. The real runtime preferences file retained its pre-test hash and modification time.

**V1 wake gate (#31).** The [standalone authored-turn replay](scripts/wake_replay.py) uses fixture wake events and counts expiry in turns. Closing or resetting the gate leaves an armed mission mode in force. The independent recheck observed that a denied cancel left auto or next-only armed for a later eligible offer. A fresh, authorized cancel disarmed either mode.

The independent, headless wake suite had 35 passes and 9 deselections. Separate in-memory probes observed zero transcript replay entries, mission task calls or decision output for all 22 invalid streams. A valid control reached the task. Acoustic wake detection, real-time expiry and live stop remain untested. The [independent wake-gate recheck](experiments/wake-gate-independent-recheck.md) records the tested cases.

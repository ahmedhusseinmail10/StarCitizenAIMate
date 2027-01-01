# Requirements

The original baseline below records the proposed product requirements. Current implementation and verification status are tracked in the [traceability table](../requirements/traceability.csv).

## AIM-BOARD-001

Run the selected Perseus boarding route and verify arrival visually before marking it complete. The [boarding guide](BOARDING.md) records the starting conditions and demonstrated upper-turret result.

## AIM-QUEUE-001

Run triggered actions in order and show their outcomes. Allow retry or removal of a stopped action. The [queue tests](../tests/test_runtime_action_queue.py) cover these transitions.

## AIM-CORE-001
Lightweight Windows utility.

Acceptance: Install and launch on supported Windows 11 host.

## AIM-CORE-002
CPU-only inference.

Acceptance: Run exported model with CPUExecutionProvider.

## AIM-CORE-003
NVIDIA AMD Intel compatibility.

Acceptance: Test CPU fallback on each hardware family; acceleration optional.

## AIM-CORE-004
Offline operation.

Acceptance: Run core features with network disconnected.

## AIM-CORE-005
Adaptive resources.

Acceptance: Enforce configured resource limits and degrade gracefully.

## AIM-CORE-006
Two-PC operation.

Acceptance: Authenticated LAN inference with local fallback.

## AIM-TUR-001
Universal ship profiles.

Acceptance: Load two distinct versioned ship profiles.

## AIM-TUR-002
Configurable turret stations.

Acceptance: Validate mount and station constraints.

## AIM-TUR-003
Weapon size and type.

Acceptance: Reject incompatible weapon size/type.

## AIM-TUR-004
Multiple weapon groups.

Acceptance: Simulate independent group selection.

## AIM-TUR-005
Energy and ballistic simulation.

Acceptance: Verify energy recharge and ammunition depletion.

## AIM-TUR-006
Missile and torpedo profiles.

Acceptance: Validate bespoke and ordnance metadata in simulator.

## AIM-TUR-007
Shared visual model.

Acceptance: Evaluate held-out simulated HUDs across ship profiles.

## AIM-UPD-001
Versioned game data.

Acceptance: Record source and game build for each profile.

## AIM-UPD-002
LIVE PTU EPTU isolation.

Acceptance: Switch channels without cross-contamination.

## AIM-UPD-003
Incremental training.

Acceptance: Compare candidate against frozen regression set.

## AIM-UPD-004
Independent model and data updates.

Acceptance: Update either artifact without replacing the other.

## AIM-UPD-005
Rollback.

Acceptance: Restore last verified compatible manifest.

## AIM-PERF-001
FPS impact below 5 percent target.

Acceptance: Compare repeated paired runs on target PC; no automated game control.

## AIM-PERF-002
Lite RAM below 1 GiB target.

Acceptance: Measure peak process-tree working set during representative run.

## AIM-PERF-003
Lite VRAM below 1 GiB target.

Acceptance: Measure incremental GPU memory during representative run.

## AIM-UI-001
Approved logo and black silver cyan theme.

Acceptance: Owner approves UI and exact logo asset.

## AIM-REL-001
Standalone Windows installer.

Acceptance: Install and uninstall on clean Windows VM without Python.

## AIM-COST-001
No mandatory paid APIs.

Acceptance: Audit runtime network and dependencies.

## AIM-COST-002
No mandatory cloud services.

Acceptance: Demonstrate offline operation.

## AIM-COST-003
SQLite instead of SQL Server.

Acceptance: Inspect database dependencies.

## AIM-COST-004
Free eligible development tools.

Acceptance: Verify applicable license terms.

## AIM-COST-005
No mandatory runtime subscription.

Acceptance: Install on clean host without paid account.

## AIM-COST-006
Approval before paid dependency.

Acceptance: Review dependency change policy.

## AIM-COST-007
Distribution license review.

Acceptance: Inventory licenses and notices before release.

## AIM-STOR-001
Configurable datasets.

Acceptance: Override dataset path.

## AIM-STOR-002
Configurable models.

Acceptance: Override model path.

## AIM-STOR-003
Configurable temp.

Acceptance: Override temp path.

## AIM-STOR-004
Separate drives.

Acceptance: Test distinct workspace and cache volumes.

## AIM-STOR-005
Free space monitoring.

Acceptance: Warn and stop safely at configured threshold.

## AIM-STOR-006
Checkpoint retention.

Acceptance: Prune only eligible old checkpoints.

## AIM-STOR-007
Automated backup.

Acceptance: Restore sample backup and verify hash.

## AIM-STOR-008
No hardcoded drive letters.

Acceptance: Run with alternate root.

## AIM-STOR-009
Single drive support.

Acceptance: Run all paths on one volume.

## AIM-STOR-010
Exclude large files.

Acceptance: Verify git ignore rules and CI size check.

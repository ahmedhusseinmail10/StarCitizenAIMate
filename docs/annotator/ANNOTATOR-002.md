# Annotator 002 — development increment
Base: 04980ec (Annotator 001 Hotfix 01). Free/offline; same Python dependencies and SQLite schema. Existing dataset identity, annotation rows, session position and export format unchanged. Back up the Annotations folder with the app closed before upgrading. Do not use 001 to edit frames labeled by 002: its older taxonomy cannot preserve new IDs on save.

Run the existing launch command. The grouped label panel scrolls independently; use its scrollbar. Add custom label creates a workspace Config/annotation-labels.json file atomically; IDs are lowercase underscore-separated and unique. Approved labels cannot be removed. Custom labels can be grouped by editing this JSON while the app is closed; keep IDs stable. Previously stored IDs missing from configuration are recovered in the GUI. No ship-specific hardcoding. One instance per workspace. Next matching label cycles through matching frames; Next unlabeled skips rejected, duplicate and blurry frames. Reviewed means quality other than unreviewed; labeled means at least one label, independently of quality. Export behavior unchanged. Temporal labels require neighboring frames or video evidence; do not infer movement from a still. Keep raw dataset and config/annotation database outside Git.

| ID | Requirement | Acceptance |
|---|---|---|
| AIM-ANN2-001 | 24 approved labels | Verify all IDs and groups |
| AIM-ANN2-002 | Custom label persistence | Add label, reopen, reject duplicate |
| AIM-ANN2-003 | Legacy preservation | Existing rows and cursor unchanged |
| AIM-ANN2-004 | Progress | Reviewed and labeled counts independently correct |
| AIM-ANN2-005 | Navigation | Next unlabeled and next matching label correct |
| AIM-ANN2-006 | Layout | Six geometry regressions plus native Windows manual scroll and slider checks |
| AIM-ANN2-007 | Source protection | Existing export/path protection tests |
| AIM-ANN2-008 | Offline/free | No new dependencies |

Container tests use synthetic data and Xvfb. Windows, actual legacy database, DPI, laptop and manual custom label workflow pending. BUG-004 remains monitored. CI workflow unchanged and discovers expanded tests. No training performed.

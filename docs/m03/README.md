# M03 — database increment 1
Status: candidate, not milestone acceptance. Parent baseline 606396e. Free Python standard library and SQLite only. No live game integration.

## Requirements and acceptance mapping
| ID | Requirement / acceptance | Parent | Test |
|---|---|---|---|
| M03-R01 | Build records identify channel, version, source and synthetic flag; three channels coexist | AIM-UPD-001/002 | test_channels |
| M03-R02 | Ship identity scoped to build; reject missing build and null identity | AIM-TUR-001 | test_cross_build, test_null_key |
| M03-R03 | Stations scoped to ship, mounts scoped to station; reject foreign station membership | AIM-TUR-002 | test_cross_station |
| M03-R04 | Explicit mount compatibility requires matching size and type | AIM-TUR-003 | test_wrong_size, test_wrong_kind |
| M03-R05 | Bespoke items require explicit compatibility like other weapons | AIM-TUR-006 | test_unlisted_bespoke |
| M03-R06 | Multiple groups per loadout; members must be equipped mounts | AIM-TUR-004 | test_multiple_groups, test_cross_station |
| M03-R07 | JSON import/export preserves row content, not row order | AIM-UPD-001 | test_roundtrip |
| M03-R08 | Import never overwrites an existing database; invalid import removes candidate | AIM-UPD-005 | test_no_overwrite, rejection tests |
| M03-R09 | Support all five weapon categories and multiple ships/stations with real verified build data | AIM-TUR-001/002/003/006 | Pending expanded fixtures and owner validation |
| M03-R10 | Offline, configurable paths, no paid dependency | AIM-CORE-004 | Pending Windows offline acceptance |

## Architecture
Build -> ships -> stations -> mounts; build -> weapons; compatibility joins mount and weapon using build, size and type. Station -> loadouts -> equipped mounts; loadouts -> firing groups -> group members referencing equipped mounts. Composite foreign keys prevent mismatched scope. SQLite foreign keys enabled by catalog connection; external clients must enable them too. Schema version 1 uses a separate file from the original baseline schema; no migration of existing databases is attempted. Exact size/type matching is a provisional conservative rule, not verified game behavior. Source provenance is build-level only. JSON is trusted local input, not a hardened untrusted ingestion interface.

## Implementation plan
1. Import additive candidate and run tests on Windows. 2. Expand fixtures for multiple ships, remote stations, all weapon types, cross-build and cross-loadout rejection, update/delete and malformed input. 3. Review real game data sources and licensing; model mount flexibility, bespoke restrictions and per-record provenance. 4. Add verified build data, profile queries and management operations; test migration, rollback and backup. 5. Update parent traceability and record Windows/CI evidence; review and approve before merge. M04 owns automated patch discovery. Simulation dynamics and AI are outside M03.

## Local acceptance
From repository root run `python -m unittest discover -s tests/m03 -v` and `python scripts/check-baseline.py`. Test names above are executable acceptance checks for the first increment only. Record actual Windows version, Python/SQLite versions, commit, date and output. Do not mark parent requirements passed yet.

CLI examples (choose unused paths outside repository; parent folder must exist):
```
python game-data/m03/catalog.py import G:/AIMate-Workspace/Datasets/m03-demo.db game-data/m03/synthetic.json
python game-data/m03/catalog.py export G:/AIMate-Workspace/Datasets/m03-demo.db G:/AIMate-Workspace/Exports/m03-demo.json
```
Use `init` with a new database path for an empty catalog. No real game specifications included. Existing baseline schema and requirements files are untouched. CI uses existing GitHub Actions allowance; no paid services required. Do not enable paid overages.

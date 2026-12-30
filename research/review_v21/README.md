# Synthetic evidence review desk (v2.1)

This Windows research package exercises reviewer and custodian workflows using generated shapes, small PNGs, and byte strings that stand in for source clips. Each invocation owns a fresh temporary directory. Closing the demo or finishing the tests removes the catalog, images, packets, answer histories and custody records from that session. A crash can leave temporary files. Use invented reviewer IDs and observations.

## Run

Run from this directory with 64-bit Windows CPython 3.12, Pillow and Tkinter. Use a local Windows temp directory with a canonical drive path and ordinary ASCII path components. The full suite uses a desktop for six live Tk tests and a filesystem supporting hard links and junctions. Tested with Python 3.12.10 and Pillow 13.0.0.

```powershell
python -I -B test_v2.py
python -I -B review.py list
python -I -B review.py review practice-b01 practice-reviewer
python -I -B synthetic_fixtures.py B01
python -I -B protected_review.py B04 --reviewer-only
```

The first viewer command opens a geometric practice frame. The last two commands generate an intake, freeze its selected frames, issue an assignment to an invented reviewer, and open slot one in the corresponding lane. Both lanes contain generated inputs. To run only the cases that do not create a window, use `python -I -B test_v2.py Contracts`. The current test module imports Tkinter in both modes. Use `python -I -B test_v2.py WindowTests` for the live window cases.

## Review and custody

Enter a role and drag a box. Coordinates refer to half-open boxes in the native image, including after resize or zoom. For an apparent B01 pairing, number distinct name and marker objects, transcribe the visible name and range, and record the alternative markers considered. Ownership remains unresolved. B04 supports unknown and conflict alongside panel categories. Both forms record visible evidence, uncertainty and prior exposure.

Reopen retrieves the named reviewer's last saved revision. Close and Reopen prompt before discarding a dirty draft. Save records a receipt for a particular revision. The viewer shows `Unsaved changes` when text, category or boxes differ from the clean draft. It clears the previous receipt on edit. Reverting the entire draft restores its clean status. A successful save shows the revision and receipt. Confirmed reopen restores the saved revision; Cancel preserves the draft. Save and reopen report validation and I/O failures. Structurally damaged ledger entries can raise `KeyError` or `TypeError` outside that feedback.

Within a generated session, the custodian's intake, prepare, release, context and compare commands use only session-local state. Tests exercise the intake, prepare and release parsers in process and call the context function directly. The compare parser has no equivalent invocation test. Assignment consumption requires the packet digest, reviewer ID, lane and one-based slot. Each process gets a new session, so a digest from an earlier invocation cannot reopen an old assignment. Context remains a separate attributed statement bound to a specific observation, subject and revision. Corrections carry the prior receipt. Conflicting answers remain separate by reviewer.

## Boundaries exercised

- The generator supplies the expected catalog digest from the serialized bytes in memory. Built-in frames must belong to the synthetic practice catalog. Within the named lane, only `original.bin` can serve as the synthetic source and only `f0.png` and `f1.png` can serve as frames. A reserved synthetic date and the generated practice source and frame hashes exercise exclusions. Packet verification rechecks the complete ordered inventory before file verification.
- The retained Win32 reader pins canonical file and ancestor handles, denies write/delete sharing while held, checks final paths and rejects reparse points and multiply linked files before reading. Release checks the source digest, frame digests, formats and dimensions. The viewer revalidates the selection for the ledger lane and reviewer before decoding the image or recording the selection. These are scoped read checks, not session-wide locking. Use a private temporary directory and one session per process.
- Publication measures the serialized payload, writes a fresh staging file, flushes and calls fsync, then uses Windows same-directory no-overwrite rename. History readers verify sequence numbers and digest links. Tests exercise interrupted publication, collisions and reopen. Hash chains and locally generated pins do not authenticate people, prevent privileged rewriting or establish independent custody.
- Tests reach exactly 4,000,000 bytes for the stored event, prepared ASCII request and compact UTF-8 assignment packet, and reject an additional byte. Coverage includes authorization serialization at 1,024 bytes, stale context revisions, lane and actor isolation, path substitution, modified frames, hard links, junctions, native box geometry and unsaved drafts.

## Scope and omissions

The extraction retains the v2.1 review forms, assignment and custodian logic, local I/O boundary and synthetic regression cases. It replaces the installed release layout, machine paths, real archive dates and digest exclusions, catalog pin and historical selections with a generated session policy. It uses its own packet version. It includes no supplied catalog, input/context template, release or parent manifest, validation report or log, original fixture, recording, derived image, populated inbox, ledger, receipt or assignment. Example requests and answers are built in code. The Windows publication and handle semantics have no POSIX implementation here.

The package tests field and byte consistency. It does not establish clip-to-frame extraction provenance, frame timing, reviewer independence, human accuracy, access control between users of a shared account, or performance on real recordings. No evaluation or production integration is included. The viewer includes the v2.2 draft-status change and its four live Tk regressions. Extraction provenance and reviewer independence require independently controlled records and custody.

# Mission share evidence handoff

**First missing item:** a permitted, continuous receiving-player development recording with a readable accepted-contract list before the share and a comparable refreshed list after resolution. This is a collection brief for the owner and an independent reviewer. No live test is authorized by this document.

## Recorder and custodian

**Entry condition for manual collection and any later no-input observation.** The owner or designated operator must establish that no armed, input-capable runtime is present and record who checked, when, and the basis (for example, a receiving system on which that runtime is absent). If its status is unknown or it is armed, defer. Leaving a switch untouched gives no evidence of its current state. Auto Accept Shared Missions can dispatch on two fresh matches at least 180 ms apart, even when the prompt was already visible. This protocol grants no permission to toggle settings or exercise input.

1. Before collection, agree on participants' permission, local custody and who may see each view. Assign neutral source/session aliases and reserve the whole session for development. Keep related views, repeats and extracted frames in the same split. Keep recordings, identities, manifests and labels outside Git.
2. Record the receiver's native view continuously. Start on the accepted list, show relevant entries and distinguishing details, scroll if needed, and record tab, filters and sort. Return to a clear HUD before the share. Keep the lead-in, full banner, competing notifications, any human response or deliberate nonresponse, resolution, and return to the visibly refreshed accepted list with comparable settings and coverage. Retain the entire interval even when nothing appears to change. Mark cuts, unreadable rows and missing refresh evidence.
3. Deliver the first complete baseline/share/refresh sequence on its own. Collect negatives and ambiguous examples in separately cited intervals: party invitation, unrelated alert, clear HUD, partial or overlapping banners, repeated title (including one already on the list), and an unanswered share through apparent expiry. For each overlapping banner, bracket onset with its own last confirmed absence and first confirmed presence. Mark occlusion or a missing boundary unknown. Disappearance alone cannot distinguish expiry, dismissal, replacement or acceptance.
4. Preserve the original bytes and SHA-256. Record receiving viewpoint, build, language, HUD scale, native client dimensions, window mode, recorder/codec, stream and clock basis. For derived frames keep source digest, decoder/version, frame index, native geometry/crop coordinates, PTS and timebase when available, decoded-pixel and export digests. Mark missing timestamps, variable cadence, drops, pauses, seeks and discontinuities. Bound onset between last clear and first visible frame, and disappearance between last visible and next clear frame. Across sources record the synchronization cue and uncertainty; leave alignment unknown if unsupported.

## Blinded review before predictions

For a planned comparison, the custodian freezes the source inventory and gives two independent reviewers the same neutral clips and frame references. Withhold OCR, predictions, action logs, scenario names, expected answers and the other reviewer's labels. Record each reviewer's role, prior exposure and any role overlap. A collector's account remains attributed context. A single blind review is exploratory only.

| Label separately | Minimum supporting evidence |
| --- | --- |
| Banner and interval | Cite source alias/digest and bracketing frame indices or times. Mark shared mission, party invite, other, clear, unknown or conflict. Record overlapping readings separately. A local event alias identifies a review interval only. |
| Sender | Cite evidence independently linking the sender to this share, such as a separately consented, synchronized sender-side view showing the distinguishable contract shared to this receiver. A nearby name or recollection alone leaves sender unknown. |
| Sender's membership at share time | Cite a time-linked party view identifying that sender as a member when the share occurred. An unlinked roster or membership at another time leaves this field unknown. |
| Visible offer ID | Transcribe an explicitly visible offer identifier and cite the frame binding it to this share. If absent, illegible or ambiguous, record unknown. A contract title or local review alias cannot supply this field. |
| Response and outcome | Record any visible human response or separately documented keypress as its own observation. Compare cited baseline and refreshed recipient-list entries, using a visible identifier or distinguishing details that uniquely link a new entry to this share. Label **verified accepted** only with that link. Record “no new matching entry visible at refresh” as a bounded list observation. An incomplete baseline, same-title collision, competing share, gap or ambiguous match leaves acceptance **unknown**. |

A uniquely distinguishable new recipient-list entry can support verified acceptance even when sender, membership or visible offer ID remains unknown. Keep those labels separate.

Each reviewer freezes their own answers, citations, unknowns and exposure declaration with a dated revision and digest. Only after both freezes may the custodian reveal either set to the other reviewer or release predictions for comparison. Keep disagreements side by side. Append corrections with the prior revision, reason, new citation and subsequent exposure. Retain unresolved cases, failed reads and missing evidence in the report.

## Separate decisions

- **Development replay:** use only approved development material offline. Compare the frozen labels with separately stored outputs and report misses, conflicts and unknowns. A journal row and its reader/helper pins are caller-supplied claims. In independent review, an injected callback labeled a blank frame and a caller supplied the published pins; the journal accepted the row. The separate generated test's six measured helper launches apply only to that run. Neither a well-formed row nor its pins prove an OCR invocation or game event.
- **No-input live observation:** requires separate owner scope, a verified observation path with no callable input, and a fresh check of the entry condition above. If any condition is unknown, defer.
- **Supervised action:** requires its own permission and owner-reviewed decision, bounded scope, an operator able to stop the trial, and independent recipient-side outcome checking. Neither development replay nor permission to observe grants permission to act. RB-000 and the owner-reviewed G0 decision remain open.

Existing references: desktop checkout `docs/party-invites.md` (capture classes, splits and dispatch limits) and `ROADMAP.md` (mission readiness); research [file adapter](../mission_file_replay/README.md), [journal](README.md) and [synthetic custody desk](../review_v21/README.md); architecture v6 §§3.1–3.4 and project checklist C02/C03/C05/D05.

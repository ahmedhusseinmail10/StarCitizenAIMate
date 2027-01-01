# Party invitations and shared missions

Open AIMate.exe and approve the Windows administrator prompt if shown. Under **Party & Missions**, use **Auto Accept Shared Missions** to arm the mission rule. It uses Windows Graphics Capture and English Windows OCR on the upper-center notification. **Keep Active** and **Auto Accept Shared Missions** start off on first use. Closing the window saves these two switches. Stop or Escape turns them off. Older saved selections still restore those switches and discard the former automatic party setting.

**Accept Party Invitation** runs once per request. Click **Play**, then return focus to the game within five seconds. The red button means AIMate is checking for a visible English invitation. Click it again to cancel. The button returns to its normal color after dispatch, timeout or cancellation. Stop and Escape also cancel a pending request.

Click the **microphone** to type one or more trigger phrases separated by commas. Saved phrases appear beneath the party action and can be removed individually. This button opens the phrase editor. Live speech recognition is unavailable in this build.

The mission rule stays in memory. It searches a band centered on the client, spanning roughly 9–17% of the window height from the top. The band scales with height, so widening a monitor preserves its horizontal alignment. A fresh **CONTRACT SHARED** heading (case-insensitive, with an optional colon and contract name) sends one unmodified `[` through the existing keyboard sender. One recognized CONTRACT SHARED: heading is sufficient for any contract. Contract names, wrapped details and reputation text to its right or below can vary. While armed, a wide read that misses the title can also trigger one independent read of the original title slot on the same frame. The slot must contain a single exact contract heading. Duplicate headings, chat containing the heading, and conflicting invitation text do not authorize this recovery. A partially obscured heading beside the mission marker can trigger a second read of the same frame. That read must confirm the contract header and both aligned action buttons before sending. Party invitations use the existing 3840 × 2160 heading-and-buttons reader and require two consecutive fresh matches at least 180 ms apart.

Both features check game identity, focus, frame age and Escape before dispatch. After accepting a mission, one verified clear HUD frame followed by a fresh, exact contract heading can trigger the next mission immediately, even with the same name. A persistent mission heading gets one keypress. Uncertain frames, a focus or size change, or a capture gap interrupt this shortcut. Outside that shortcut the automatic mission rule requires three verified clear frames spanning at least a second to rearm after dispatch. The party action instead requires a new explicit request and fresh invitation confirmation for each attempt.

Generated mission titles have been checked at 720p, 1080p, 1440p, ultrawide 1440p and 4K. A custom HUD scale or a title beyond the search band can still prevent recognition. Live timing and game-side acceptance have not been verified.

## Diagnosing an acceptance trial

Runtime diagnostics are local to `%LOCALAPPDATA%\StarCitizenAIMate\prompt-actions.jsonl`. The immediately preceding file is `prompt-actions.previous.jsonl`. Each holds up to 256 KiB. Records include UTC time, session ID, feature changes, focus acquisition, pause or stop, frame classification and detector readiness, capture and OCR durations, sample age and dispatch result. OCR observations include a fixed reason code for the first failing check, such as a header or button count, label alignment, background edges or a missing compass bearing. A retry result has a `retry_` prefix. These fields contain codes and numbers. A successful Windows down/up dispatch still requires checking the accepted contract list in the game.

The window helper checks the game client's size, alignment and ownership before returning a native-resolution crop. The mission reader normally submits a single 960 × 128 title band to its retained OCR engine at heights through 1440 pixels, or 1280 × 170 above that. The freshness clock starts just before capture. The controller rejects observations older than 500 ms. A change in client size or a sampling gap over 1.2 seconds resets the clear-frame sequence. The party reader can recheck damaged headings and buttons. The mission rule also uses the existing contract-and-buttons check when corroborating an obscured header.

## Optional capture and legacy template experiments


Existing captures stay under `%LOCALAPPDATA%\StarCitizenAIMate\party-captures`. The following describes the legacy training tools, which are independent of the OCR controls.

The log distinguishes an observed F8 (hook or held fallback), the start of a capture attempt, and its outcome. Focus-stop entries include the failed foreground check and counts for that arm. An observed F8 or a capture-start entry alone does not establish a saved file.

Training requests a single Windows Graphics Capture frame of the identified foreground game window. It saves only the client area. Windows may show its normal capture border. A capture refusal, timeout, empty frame, geometry change, focus loss or Esc ends the attempt. The error appears on the card and in the training log. OCR observation uses the same window capture helper.

| Class | Examples |
| --- | --- |
| party_invitation | Entire invitation with sender, wording and action hints. Include several senders, backgrounds and independent invites. |
| shared_mission | Genuine eligible mission shares. Include similar HUD locations and bindings. |
| other_notification | Friend requests, unrelated missions, alerts and messages with similar wording or keys. |
| no_prompt | The same HUD before and after each event, including varied backgrounds. |
| uncertain | Fades, occlusion, overlaps, partial text and ambiguous transitions. |

For legacy capture review, record the correct class, a distinct event ID, and a `train` or `holdout` split in the review sheet. Frames of the same continuous prompt share an event ID. Give clear-HUD intervals their own IDs. The reviewer updates `prompt-review.csv`; original PNGs stay in place. Blank review rows are excluded. You can also refresh the sheet with `scripts\prompt_detector.py inventory`. The preview reports native pixel coordinates under the pointer.

## Fit and independently evaluate

Use one game build, language, HUD scale, window size, accept binding and layout per candidate. Record these conditions and keep them fixed for use. Choose a tight rectangle around distinctive prompt wording and action hints using **training** images. The detector compares grayscale crops with reviewed templates and abstains on ambiguous, low-contrast or distant matches. It has no text parser or party-membership lookup. If the visible region cannot distinguish an eligible share, include the lookalike as a negative and withhold approval.

From the project root, substitute measured native-pixel coordinates in the first command.

```powershell
.\.venv\Scripts\python.exe -B scripts\prompt_detector.py fit --roi LEFT TOP RIGHT BOTTOM
.\.venv\Scripts\python.exe -B scripts\prompt_detector.py evaluate
```

Freeze the candidate before evaluating later sessions. Keep whole sessions and events together. A reviewer independent of fitting should label the held-out frames, check novelty of senders/backgrounds and verify the game context. The commands reject overlap by AIMate run and exact image content. They cannot verify who reviewed the captures or how representative they are.

For held-out **sequences**, repeatedly tap F8 about every quarter to half second through a clear HUD for over a second, the arrival and persistence of the prompt, and its disappearance. Continue under one provisional label and correct individual frames afterwards. Include neighboring unrelated alerts, fading prompts and independent offers. A gap over 1.2 seconds restarts frame confirmation. The evaluator uses the capture timestamps and the runtime event rule. Collect at least two distinct events of every class in each split, with at least two legible frames per positive event and clear interval. Those are mechanical minimums. Include substantially more independent real events before approving a configuration.

Evaluation prints a frame confusion table, unsafe clear classifications, missed or duplicated events and wrong actions. Any false positive acceptance, unsafe clear, missing required matches or incorrect event count fails the gate. After tuning, reserve fresh sessions for independent evaluation. An evaluator who has checked the real examples, configuration and passing report can explicitly promote the candidate:

```powershell
.\.venv\Scripts\python.exe -B scripts\prompt_detector.py evaluate --approve-independent-review
```

The approved model is available to offline template experiments. The runtime uses Windows OCR and rechecks focus and held controls before sending an unmodified `[` down/up pair. Focus loss pauses the automatic mission rule. Losing the game window after a party request has acquired it cancels that request. Confirm the game's accept binding is `[` and use the checked English HUD layout. A reported key send records Windows delivery. Check the party roster or contract list for game-side acceptance.

**Keep Active** remains a separate opt-in mouse-only action. It requires the same focused game for 60 seconds and at least 60 seconds of system input inactivity. It alternates a one-unit relative mouse movement, pauses on focus loss and starts a fresh interval on return. Its effect on game inactivity enforcement has not been measured.

The original offline invitation and mission replay commands remain available for authored event streams.

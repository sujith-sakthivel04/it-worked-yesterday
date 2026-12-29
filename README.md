# It Worked Yesterday v2.1 — corrected decision logic

Use this copy of core_logic.py in place of the inline version in Section 6. The original reference_fix.py and test_core_logic.py are included unchanged. test_different_lanes.py adds five regression tests. Your uploaded files remain unchanged.

## Run in the project environment

Use Python 3.12 with Pydantic 2 and pytest installed. From the extracted folder run

    python -m pytest -q test_core_logic.py test_different_lanes.py

The suite contains 89 cases including parameter expansions. The review environment lacked pytest, so a temporary local runner expanded the supplied parameters and used unittest.assertRaises for the exception checks. All 84 original cases and five additions passed on the corrected code. Run the actual pytest command in the build environment.

## What changed

The historical comparison uses three distinct checkpoints, any of which can coincide.

- last_good identifies the latest checkpoint that works with its own response.
- last_compatible identifies the latest checkpoint that accepts today's response.
- baseline identifies the latest checkpoint passing both tests. It supplies the historical application for the comparison matrix when available.

Only last_compatible determines the beginning of the latest continuous failure streak against today's reply. The new tests independently check both dates on 6,561 pairs of five-checkpoint histories ending with a confirmed failure. On the original four-checkpoint simulator, 4,182 of 20,736 histories reached a joint baseline. The old code missed 672 fragility dates among those 4,182. The corrected code missed zero on that subset. These counts describe simulated dates, not root-cause accuracy or production reliability.

The patch also requires three passes without failure signatures or three failures with equal, nonblank string signatures. Unrelated failures and missing recordings must be marked unknown by the caller before aggregation. A missing historical observation that could hide a jointly passing checkpoint now blocks an unsupported external-only conclusion.

## Example

In human checkpoint numbers, the recorded replies yield P F P F. Replaying today's response gives P P F F. The matrix uses checkpoint 1, today's reply last worked at checkpoint 2, incompatibility first appears at checkpoint 3, and the current observed failure starts at checkpoint 4. The Python indices start at zero. Add one only for display.

## Gate 1 handoff

1. Use the corrected module and run both test files. Preserve the new timing example.
2. Pin the selected day's final checkpoint ID and accepted response before any experiment. Keep visitor input immutable per case. Restrict history to the selected day. The current patient disk can belong to a different day.
3. Store the app checkpoint ID and response source ID independently for every comparison. If they come from different points in history, label the experiment as a replay. A passing comparison does not establish that the pair was actually observed together.
4. Expose the timing and verdict separately. A matrix establishes an interaction for selected snapshots and inputs. To name a dependency specifically, isolate it in a controlled trial with the rest of the app fixed.
5. Keep the input contract visible. The reference reader enforces 1–20 ASCII digits after normalization, while the proposed text box permits up to 40 characters of raw JSON. Reject invalid JSON before starting a case.
6. For live verification, use the pinned environments and run the four cells, clean reset, Box retrieval, model call and repair checks. Repeat with the dependency upgrade first and the response change first. Keep synthetic inputs and results clearly labelled.

The reviewer also ran 99 upgrade and response positions with the actual reader functions, using Pydantic 2.13.4 and its v1 compatibility module 1.10.26. All gave the combined verdict and expected dates. The plan's exact pinned versions, full app, cloud environment, connector use and interactive controls have yet to be verified in this review.

## Recorded backup

Export a finished Gate 3 live case first, then build the backup folder.

```powershell
python -m gate3.static --out backup --recording .gate3-evidence/recorded.json
```

Repeat `--recording` for up to four distinct exports. The builder verifies the choice lock and rejects files that would change under the privacy scrub. Use `--live-url` with an HTTPS address to add a link. Upload the contents of the output directory together. The same files also work under a subfolder.

The static page uses a meta Content Security Policy for its local assets, data, and disabled form actions. Browsers only accept frame-ancestor restrictions in an HTTP header. A static host can set `frame-ancestors 'none'` in its Content Security Policy header to retain the live page's embedding restriction.

[Synthetic evaluation results](eval/RESULTS.md) · [Gate 3 operator guide](gate3/README.md)

# Voice editing parser: blind test results

Sentences written by other agents; not opened by the parser author before the first run.
Scorer: `python -m tests.test_office_actions_parse` (kind, app and normalised actions; text compared exactly; compose/ask/confirm/cancel: kind and app only).

## First attempt (parser b5cf285, 15 Dec 2026 11:38 UTC, run once)

| Language | Writer | Calc | Impress | No document | Total |
|---|---|---|---|---|---|
| zh | 65/68 | 22/24 | 14/15 | 6/6 | 107/113 (94.7 %) |
| en | 73/75 | 22/25 | 16/16 | 7/7 | 118/123 (95.9 %) |

Expectations outside the catalogue (invalid): 0.

## After fixing the faults found (same sentences, so no longer blind)

zh 113/113, en 123/123. These sentences are now a regression set; a new blind set is needed for a new estimate.

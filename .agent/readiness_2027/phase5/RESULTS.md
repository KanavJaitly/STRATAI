# Phase 5: fixes and verification (2026-12-28)

Scope approved by Sven Morais on 2026-12-28 (`DECISIONS.md`). Nothing was deployed; no production data was touched.

## Fixed, each with a regression test
Backend tests: `tests/test_readiness_phase5.py`. Web app: `frontend/src/readiness.phase5.test.tsx`.

| Problem | Now |
|---|---|
| A failed sign-in check sent signed-in people to the login page | Says StratAI cannot be reached, keeps trying; an existing session is kept |
| One unexpected reply blanked the whole site | That page shows a message; the menu and other pages work |
| A refresh lost a half-filled scouting report | Kept in the browser per member and event; cleared on submit, discard and sign-out |
| Drive team page parts vanished when they failed to load | Each says what is missing, with a retry |
| (found while fixing) the last match's chance to win stood under the next match until the new one loaded | Never shown under another match |
| Coach saves always refused in production | Administrators and the strategy team can save; the account's name is recorded |
| No page said how old its results were, and open pages never updated | Age shown, warning when an event is under way and results are over 15 minutes old, new results appear by themselves (checked once a minute) |
| Pages scrolled sideways on a phone | 0 of 39 page views at 360 px (was 10) |
| Reliability read low during an event (matches ahead counted as missed) | Counts matches due so far. Stored values change at the next recompute |
| A scout rating off the form's scale was rounded into it | The row is refused and listed |
| A disqualified team's match counted as its win or loss | Counted separately; surrogate matches marked |
| The older win-chance model was labelled "Validated" although it failed its calibration test | "Roughly calibrated (qualification)", with that said |
| Alliance fit of 0 from a single measure | Absent, with the reason |
| Matches with no scheduled time silently left out; the EPA source text; "strength order"; "(preparing)" fixed to 2027 | Said on the page; reworded; follows the calendar |

## Checks
| Check | Result |
|---|---|
| Full backend suite, isolated copies, 4 lanes | 3,558 passed; 109 failed or errored, all in the baseline list of 110; 0 new. The suite does NOT exit 0 |
| Web app tests | 332 passed, 6 skipped; type check clean; lint 8 warnings (the baseline) |
| Contract lock; zero-LLM audit | Unchanged after the recorded relock; ok |
| Real browser (Chromium, local preview, production settings) | Sign-in failures (3 kinds) recover in about 10 s; `{}` replies on 16 pages; form refresh; 4 drive-page faults with retry; coach save by admin and strategy stored, not offered to drive; a new result appeared on an open page after 60 s |

## UNTESTED
The live site; real phones, Safari and Firefox; the behaviour on the hosting plan; a real event's sync feeding the age.

## Left as a list (P2, not approved)
Null character in text gives a 500; public `/docs`; no clickjacking headers; React Router advisories for features not
used; keyboard access to scrolling tables; error codes in some messages; 30 s wait when the server hangs; B robots merged
and no-shows not detectable; low contrast on struck-out draft text.

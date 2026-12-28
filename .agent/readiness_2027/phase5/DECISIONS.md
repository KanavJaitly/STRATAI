# Phase 5 decisions (2026-12-28, Sven Morais)

Sven approved Phase 5 on 2026-12-28 ("yes, start Phase 5"), as described to them: fix P1 items 2-8 and the smaller
number problems from earlier phases, with a test for each; signed-in administrators and the strategy team can save
coach strategies and observations; P2 stays a list; nothing is deployed.

## P5R-D1: coach saves are authorized by the signed-in account
- `POST /strategy/coach-strategies` and `/strategy/coach-observations` follow `HUMAN_INPUTS_WRITE_AUTH`, like the other
  human-input writes. In `session` mode (the deployment) a member with `strategy_tools` (administrators, strategy team)
  may save, with the CSRF header. The recorded author or observer is the account's name, whatever was sent.
- Token mode is unchanged.
- Contract change: both operations declare `csrf_check_failed` (403) and `not_authenticated` (401).

## Additive contract changes
- `ScheduledMatchOut` gains optional `surrogate_team_numbers` and `disqualified_team_numbers`.
- New read `GET /events/{event_key}/data-status`: when the event's data was last checked and last changed.

## Definitions changed (labels and formulas a person reads)
- Stored `reliability_score`: the denominator is matches due so far, not every scheduled match. Same value once an
  event is over. The point-in-time features the models read are unchanged.
- Synergy terms with one comparable measure are absent, not 0. No model or strategy uses synergy.

# Project status (updated 2026-12-18)

## Verified in game
- Python controls the bots over localhost HTTP, with round trips of about 11-15 ms.
- Move orders, patrol loop, fallback and reconnecting all work.
- Team batching fixed the slow `Think` on Dire: request setup is 0.24 ms at p95 for both
  teams over about 940 batches each (it was 3.6-7.2 ms).
- Observations are correct for allied and enemy heroes, lane creeps and towers. Hero
  positions and HP were checked against each hero's own report.

## Fixed, waiting for the next match to confirm
- Bots stayed in the fountain after respawning, because the shim treated the repeated
  order as already done.
- Enemies that had just entered fog were reported at (0, 0) with HP -1.

## Known limits
- The world-state launch options don't work on the normal client, so bots report their
  own observations. Those launch options can be removed.
- Bots only see 1600 units around themselves.

## Next
- Basic laning: stay with the creep wave and last-hit.

## Starting a test match
1. Run the brain: `python -m brain --policy operator --no-worldstate` (in `brain/`, venv active).
2. Lobby with Server Location = LOCAL HOST and Local Dev Script for both teams.

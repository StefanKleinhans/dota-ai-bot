# Project status (updated 2026-12-19)

## Verified in game
- Python controls the bots over localhost HTTP, with round trips of about 11-15 ms
  (p95 about 20 ms while laning).
- Move orders, patrol loop, fallback and reconnecting all work. The brain can be
  restarted in the middle of a match.
- Team batching fixed the slow `Think` on Dire: HTTP request setup is 0.5 ms at p95 for
  both teams over about 2,200 batches each (it was 3.6-7.2 ms).
- Observations are correct for allied and enemy heroes, lane creeps and towers. Unit ids
  stay the same between ticks, and the attack stats (attack point, projectile speed,
  attack interval, last hits) arrive.
- Bots return to their lane after respawning, and fogged enemies no longer show up at (0, 0).
- Basic laning: bots follow the wave, last-hit, stay out of tower range and go home when
  hurt. The first version had 81 last hits at 4:25, all nine bots together.
- Hits land within about 0.1 s of when the policy predicts.

## Laning: changed during the 2026-12-19 match
- Standing spots follow the recorded lane paths, so they're right where the side lanes turn
  (Witch Doctor got boxed in between both waves there).
- Bots walk into reach of a creep that will die soon. Dead creeps are no longer attacked.
- A bot stays near a creep its lane partner is attacking, and backs up that attack if no
  other creep is low. Before this, Wraith King never attacked in 95 s; after it he made
  13 attempts in 80 s.
- Last-hit timing was set from 118 recorded creep deaths.

These fixed specific mistakes, but the overall last-hit rate has **not** measurably improved:
24 last hits in 80 s with all changes, against 23-32 per 75-85 s before them. The windows are
short and the conditions differed, so this doesn't show a small gain or loss either way.

## Known limits
- Most missed last hits are creeps that die before our hit lands. The policy only sees
  health, so it can't tell which creep is about to be hit next.
- Bots don't respond to enemy heroes, use abilities, deny, or buy items with our own logic.
  Every death in the recordings had the human player close by shortly before.
- The world-state launch options don't work on the normal client, so bots report their
  own observations. Those launch options can be removed.
- Bots only see 1600 units around themselves.

## Next
- Report creep attack targets and incoming projectiles from the shim (needs a new match),
  and use them to time last hits.
- React to enemy heroes: back off when being hit, trade when it's favourable.

## Starting a test match
1. Run the brain: `python -m brain --policy laning --no-worldstate` (in `brain/`, venv active).
2. Lobby with Server Location = LOCAL HOST and Local Dev Script for both teams.

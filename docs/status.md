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
- Laning: bots follow the wave, last-hit, stay out of tower range and go home when hurt.
- `GetAttackTarget`, `GetLastAttackTime` and the other attack calls work on creeps.
  "Last attack time" marks the hit, not the start of the swing.
- Predicting each creep hit works: health one second ahead is off by 3.3 HP on average
  (6.9 with the old estimate from recent damage), over about 2,100 samples.
- Bots trade with heroes and back off from fights they'd lose.

## Last hits (2026-12-19, side lanes only)
Share of low-health creeps that died near a lane's bots and that those bots last-hit. Mid is
left out because Viper faces the human player there.

| version | last hits |
|---|---|
| first version (first 5 min of match 1) | 78 of 115 (68%) |
| mid-match fixes (from 7:40 in match 1) | 22 of 39 (56%) |
| creep hit prediction (1:20 to 5:15 in match 2) | 65 of 89 (73%) |

The samples are small and from different stages of a match, so treat 68% against 73% as
"probably a bit better", not as a measured gain.

## Changed at the end of match 2
- Seen working once: bots stay away while a much stronger hero is close. Before, Dragon
  Knight walked back next to Monkey King 2 s after the last hit.
- Not tried in game: hurt bots run along their lane to the tower before turning home.

## Known limits
- Bots don't spend gold: 2,500-4,200 unspent each at 7:00.
- Bots don't use abilities, deny or help each other in fights. It isn't checked whether they
  spend their skill points.
- Fight odds count only health and normal attacks, not spells or items.
- The bot that sends the team's batch has a `Think` of 2.4-2.9 ms at p95 (4.4 ms at most),
  because ticks are larger now. Watch this when adding more data.
- The world-state launch options don't work on the normal client, so bots report their
  own observations. Those launch options can be removed.
- Bots only see 1600 units around themselves.

## Next
- Buy items and spend skill points, with builds per hero.
- Use abilities.

## Starting a test match
1. Run the brain: `python -m brain --policy laning --no-worldstate` (in `brain/`, venv active).
2. Lobby with Server Location = LOCAL HOST and Local Dev Script for both teams.

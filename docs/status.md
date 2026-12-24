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

- Items and skills (match 3, a Turbo lobby): bots follow their skill builds, buy and combine
  items, and use the courier for deliveries and the secret shop. At about 13:45 Wraith King had
  Radiance and Sven had Harpoon.
- The brain can be updated mid-match without bots losing track of their items.

## Items and skills: what the live match taught us
- A courier travelling to or waiting at the secret shop reports a state our constants don't
  cover. Use its distance to the shop instead.
- The game hands out `special_bonus_attributes` by itself and refuses to have it learned.
- Buying Aghanim's Shard works, but `HasModifier("modifier_item_aghanims_shard")` stays false.
  A second purchase is refused with code 114 and costs nothing. The game files mention a
  "wait for upgrade selected" state, so the shard may need a choice that bots can't make.
  **Open:** the shim now reports that state as `shard_wait`; check it in the next match.
- Not seen yet: selling outgrown items (no bot's bags were full).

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

## Abilities and active items (match 4, 2026-12-24, Turbo)
- Bots cast all through the match: 32 different spells and items, about 470 casts, no errors.
  Stuns, nukes, Warcry and God's Strength, Frost Shield, Chain Frost, Blink, Glimmer Cape,
  Mask of Madness, Magic Wand and teleports were all seen.
- Every ability is sorted by purpose from the game data (`brain/spells.py`); 112 of 128 heroes
  have at least one the bots can use. Toggles, most channelled spells and the ones listed as
  SKIP need their own logic.
- The faster JSON encoder brought the batch sender's `Think` from 3.4-3.9 ms down to 0.2-2 ms
  at p95 (3.7 ms at most).
- Fixed during the match: Juggernaut stood still while spinning; Viper never stepped in to
  hit a Clinkz it out-traded; bots teleported home instead of using a Healing Salve, and drank
  one next to an invisible hero; teleports got cancelled by the next order.
- Open: Witch Doctor had already spent his stun when ganked; supports should keep one for
  defence. Death Ward is only used in fights the bot expects to win. Healing Salves are often
  out of stock, so Tangos or Clarity may be needed as a backup.

## Known limits
- Bots don't deny, leave their lane to help others, or buy wards and healing items.
- Builds are Valve's own bot builds, which exist for 39 of 128 heroes. Others get a simple
  build by role. `npc_popular_items.txt` in the game files is years out of date; don't use it.
- Fight odds count only health and normal attacks, not spells or items.
- The bot that sends the team's batch has a `Think` of 3.4-3.9 ms at p95 (7.3 ms at most),
  up from 2.4-2.9 ms, because ticks keep growing. Needs trimming before much more is added.
- The world-state launch options don't work on the normal client, so bots report their
  own observations. Those launch options can be removed.
- Bots only see 1600 units around themselves.

## Next
- Test and tune abilities in game.
- What to do after laning: group up, push, defend.
- Builds and drafting from current match data.

## After a Dota update
`python scripts/extract_game_data.py` (in `brain/`) rereads items, recipes, abilities and
builds from the installed game. Then run the tests, which play every build through a fake shop.

## Starting a test match
1. Run the brain: `python -m brain --policy laning --no-worldstate` (in `brain/`, venv active).
2. Lobby with Server Location = LOCAL HOST and Local Dev Script for both teams.

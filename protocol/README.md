# Shim ⇄ Brain protocol (v1: team batches)

The in-game shim (Lua, compiled from `shim/src`) talks to the Python brain over
HTTP on localhost. Dota's bot API only allows `CreateHTTPRequest` to localhost,
addressed as `":<port>/<path>"`.

## Why batches

Live tests showed that creating an HTTP request blocks for ~3.6 ms for each request
the engine is still handling. With one request per bot, Dire's bots (whose scripts run
after Radiant's each frame) regularly hit 4–7 ms `Think` times. So each team now sends
**one request per 150 ms**, and Dire is offset by half an interval (75 ms), so the
teams' requests never overlap.

## Request: `POST /team_tick` (shim → brain)

```json
{ "team": 2, "enc_ms": 0.2, "http_ms": 0.1, "bots": [ <bot snapshot>, ... ] }
```

`enc_ms` / `http_ms`: time the previous batch took to encode and to set up the request.

Each bot snapshot:

| field | type | meaning |
|---|---|---|
| `pid` | int | player id of the bot |
| `team` | int | 2 = Radiant, 3 = Dire (the batch-level `team` is used if missing) |
| `hero` | string | unit name, e.g. `npc_dota_hero_sniper` |
| `dota_time` | number | game clock (negative before the horn) |
| `x`, `y`, `z` | number | hero location |
| `alive` | bool | |
| `hp`, `hp_max`, `mana`, `mana_max` | number | |
| `rtt_ms` | number | round-trip time of the team's previous request |
| `executed` | string | token of the last command this bot executed |
| `fallback` | bool | true while the bot runs its offline fallback |
| `obs` | object | what the bot sees (below) |
| `eco` | object | abilities, items and courier (below); only in every fourth snapshot |
| `inst`, `inst_res` | string | token of the last immediate action, and `ok` or why it failed |
| `think_ms_max`, `think_ms_avg` | number | `Think` duration since the previous snapshot (`RealTime()`) |
| `snap_ms` | number | time the previous snapshot took to build |

`obs` (short keys to keep ticks small):

| key | content |
|---|---|
| `self` | `{lvl, gold, range, dmg, ms}`: level, gold, attack range, attack damage, move speed. Optional: `{ap, ps, spa, lh}`: attack point (s), projectile speed, seconds per attack, last hits; `id`: the bot's own unit id; `{byHero, byCreep, byTower}`: damaged by these in the last second; `st`: own status (see below); `casting`: busy with an ability; `ready`: what can be cast now, as `[{n: name, l: level}]` |
| `eh` / `ah` | enemy / allied heroes within 1600 (allies exclude the bot itself) |
| `ec` / `ac` | enemy / allied lane creeps within 1600 |
| `et` / `at` | enemy / allied towers within 1600 |

Units also carry attack details, each left out if the game doesn't provide it:

| key | content |
|---|---|
| `tgt` | id of the unit it's attacking |
| `dmg`, `ap`, `spa`, `ps` | attack damage, attack point (s), seconds per attack, projectile speed |
| `la` | seconds since its last attack (`GameTime()` minus `GetLastAttackTime()`) |
| `st` | heroes: letters for `s` stunned or hexed, `r` rooted, `x` silenced, `m` spell immune, `i` invulnerable, `c` channelling |
| `inc` | creeps: attack projectiles heading for it, as `[{d: distance, by: shooter id}]` |
| `range` | heroes: attack range |

Each unit is `{id, n, x, y, hp, hpm}` (`id` is handed out by the shim, per team), and heroes also carry `pid`. An empty list (including
`bots`) may arrive as `[]` or `{}`, because empty Lua tables are ambiguous.

`eco`: `pts` unspent skill points; `ab` abilities and talents as `[{n: name, l: level, up: can be
upgraded, req: hero level needed}]`; `it` items as `[{s: slot, n: name}]` (0-5 main, 6-8 backpack,
9-14 stash, 15 teleport scroll, 16 neutral); `shard` has Aghanim's Shard; `home` distance to the
fountain; `cour` the bot's courier: `{st: state, secret: distance to the secret shop, it: items}`.

## Response (brain → shim)

`text/plain`, one line per bot: `<pid> <token> <kind> [args...]`

| kind | args | effect |
|---|---|---|
| `noop` | – | do nothing |
| `stop` | – | `Action_ClearActions(true)` |
| `move` | `<x> <y>` | `Action_MoveToLocation(Vector(x, y, 0))` |
| `cast` | `<name> none`, `<name> unit <unit id>` or `<name> point <x> <y>` | use an ability, or an item in a main slot; ignored if it can't be cast right now |
| `attack` | `<unit id>` | `Action_AttackUnit(unit, true)`: one attack; ignored if the unit is gone |

A bot can also get one **immediate action** per reply, on its own line. It runs next to the main
command without interrupting it: `<pid> <token> do <verb> <args>`.

| verb | args | effect |
|---|---|---|
| `level` | `<ability>` | spend a skill point |
| `buy` / `cbuy` | `<item>` | buy as the hero / as the courier (at the secret shop) |
| `courier` | `deliver`, `transfer`, `secret` or `return` | fetch from the stash and deliver / deliver what it carries / go to the secret shop / go home |
| `sell` | `<slot>` | sell the item in a slot |
| `swap` | `<slot> <slot>` | swap two items |

Immediate actions have their own tokens. The brain repeats one until `inst` shows it ran.

`token` is opaque (`<bootId>:<seq>`). A bot only executes a command when its token
differs from the last one it executed. The brain repeats each bot's current command
on every tick, so lost replies are harmless and nothing gets spammed. The shim skips
lines it can't parse.

## Other endpoints

- `POST /tick`: a single snapshot, answered with one line without the pid (v0, kept for tools).
- `POST /command`: operator commands (see `brain/scripts/send_command.py`).
- `GET /state`: per-team and per-bot stats. `GET /bots/{pid}`: a bot's full last snapshot.

`command_fixtures.json` holds shared test vectors used by both the TS and Python test
suites. Change both implementations together.

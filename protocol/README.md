# Shim ⇄ Brain protocol (v0)

The in-game shim (Lua, compiled from `shim/src`) talks to the Python brain over
HTTP on localhost. Dota's bot API only allows `CreateHTTPRequest` to localhost,
addressed as `":<port>/<path>"`.

## Request: `POST /tick` (shim → brain)

Sent by each bot about every 0.15 s of real time, with at most one request in flight per bot.
Body is JSON:

| field | type | meaning |
|---|---|---|
| `pid` | int | player id of the bot |
| `team` | int | 2 = Radiant, 3 = Dire |
| `hero` | string | unit name, e.g. `npc_dota_hero_sniper` |
| `dota_time` | number | game clock (negative before the horn) |
| `x`, `y`, `z` | number | hero location |
| `alive` | bool | |
| `hp`, `hp_max`, `mana`, `mana_max` | number | |
| `rtt_ms` | number | round-trip time of the previous request, measured by the shim |
| `executed` | string | token of the last command the shim executed |
| `fallback` | bool | true while the shim runs its offline fallback |
| `obs` | object | what the bot sees (below) |
| `think_ms_max`, `think_ms_avg` | number | `Think` duration since the previous tick, measured with `RealTime()` |
| `send_ms` | number | time spent building and sending the previous tick |

`obs` (short keys to keep ticks small):

| key | content |
|---|---|
| `self` | `{lvl, gold, range, dmg, ms}`: level, gold, attack range, attack damage, move speed |
| `eh` / `ah` | enemy / allied heroes within 1600 (allies exclude the bot itself) |
| `ec` / `ac` | enemy / allied lane creeps within 1600 |
| `et` / `at` | enemy / allied towers within 1600 |

Each unit is `{n, x, y, hp, hpm}`, and heroes also carry `pid`. An empty list may arrive as
`[]` or `{}` (empty Lua tables are ambiguous). Debug view: `GET /bots/{pid}`.

## Response (brain → shim)

`text/plain`, a single line: `<token> <kind> [args...]`

| kind | args | effect |
|---|---|---|
| `noop` | – | do nothing |
| `stop` | – | `Action_ClearActions(true)` |
| `move` | `<x> <y>` | `Action_MoveToLocation(Vector(x, y, 0))` |

`token` is opaque (`<bootId>:<seq>`). The shim only executes a command when its
token differs from the last executed one. The brain repeats the current command on
every tick, so lost replies are harmless and nothing gets spammed.

`command_fixtures.json` holds shared test vectors used by both the TS and Python test
suites. Change both implementations together.

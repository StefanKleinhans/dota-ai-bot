# Phase 0 runbook: prove each link

Goal: Python moves a bot hero to a point, using live state from the game.
Everything here is light: the brain idles at near 0% CPU, and the game runs at normal speed.

Commands assume PowerShell, run from the repo root.

## 1. Setup (one time, no Dota needed)

```powershell
# Shim (TypeScript -> Lua)
cd shim
npm install
npm test             # protocol + JSON unit tests
npm run build        # -> shim/dist/shim_core.lua
cd ..

# Brain (Python)
cd brain
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev,proto]"
pytest               # unit tests, a few seconds
python scripts/fetch_protos.py   # Valve world-state .proto files -> ../proto
python scripts/gen_proto.py      # -> src/brain/_proto
python scripts/smoke_test.py     # brain end to end against a fake Dota, about 3 s
cd ..
```

## 2. Deploy the shim

```powershell
cd shim
npm run deploy:dry   # shows what would be copied where
npm run deploy
```

If Dota is in another Steam library, set the path first:
`$env:DOTA_DIR = "D:\SteamLibrary\steamapps\common\dota 2 beta"`.
The script refuses to overwrite a `bots` folder it didn't create. `npm run undeploy` removes it again.

## 3. Launch options (only for test sessions)

Steam → Dota 2 → Properties → Launch options:

```
-console -botworldstatesocket_threaded -botworldstatetosocket_radiant 12120 -botworldstatetosocket_dire 12121 -botworldstatetosocket_frames 10
```

The world-state flags come from Valve's tooling and the dotaservice project. Part of this
spike is checking that they still work on the current client.
Remove them again before normal or ranked play.

## 4. Run

1. Start the brain (leave it running):
   ```powershell
   cd brain; .venv\Scripts\Activate.ps1
   python -m brain --policy operator --record-dir ..\recordings
   ```
2. In Dota: **Play Dota → Custom Lobbies → Create**, then **Edit**:
   - Server location: **Local Host**. A region such as South Africa runs on Valve's servers, which
     silently ignore local scripts and use the default bots.
   - Radiant bots and Dire bots: **Local Dev Script**
   - Fill empty slots with bots, enable cheats
   - Start, and join as a player or spectator.
3. Open the console (`` ` `` key).

## 5. Checks: please report what you see for each

| # | Check | How | Expected |
|---|---|---|---|
| A | Shim loads | Dota console | `[shim] pid=… ok=…` lines every 10 s, with no Lua errors |
| B | HTTP works | brain log, `python scripts/send_command.py state` | `bot pid=… connected`; `rtt_ms_p50` filled in |
| C | Brain controls a hero | `python scripts/send_command.py move all -6000 -5500` (Radiant base) | Radiant heroes walk there (Dire heroes walk across the map) |
| D | World state | `state` output → `worldstate` | `connected: true`, `frames` rising, `dota_time` set |
| E | Fallback | stop the brain (Ctrl+C) | console: `brain unreachable, using fallback`; hurt heroes walk home |
| F | Recovery | start the brain again | console: `brain reachable again` |
| G | Closed loop | restart with `--policy patrol` | every bot walks back and forth near its fountain |

Exit criterion for the phase: **C + G pass**. D is needed before Phase 1 starts.

## If something fails

- **A fails, Lua error mentioning `shim_core`**: copy the console error. It's likely a `require` path issue or a TSTL output detail.
- **A passes but `CreateHTTPRequest is not available`**: the bot VM doesn't expose HTTP. Plan B is a file-based action channel (the brain writes a Lua file that the shim reloads).
- **`ok=0 err=…` climbing**: the brain isn't reachable. Check whether Dota resolves localhost to IPv6 (the brain binds both 127.0.0.1 and ::1 by default) and whether a firewall prompt appeared.
- **D never connects**: the world-state flags may have changed. The shim's HTTP ticks are enough for Phase 1 to start, so this isn't a blocker.
- Bots standing still with `noop` is expected. In Phase 0 they only move when told to.

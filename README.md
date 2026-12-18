# dota-lobby-ai-bot

Dota 2 bots for local lobbies, driven by a Python "brain". The in-game Lua is a thin
shim written in TypeScript (compiled with TypeScriptToLua).

```
Dota client ── worldstate protobuf (TCP 12120/12121) ──▶ brain (Python)
     ▲                                                     │
     └──── bot shim (Lua) ◀── HTTP localhost:8765 ─────────┘
```

| Folder | What |
|---|---|
| `shim/` | TS bot shim → `dist/shim_core.lua`, plus hand-written Lua entry stubs in `shim/lua/` |
| `brain/` | Python brain: HTTP server for the shim, world-state client, policies |
| `protocol/` | Shim ⇄ brain wire format and shared test fixtures |
| `proto/` | Valve `.proto` files (fetched by `brain/scripts/fetch_protos.py`) |
| `docs/` | Runbooks |

Current phase: **0 (spike)**. See [docs/phase0-runbook.md](docs/phase0-runbook.md).

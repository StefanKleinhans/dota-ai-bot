"""Ticks from the shim and simple round-trip statistics."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .observation import Observation


@dataclass(frozen=True, slots=True)
class Tick:
    pid: int
    team: int
    hero: str
    dota_time: float
    x: float
    y: float
    z: float
    alive: bool
    hp: float
    hp_max: float
    mana: float
    mana_max: float
    rtt_ms: float
    executed: str
    fallback: bool
    obs: Observation = field(default_factory=Observation)
    think_ms_max: float = 0.0
    think_ms_avg: float = 0.0
    send_ms: float = 0.0
    send_obs_ms: float = 0.0
    send_enc_ms: float = 0.0
    send_http_ms: float = 0.0

    @classmethod
    def from_json(cls, d: Any) -> Tick:
        if not isinstance(d, dict):
            raise ValueError("tick must be a JSON object")
        try:
            return cls(
                pid=_int(d["pid"]),
                team=_int(d["team"]),
                hero=str(d.get("hero", "")),
                dota_time=float(d.get("dota_time", 0.0)),
                x=float(d["x"]),
                y=float(d["y"]),
                z=float(d.get("z", 0.0)),
                alive=bool(d.get("alive", True)),
                hp=float(d.get("hp", 0.0)),
                hp_max=float(d.get("hp_max", 0.0)),
                mana=float(d.get("mana", 0.0)),
                mana_max=float(d.get("mana_max", 0.0)),
                rtt_ms=float(d.get("rtt_ms", 0.0)),
                executed=str(d.get("executed", "")),
                fallback=bool(d.get("fallback", False)),
                obs=Observation.from_json(d.get("obs")),
                think_ms_max=float(d.get("think_ms_max", 0.0)),
                think_ms_avg=float(d.get("think_ms_avg", 0.0)),
                send_ms=float(d.get("send_ms", 0.0)),
                send_obs_ms=float(d.get("send_obs_ms", 0.0)),
                send_enc_ms=float(d.get("send_enc_ms", 0.0)),
                send_http_ms=float(d.get("send_http_ms", 0.0)),
            )
        except KeyError as e:
            raise ValueError(f"tick missing field {e}") from None
        except (TypeError, ValueError) as e:
            raise ValueError(f"bad tick field: {e}") from None


def _int(v: Any) -> int:
    # Lua sends integers as whole floats (e.g. 3 or 3.0), so reject anything fractional.
    f = float(v)
    if not f.is_integer():
        raise ValueError(f"expected integer, got {v!r}")
    return int(f)


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, round(q * (len(sorted_vals) - 1))))
    return sorted_vals[idx]


class Telemetry:
    def __init__(self, window: int = 256) -> None:
        self._last: dict[int, tuple[float, Tick]] = {}
        self._rtts: dict[int, deque[float]] = {}
        self._think_max: dict[int, deque[float]] = {}
        self._send: dict[int, deque[float]] = {}
        self._send_obs: dict[int, deque[float]] = {}
        self._send_enc: dict[int, deque[float]] = {}
        self._send_http: dict[int, deque[float]] = {}
        self._counts: dict[int, int] = {}
        self._window = window

    def _push(self, store: dict[int, deque[float]], pid: int, value: float) -> None:
        store.setdefault(pid, deque(maxlen=self._window)).append(value)

    def record(self, tick: Tick) -> None:
        self._last[tick.pid] = (time.monotonic(), tick)
        self._counts[tick.pid] = self._counts.get(tick.pid, 0) + 1
        if tick.rtt_ms > 0:
            self._push(self._rtts, tick.pid, tick.rtt_ms)
        self._push(self._think_max, tick.pid, tick.think_ms_max)
        self._push(self._send, tick.pid, tick.send_ms)
        self._push(self._send_obs, tick.pid, tick.send_obs_ms)
        self._push(self._send_enc, tick.pid, tick.send_enc_ms)
        self._push(self._send_http, tick.pid, tick.send_http_ms)

    def known_pids(self) -> list[int]:
        return sorted(self._last)

    def last_tick(self, pid: int) -> Tick | None:
        entry = self._last.get(pid)
        return entry[1] if entry else None

    def summary(self) -> dict[str, Any]:
        now = time.monotonic()
        out: dict[str, Any] = {}
        for pid, (received, tick) in sorted(self._last.items()):
            rtts = sorted(self._rtts.get(pid, ()))
            think = sorted(self._think_max.get(pid, ()))
            send = sorted(self._send.get(pid, ()))
            out[str(pid)] = {
                "age_s": round(now - received, 2),
                "ticks": self._counts.get(pid, 0),
                "rtt_ms_p50": round(_percentile(rtts, 0.5), 1),
                "rtt_ms_p95": round(_percentile(rtts, 0.95), 1),
                "think_ms_max_p50": round(_percentile(think, 0.5), 2),
                "think_ms_max_p95": round(_percentile(think, 0.95), 2),
                "send_ms_p95": round(_percentile(send, 0.95), 2),
                "send_p95_breakdown_ms": {
                    "obs": round(_percentile(sorted(self._send_obs.get(pid, ())), 0.95), 2),
                    "enc": round(_percentile(sorted(self._send_enc.get(pid, ())), 0.95), 2),
                    "http": round(_percentile(sorted(self._send_http.get(pid, ())), 0.95), 2),
                },
                "last": {
                    "hero": tick.hero,
                    "dota_time": round(tick.dota_time, 1),
                    "x": round(tick.x),
                    "y": round(tick.y),
                    "alive": tick.alive,
                    "hp": tick.hp,
                    "hp_max": tick.hp_max,
                    "executed": tick.executed,
                    "fallback": tick.fallback,
                    "level": tick.obs.me.level,
                    "gold": tick.obs.me.gold,
                    "sees": tick.obs.counts(),
                },
            }
        return out

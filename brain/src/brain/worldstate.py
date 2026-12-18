"""Client for Dota's bot world-state socket.

With the launch options in docs/phase0-runbook.md, Dota listens on one TCP port per
team and streams length-prefixed protobuf messages (CMsgBotWorldState): a 4-byte
little-endian unsigned length, then the payload. We connect as the client.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import struct
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

HEADER = struct.Struct("<I")
MAX_FRAME_BYTES = 16 * 1024 * 1024
PROTO_DIR = Path(__file__).parent / "_proto"
PROTO_MODULE = "dota_gcmessages_common_bot_script_pb2"

Decoder = Callable[[bytes], Any]


class FrameError(Exception):
    pass


async def read_frame(reader: asyncio.StreamReader) -> bytes:
    header = await reader.readexactly(HEADER.size)
    (size,) = HEADER.unpack(header)
    if size > MAX_FRAME_BYTES:
        raise FrameError(f"frame of {size} bytes exceeds limit; stream out of sync?")
    return await reader.readexactly(size)


def load_decoder() -> Decoder | None:
    """Return a CMsgBotWorldState decoder, or None if protos haven't been generated."""
    if not (PROTO_DIR / f"{PROTO_MODULE}.py").exists():
        log.warning("world-state protos not generated (see scripts/gen_proto.py); counting raw frames only")
        return None
    # Generated modules import each other by top-level name, so their folder must be on sys.path.
    if str(PROTO_DIR) not in sys.path:
        sys.path.insert(0, str(PROTO_DIR))
    try:
        mod = importlib.import_module(PROTO_MODULE)
    except Exception:
        log.exception("failed to import generated world-state protos")
        return None
    cls = mod.CMsgBotWorldState

    def decode(data: bytes) -> Any:
        msg = cls()
        msg.ParseFromString(data)
        return msg

    return decode


class WorldStateClient:
    def __init__(
        self,
        team: int,
        port: int,
        host: str = "127.0.0.1",
        decoder: Decoder | None = None,
        record_dir: Path | None = None,
    ) -> None:
        self.team = team
        self.port = port
        self.host = host
        self.decoder = decoder
        self.record_dir = record_dir
        self.connected = False
        self.frames = 0
        self.decode_errors = 0
        self.bytes_total = 0
        self.latest: Any = None
        self._frame_times: list[float] = []

    async def run(self) -> None:
        """Connect, read frames, and reconnect with backoff. Runs until cancelled."""
        backoff = 1.0
        warned = False
        while True:
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), timeout=3)
            except (OSError, TimeoutError):
                if not warned:
                    log.info("world-state team=%d: nothing on %s:%d yet, will keep retrying", self.team, self.host, self.port)
                    warned = True
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 10.0)
                continue

            log.info("world-state team=%d: connected to %s:%d", self.team, self.host, self.port)
            self.connected, backoff, warned = True, 1.0, False
            rec = self._open_recording()
            try:
                while True:
                    frame = await read_frame(reader)
                    self._on_frame(frame)
                    if rec is not None:
                        rec.write(HEADER.pack(len(frame)) + frame)
            except (asyncio.IncompleteReadError, ConnectionError, FrameError) as e:
                log.info("world-state team=%d: disconnected (%s)", self.team, type(e).__name__)
            finally:
                self.connected = False
                if rec is not None:
                    rec.close()
                writer.close()

    def _open_recording(self):  # noqa: ANN202 - returns a binary file handle
        if self.record_dir is None:
            return None
        self.record_dir.mkdir(parents=True, exist_ok=True)
        path = self.record_dir / f"worldstate_team{self.team}_{int(time.time())}.bin"
        log.info("world-state team=%d: recording to %s", self.team, path)
        return path.open("ab")

    def _on_frame(self, frame: bytes) -> None:
        self.frames += 1
        self.bytes_total += len(frame)
        now = time.monotonic()
        self._frame_times = [t for t in self._frame_times if now - t < 5.0]
        self._frame_times.append(now)
        if self.decoder is None:
            return
        try:
            self.latest = self.decoder(frame)
        except Exception:
            self.decode_errors += 1
            if self.decode_errors in (1, 10, 100):
                log.warning("world-state team=%d: decode errors so far: %d", self.team, self.decode_errors)

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "team": self.team,
            "port": self.port,
            "connected": self.connected,
            "frames": self.frames,
            "frames_per_s": round(len(self._frame_times) / 5.0, 1),
            "bytes_total": self.bytes_total,
            "decoder": self.decoder is not None,
            "decode_errors": self.decode_errors,
        }
        m = self.latest
        if m is not None:
            out["dota_time"] = getattr(m, "dota_time", None)
            out["game_time"] = getattr(m, "game_time", None)
            out["units"] = len(getattr(m, "units", ()))
            out["players"] = len(getattr(m, "players", ()))
        return out

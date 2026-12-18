import asyncio
import struct

import pytest

from brain.worldstate import MAX_FRAME_BYTES, FrameError, WorldStateClient, read_frame


def reader_with(data: bytes) -> asyncio.StreamReader:
    r = asyncio.StreamReader()
    r.feed_data(data)
    r.feed_eof()
    return r


async def test_reads_consecutive_frames():
    r = reader_with(struct.pack("<I", 3) + b"abc" + struct.pack("<I", 0) + struct.pack("<I", 2) + b"xy")
    assert await read_frame(r) == b"abc"
    assert await read_frame(r) == b""
    assert await read_frame(r) == b"xy"


async def test_truncated_frame_raises():
    with pytest.raises(asyncio.IncompleteReadError):
        await read_frame(reader_with(struct.pack("<I", 10) + b"abc"))


async def test_oversized_frame_raises():
    with pytest.raises(FrameError):
        await read_frame(reader_with(struct.pack("<I", MAX_FRAME_BYTES + 1)))


def test_client_counts_frames_and_decode_errors():
    def decoder(data: bytes):
        if data == b"bad":
            raise ValueError("boom")
        return type("Msg", (), {"dota_time": 12.5, "units": [1, 2], "players": [1]})()

    c = WorldStateClient(team=2, port=0, decoder=decoder)
    c._on_frame(b"ok")
    c._on_frame(b"bad")
    s = c.summary()
    assert s["frames"] == 2 and s["decode_errors"] == 1
    assert s["dota_time"] == 12.5 and s["units"] == 2

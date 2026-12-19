import json
from pathlib import Path

import pytest

from brain.commands import Command, CommandBook, Kind

FIXTURES = json.loads(
    (Path(__file__).resolve().parents[2] / "protocol" / "command_fixtures.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("f", FIXTURES["valid"], ids=lambda f: f["body"])
def test_encode_matches_shared_fixtures(f):
    cmd = Command.from_json(f)
    assert cmd.encode(f["token"]) == f["body"]


@pytest.mark.parametrize(
    "x,y", [(float("nan"), 0), (0, float("inf")), (10_000, 0), (None, 1)]
)
def test_move_rejects_bad_coordinates(x, y):
    with pytest.raises(ValueError):
        Command(Kind.MOVE, x, y)


def test_noop_rejects_coordinates():
    with pytest.raises(ValueError):
        Command(Kind.NOOP, 1.0, 2.0)


def test_from_json():
    assert Command.from_json({"kind": "move", "x": "1", "y": 2}) == Command.move(1, 2)
    assert Command.from_json({"kind": "stop"}) == Command.stop()
    with pytest.raises(ValueError):
        Command.from_json({"kind": "fly"})
    with pytest.raises(ValueError):
        Command.from_json({"kind": "move", "x": 1})


def test_book_tokens_are_fresh_and_default_is_noop():
    book = CommandBook(boot_id="abc")
    default = book.get(5)
    assert default.token == "abc:0" and default.command == Command.noop()

    t1 = book.set(5, Command.move(1, 2))
    t2 = book.set(5, Command.move(1, 2))
    assert t1 != t2
    assert book.get(5).token == t2 and book.get(5).source == "operator"

    book.release(5)
    assert book.get(5).token == "abc:0"


@pytest.mark.parametrize("f", FIXTURES["team"], ids=lambda f: f["body"][:20])
def test_team_reply_matches_shared_fixtures(f):
    lines = []
    for c in f["commands"]:
        cmd = Command.move(c["x"], c["y"]) if c["kind"] == "move" else Command(Kind(c["kind"]))
        lines.append(f"{c['pid']} {cmd.encode(c['token'])}")
    assert "\n".join(lines) == f["body"]


def test_attack_needs_exactly_a_target():
    assert Command.from_json({"kind": "attack", "target": 7}) == Command.attack(7)
    for bad in ({"kind": "attack"}, {"kind": "attack", "target": "7"}, {"kind": "attack", "target": True}):
        with pytest.raises(ValueError):
            Command.from_json(bad)
    with pytest.raises(ValueError):
        Command(Kind.STOP, target=7)

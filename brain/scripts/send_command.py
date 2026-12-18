"""Send an operator command to the running brain (stdlib only).

Examples:
  python scripts/send_command.py move 0 -6000 -5500      # move pid 0
  python scripts/send_command.py move all -6000 -5500    # every connected bot
  python scripts/send_command.py stop 0
  python scripts/send_command.py release all             # hand control back to the policy
  python scripts/send_command.py state                   # print /state
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


def _pid(raw: str) -> int | str:
    return raw if raw == "all" else int(raw)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:8765")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("move")
    m.add_argument("pid", type=_pid)
    m.add_argument("x", type=float)
    m.add_argument("y", type=float)
    for name in ("stop", "noop", "release"):
        sub.add_parser(name).add_argument("pid", type=_pid)
    sub.add_parser("state")
    args = p.parse_args()

    try:
        if args.cmd == "state":
            with urllib.request.urlopen(f"{args.url}/state", timeout=3) as r:
                print(json.dumps(json.load(r), indent=2))
            return 0

        body: dict[str, object] = {"pid": args.pid, "kind": args.cmd}
        if args.cmd == "move":
            body |= {"x": args.x, "y": args.y}
        req = urllib.request.Request(
            f"{args.url}/command",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as r:
            print(r.read().decode())
        return 0
    except urllib.error.HTTPError as e:
        print(f"error {e.code}: {e.read().decode()}", file=sys.stderr)
    except urllib.error.URLError as e:
        print(f"brain not reachable at {args.url}: {e.reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

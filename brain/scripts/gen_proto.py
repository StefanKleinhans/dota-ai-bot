"""Generate Python modules from <repo>/proto/*.proto into brain/src/brain/_proto/.

Needs the optional dependency:  pip install -e ".[proto]"

  python scripts/gen_proto.py
"""

from __future__ import annotations

import sys
from importlib import resources
from pathlib import Path

from grpc_tools import protoc

REPO = Path(__file__).resolve().parents[2]
PROTO_DIR = REPO / "proto"
OUT = REPO / "brain" / "src" / "brain" / "_proto"


def main() -> int:
    files = sorted(p.name for p in PROTO_DIR.glob("*.proto"))
    if not files:
        print(f"no .proto files in {PROTO_DIR}; run scripts/fetch_protos.py first", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    well_known = str(resources.files("grpc_tools") / "_proto")
    rc = protoc.main(["protoc", f"-I{PROTO_DIR}", f"-I{well_known}", f"--python_out={OUT}", *files])
    if rc != 0:
        print(f"protoc failed with exit code {rc}", file=sys.stderr)
        return rc
    print(f"generated {len(files)} module(s) into {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

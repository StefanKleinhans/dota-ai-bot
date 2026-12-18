"""Download Valve's bot world-state .proto (plus its imports) into <repo>/proto/.

Source: SteamDatabase/GameTracking-Dota2, which tracks Dota's protobufs on every update.
Run it again after a Dota patch.

  python scripts/fetch_protos.py
"""

from __future__ import annotations

import re
import sys
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/SteamDatabase/GameTracking-Dota2/master/Protobufs/"
ROOT = "dota_gcmessages_common_bot_script.proto"
OUT = Path(__file__).resolve().parents[2] / "proto"
IMPORT_RE = re.compile(r'^\s*import\s+(?:public\s+)?"([^"]+)"\s*;', re.MULTILINE)


BUILTIN_FIELD_OPTS = {"default", "packed", "deprecated", "json_name", "lazy", "jstype", "ctype", "retention", "targets"}
BUILTIN_FILE_OPTS = {
    "java_package", "java_outer_classname", "java_multiple_files", "optimize_for", "go_package",
    "cc_enable_arenas", "cc_generic_services", "py_generic_services", "objc_class_prefix",
    "csharp_namespace", "deprecated", "allow_alias",
}
FIELD_OPTS_RE = re.compile(r"\s*\[([^\[\]]*)\]")
FILE_OPT_RE = re.compile(r"^\s*option\s+([A-Za-z_]\w*)\s*=.*?;[ \t]*\r?\n", re.MULTILINE)


def sanitize(text: str) -> str:
    """Remove Valve's unparenthesized custom options (e.g. `boxed_type = "HeroID_t"`,
    `option additional_includes = ...`). Valve's own protoc accepts them; standard protoc
    doesn't. They only affect Valve's C++ codegen, not the wire format."""

    def clean_field_opts(m: re.Match[str]) -> str:
        kept = [
            p.strip()
            for p in m.group(1).split(",")
            if p.strip().startswith("(") or p.split("=")[0].strip() in BUILTIN_FIELD_OPTS
        ]
        return f" [{', '.join(kept)}]" if kept else ""

    text = FILE_OPT_RE.sub(lambda m: m.group(0) if m.group(1) in BUILTIN_FILE_OPTS else "", text)
    return FIELD_OPTS_RE.sub(clean_field_opts, text)


def fetch(name: str) -> str:
    with urllib.request.urlopen(BASE + name, timeout=20) as r:
        return sanitize(r.read().decode("utf-8"))


def main() -> int:
    OUT.mkdir(exist_ok=True)
    todo, seen = [ROOT], set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        print(f"fetch {name}")
        text = fetch(name)
        (OUT / name).write_text(text, encoding="utf-8")
        # google/protobuf/* ships with grpcio-tools, so don't download it.
        todo += [i for i in IMPORT_RE.findall(text) if not i.startswith("google/")]
    print(f"saved {len(seen)} file(s) to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

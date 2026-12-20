"""dudecmd-import <channel folder>: write the merged action index as JSON."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from dudecmd.importer.channel import ImportError_, import_channel
from dudecmd.importer.display import badge


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="dudecmd-import",
        description="Read Star Citizen actions and binds from a channel folder.",
    )
    ap.add_argument("channel", type=Path, help=r"e.g. C:\...\StarCitizen\LIVE")
    ap.add_argument("-o", "--output", type=Path, help="write JSON here (default: stdout)")
    ap.add_argument("--cache", type=Path, help="cache folder (default: %%APPDATA%%)")
    ap.add_argument("--all", action="store_true", help="include actions hidden from the menu")
    ap.add_argument("--summary", action="store_true", help="print a readable summary instead")
    args = ap.parse_args(argv)

    try:
        index = import_channel(args.channel, cache_root=args.cache, include_hidden=args.all)
    except ImportError_ as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for w in index.warnings:
        print(f"warning: {w}", file=sys.stderr)

    if args.summary:
        counts = Counter(a.status for a in index.actions)
        print(f"Channel {index.channel} · language {index.language}")
        print(f"{len(index.actions)} actions: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
        last = None
        for a in index.actions:
            if a.category != last:
                print(f"\n== {a.category_group} / {a.category}")
                last = a.category
            binds = "  ".join(badge(b, index.devices) for b in a.binds) or "—"
            flags = " [toggle]" if a.is_toggle else ""
            print(f"  {a.label:<44} {a.status:<14} {binds}{flags}")
        return 0

    text = json.dumps(index.to_json(), indent=1, ensure_ascii=False)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"Wrote {len(index.actions)} actions to {args.output}", file=sys.stderr)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

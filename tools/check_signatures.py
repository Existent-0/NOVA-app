"""After a game patch: are the mining scan signatures in dudecmd/ocr/signatures.py still
the game's?

    python tools/check_signatures.py                  # the game folder from your settings
    python tools/check_signatures.py "D:/Games/StarCitizen/LIVE"

Each one rock signature is stored in the game's data (Game2.dcb inside Data.p4k) as a
number. This looks for every value in the table. A value that's missing has probably
changed: look it up again and update the table.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    from dudecmd.importer.channel import P4K_NAME
    from dudecmd.importer.p4k import P4kArchive
    from dudecmd.ocr.signatures import DEPOSITS, GAME_VERSION, ORES

    if len(sys.argv) > 1:
        channel = Path(sys.argv[1])
    else:
        from dudecmd.store.config import load_config

        folder = load_config().get("active_channel")
        if not folder:
            sys.exit("No game folder in your settings. Pass it: check_signatures.py <folder>")
        channel = Path(folder)
    archive = P4kArchive(channel / P4K_NAME)
    entry = next((e for e in archive.iter_entries() if e.name.lower().endswith(".dcb")), None)
    if entry is None:
        sys.exit("The game's data file (Game2.dcb) isn't in Data.p4k.")
    print(f"Reading {entry.name} ({entry.uncompressed_size / 1e6:.0f} MB)...")
    data = archive.read(entry)
    missing = []
    for name, value, *_ in ORES + DEPOSITS:
        n = data.count(struct.pack("<f", float(value)))
        print(f"  {name:20} {value:>6,}  {'found' if n else 'MISSING'}")
        if not n:
            missing.append(name)
    if missing:
        print(f"\nNot found: {', '.join(missing)}. The table is from {GAME_VERSION}; update it.")
        sys.exit(1)
    print(f"\nAll {len(ORES) + len(DEPOSITS)} values are there (table from {GAME_VERSION}).")


if __name__ == "__main__":
    main()

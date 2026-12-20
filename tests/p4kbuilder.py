"""Write small p4k-style ZIP64 archives for tests. No game data is used."""

from __future__ import annotations

import struct
from pathlib import Path

import zstandard


def write_p4k(path: Path, files: dict[str, bytes], *, encrypt: set[str] | None = None) -> None:
    """Every entry is Zstandard (method 100) with ZIP64 sizes/offsets, like the game's.

    Names in ``encrypt`` get scrambled bytes in place of a zstd frame.
    """
    encrypt = encrypt or set()
    body = bytearray()
    central = bytearray()
    for name, data in files.items():
        comp = zstandard.ZstdCompressor().compress(data)
        if name in encrypt:
            comp = bytes(b ^ 0x5A for b in comp)
        nb = name.replace("/", "\\").encode()
        offset = len(body)
        z64 = struct.pack("<HHQQQI", 0x0001, 28, len(data), len(comp), offset, 0)
        body += b"PK\x03\x04" + struct.pack(
            "<HHHHHIIIHH", 45, 0, 100, 0, 0, 0, 0xFFFFFFFF, 0xFFFFFFFF, len(nb), 0
        )
        body += nb + comp
        central += b"PK\x01\x02" + struct.pack(
            "<HHHHHHIIIHHHHHII",
            45, 45, 0, 100, 0, 0, 0,
            0xFFFFFFFF, 0xFFFFFFFF, len(nb), len(z64), 0, 0xFFFF, 0, 0, 0xFFFFFFFF,
        )  # fmt: skip
        central += nb + z64
    cd_offset = len(body)
    n = len(files)
    z64_eocd_offset = cd_offset + len(central)
    z64_eocd = b"PK\x06\x06" + struct.pack(
        "<QHHIIQQQQ", 44, 45, 45, 0, 0, n, n, len(central), cd_offset
    )
    locator = b"PK\x06\x07" + struct.pack("<IQI", 0, z64_eocd_offset, 1)
    eocd = b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
    path.write_bytes(bytes(body + central + z64_eocd + locator + eocd))

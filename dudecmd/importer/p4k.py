"""Read single entries out of Star Citizen's Data.p4k without extracting the archive.

Data.p4k is a ZIP64 archive (tens of GB, over a million entries). Entries use one of:

* method 0   - stored
* method 100 - Zstandard
* encrypted  - data that is not a valid frame for its method

Only the central directory is scanned, and only the requested entries are read. The file
is opened read-only; on Windows Python opens files with shared read/write access, so the
game and launcher are never blocked.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path

import zstandard

METHOD_STORED = 0
METHOD_ZSTD = 100

_EOCD_SIG = b"PK\x05\x06"
_Z64_LOCATOR_SIG = b"PK\x06\x07"
_Z64_EOCD_SIG = b"PK\x06\x06"
_CDIR_SIG = b"PK\x01\x02"
_LOCAL_SIG = b"PK\x03\x04"
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

_SCAN_CHUNK = 64 << 20


class P4kError(Exception):
    """The archive is unreadable or not in the expected format."""


class EncryptedEntryError(P4kError):
    """The entry is encrypted; the importer does not decrypt game data."""


@dataclass(frozen=True)
class P4kEntry:
    name: str
    method: int
    compressed_size: int
    uncompressed_size: int
    local_header_offset: int


@dataclass(frozen=True)
class P4kFingerprint:
    size: int
    mtime_ns: int


def fingerprint(path: str | os.PathLike[str]) -> P4kFingerprint:
    st = os.stat(path)
    return P4kFingerprint(st.st_size, st.st_mtime_ns)


def _normalize(name: str) -> str:
    return name.replace("/", "\\").lower()


class P4kArchive:
    """Lazy reader for a ZIP64 p4k archive."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._cd_offset, self._cd_size, self._entry_count = self._read_eocd()

    # -- central directory -------------------------------------------------

    def _read_eocd(self) -> tuple[int, int, int]:
        size = self.path.stat().st_size
        tail_len = min(size, 65536 + 22 + 76)
        with open(self.path, "rb") as f:
            f.seek(size - tail_len)
            tail = f.read(tail_len)
        i = tail.rfind(_EOCD_SIG)
        if i < 0:
            raise P4kError("End of central directory not found; not a p4k/zip archive.")
        _disk, _cd_disk, _n_disk, n_total, cd_size, cd_offset = struct.unpack_from(
            "<HHHHII", tail, i + 4
        )
        if 0xFFFFFFFF in (cd_size, cd_offset) or n_total == 0xFFFF:
            j = tail.rfind(_Z64_LOCATOR_SIG, 0, i)
            if j < 0:
                raise P4kError("ZIP64 locator missing.")
            (z64_offset,) = struct.unpack_from("<Q", tail, j + 8)
            with open(self.path, "rb") as f:
                f.seek(z64_offset)
                rec = f.read(56)
            if rec[:4] != _Z64_EOCD_SIG:
                raise P4kError("ZIP64 end of central directory record is invalid.")
            n_total, cd_size, cd_offset = struct.unpack_from("<QQQ", rec, 32)
        return cd_offset, cd_size, n_total

    @property
    def entry_count(self) -> int:
        return self._entry_count

    @staticmethod
    def _parse_cd_record(buf: bytes | memoryview, pos: int) -> tuple[P4kEntry, int]:
        if bytes(buf[pos : pos + 4]) != _CDIR_SIG:
            raise P4kError(f"Bad central directory record at {pos}.")
        (method,) = struct.unpack_from("<H", buf, pos + 10)
        csize, usize = struct.unpack_from("<II", buf, pos + 20)
        n_len, e_len, c_len = struct.unpack_from("<HHH", buf, pos + 28)
        (lho,) = struct.unpack_from("<I", buf, pos + 42)
        name = bytes(buf[pos + 46 : pos + 46 + n_len]).decode("utf-8", "replace")
        extra_start = pos + 46 + n_len
        extra = bytes(buf[extra_start : extra_start + e_len])
        # ZIP64 extended information (header id 0x0001): fields appear only when the
        # 32-bit field is saturated, in the order usize, csize, offset.
        k = 0
        while k + 4 <= len(extra):
            hid, hsz = struct.unpack_from("<HH", extra, k)
            if hid == 0x0001:
                q = k + 4
                if usize == 0xFFFFFFFF:
                    (usize,) = struct.unpack_from("<Q", extra, q)
                    q += 8
                if csize == 0xFFFFFFFF:
                    (csize,) = struct.unpack_from("<Q", extra, q)
                    q += 8
                if lho == 0xFFFFFFFF:
                    (lho,) = struct.unpack_from("<Q", extra, q)
                break
            k += 4 + hsz
        entry = P4kEntry(name, method, csize, usize, lho)
        return entry, 46 + n_len + e_len + c_len

    def iter_entries(self):
        """Yield every entry. Slow on a real p4k (~1.4M entries); prefer find()."""
        with open(self.path, "rb") as f:
            f.seek(self._cd_offset)
            data = f.read(self._cd_size)
        pos = 0
        view = memoryview(data)
        while pos < len(data):
            entry, length = self._parse_cd_record(view, pos)
            yield entry
            pos += length

    def find(self, *names: str) -> dict[str, P4kEntry]:
        """Locate entries by full path (case-insensitive, / or \\ separators).

        Scans the central directory in chunks for the name bytes, so it does not
        parse a million records in Python.
        """
        wanted = {_normalize(n): n for n in names}
        needles = {}
        for norm, original in wanted.items():
            # Names are matched case-insensitively, but searched with the separator the
            # archive uses. Try the path as written and with backslashes.
            needles[norm] = original
        found: dict[str, P4kEntry] = {}
        overlap = 1024
        with open(self.path, "rb") as f:
            f.seek(self._cd_offset)
            consumed = 0
            prev = b""
            while consumed < self._cd_size and len(found) < len(wanted):
                chunk = f.read(min(_SCAN_CHUNK, self._cd_size - consumed))
                if not chunk:
                    break
                data = prev + chunk
                lower = data.lower()
                for norm, original in needles.items():
                    if original in found:
                        continue
                    needle = norm.encode("utf-8")
                    s = 0
                    while (s := lower.find(needle, s)) != -1:
                        h = data.rfind(_CDIR_SIG, max(0, s - 46 - 64), s)
                        if h >= 0 and h + 46 <= len(data):
                            (n_len,) = struct.unpack_from("<H", data, h + 28)
                            if h + 46 == s and n_len == len(needle):
                                entry, _ = self._parse_cd_record(data, h)
                                found[original] = entry
                                break
                        s += 1
                prev = chunk[-overlap:]
                consumed += len(chunk)
        return found

    # -- entry data --------------------------------------------------------

    def read(self, entry: P4kEntry) -> bytes:
        with open(self.path, "rb") as f:
            f.seek(entry.local_header_offset)
            header = f.read(30)
            if header[:4] != _LOCAL_SIG:
                raise P4kError(f"Bad local header for {entry.name}.")
            n_len, e_len = struct.unpack_from("<HH", header, 26)
            f.seek(entry.local_header_offset + 30 + n_len + e_len)
            raw = f.read(entry.compressed_size)
        if entry.method == METHOD_STORED:
            if entry.compressed_size == entry.uncompressed_size:
                return raw
            raise EncryptedEntryError(f"{entry.name} is encrypted.")
        if entry.method == METHOD_ZSTD:
            if raw[:4] != _ZSTD_MAGIC:
                raise EncryptedEntryError(f"{entry.name} is encrypted.")
            out = zstandard.ZstdDecompressor().decompress(
                raw, max_output_size=entry.uncompressed_size
            )
            if len(out) != entry.uncompressed_size:
                raise P4kError(f"{entry.name}: size mismatch after decompression.")
            return out
        raise P4kError(f"{entry.name}: unsupported compression method {entry.method}.")

    def read_file(self, name: str) -> bytes:
        entry = self.find(name).get(name)
        if entry is None:
            raise FileNotFoundError(f"{name} not found in {self.path}")
        return self.read(entry)

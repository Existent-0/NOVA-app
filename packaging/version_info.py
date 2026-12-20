"""Writes packaging/version_info.txt (the Windows file version resource) from
dudecmd.__version__. Called by dudecmd.spec and updater.spec."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def app_version() -> str:
    text = (ROOT / "dudecmd" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def write() -> str:
    v = app_version()
    nums = (v.split("-")[0].split(".") + ["0", "0", "0"])[:4]
    t = ", ".join(str(int(n)) for n in nums)
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({t}), prodvers=({t})),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Existent_0'),
      StringStruct('FileDescription', 'NOVA'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('ProductName', 'NOVA'),
      StringStruct('ProductVersion', '{v}'),
      StringStruct('LegalCopyright', 'MIT License')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    path = ROOT / "packaging" / "version_info.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)

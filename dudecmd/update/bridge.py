"""VoidCommand.exe: starts NOVA.exe, which sits next to it, and passes its arguments on.

NOVA's program was called VoidCommand.exe until 0.16.1. A copy updating from 0.16.0 runs
that version's updater, which restarts the app by its old name; shortcuts made before the
rename point at it too. This stands in for one start: NOVA then points the shortcuts at
NOVA.exe and removes this file. Standard library only, built as one small file.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    here = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    exe = here / "NOVA.exe"
    if not exe.exists():
        return 1
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603
        [str(exe), *sys.argv[1:]], cwd=str(here), creationflags=flags, close_fds=True
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

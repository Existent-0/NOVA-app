"""After a game patch: bring in the telemetry schema from a new Star Citizen SDK release.

    python tools/update_telemetry_sdk.py <folder of the starcitizen-sdk checkout>

Get the SDK release that matches the game version (https://github.com/cig-oss/starcitizen-sdk,
tagged like sc-5.0.4). This copies its .proto files into dudecmd/telemetry/schema, generates
the Python code next to them, and notes the SDK and game version in schema/VERSION.txt. Then
run the tests and record a short session (tools/record_telemetry.py) to check the new build.

The schema files are Cloud Imperium Games' and stay under the Star Citizen Developer Terms
and Licence (see schema/LICENSE.txt); the generated code is made from them.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "dudecmd" / "telemetry" / "schema"
PROTO_REL = Path("crates/sc-telemetry-proto/proto")
FILES = ("api.proto", "types.proto")
PACKAGE = Path("sc/game/telemetry/v1")


def sdk_version(sdk: Path) -> str:
    """The SDK's tag (sc-5.0.4) and game version, from git and SDK_VERSION.md."""
    tag = subprocess.run(
        ["git", "-C", str(sdk), "describe", "--tags", "--always"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    text = (sdk / "SDK_VERSION.md").read_text(encoding="utf-8")
    game = re.search(r"\| Game version \| ([^|]+)\|", text)
    return f"SDK {tag or 'unknown'}, {game.group(1).strip() if game else 'game version unknown'}"


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sdk = Path(sys.argv[1])
    src = sdk / PROTO_REL / PACKAGE
    if not all((src / f).is_file() for f in FILES):
        sys.exit(f"No telemetry schema in {src}. Is that a starcitizen-sdk checkout?")
    from grpc_tools import protoc  # dev only: pip install grpcio-tools

    if SCHEMA.exists():
        for old in SCHEMA.glob("*_pb2*.py"):
            old.unlink()
    SCHEMA.mkdir(parents=True, exist_ok=True)
    work = SCHEMA / "_proto"
    shutil.rmtree(work, ignore_errors=True)
    (work / PACKAGE).mkdir(parents=True)
    for f in FILES:
        shutil.copy2(src / f, work / PACKAGE / f)
        shutil.copy2(src / f, SCHEMA / f)
    args = [
        "protoc",
        f"-I{work}",
        f"--python_out={work}",
        f"--grpc_python_out={work}",
        *[str(work / PACKAGE / f) for f in FILES],
    ]
    if protoc.main(args) != 0:
        sys.exit("Generating the code failed.")
    for gen in sorted((work / PACKAGE).glob("*_pb2*.py")):
        code = gen.read_text(encoding="utf-8")
        # protoc writes absolute imports for the proto package; make them local.
        code = re.sub(
            r"^from sc\.game\.telemetry\.v1 import (\w+) as (\w+)$",
            r"from . import \1 as \2",
            code,
            flags=re.M,
        )
        (SCHEMA / gen.name).write_text(code, encoding="utf-8", newline="\n")
    shutil.rmtree(work)
    lic = sdk / "LICENSE"
    if lic.is_file():
        shutil.copy2(lic, SCHEMA / "LICENSE.txt")
    (SCHEMA / "VERSION.txt").write_text(sdk_version(sdk) + "\n", encoding="utf-8")
    (SCHEMA / "__init__.py").write_text(
        '"""Star Citizen telemetry schema (sc.game.telemetry.v1) and the code generated from it.\n'
        'Made by tools/update_telemetry_sdk.py: don\'t edit by hand."""\n',
        encoding="utf-8",
    )
    print(f"Updated to {sdk_version(sdk)}.")


if __name__ == "__main__":
    main()

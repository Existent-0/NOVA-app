"""Download the Whisper speech models (CTranslate2 format) into models/.

    python tools/fetch_models.py               # tiny.en and base.en (what the installer ships)
    python tools/fetch_models.py small.en      # also the Accurate tier
    python tools/fetch_models.py ocr           # the Screen Reading models, about 13 MB

Speech models come from Hugging Face (Systran/faster-whisper-<name>, MIT); the OCR models
from PaddlePaddle's own ONNX copies there (Apache-2.0). They are never committed to git.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    from faster_whisper.utils import download_model

    names = sys.argv[1:] or ["tiny.en", "base.en"]
    if "ocr" in names:
        names.remove("ocr")
        fetch_ocr()
    for name in names:
        out = ROOT / "models" / name
        if (out / "model.bin").is_file():
            print(f"{name}: already there")
            continue
        out.mkdir(parents=True, exist_ok=True)
        download_model(name, output_dir=str(out))
        print(f"{name}: downloaded to {out}")


def fetch_ocr() -> None:
    import urllib.request

    sys.path.insert(0, str(ROOT))
    from dudecmd.ocr.engine import FILES, MODELS, SOURCE

    for name in MODELS:
        out = ROOT / "models" / "ocr" / name
        if all((out / f).is_file() for f in FILES):
            print(f"ocr/{name}: already there")
            continue
        out.mkdir(parents=True, exist_ok=True)
        for f in FILES:
            tmp = out / (f + ".part")
            urllib.request.urlretrieve(SOURCE.format(name=name, file=f), tmp)
            tmp.replace(out / f)
        print(f"ocr/{name}: downloaded to {out}")


if __name__ == "__main__":
    main()

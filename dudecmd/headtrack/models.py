"""The two models that read a head pose from a camera picture.

    FaceMesh   MediaPipe Face Mesh: 478 points on the face and the head's rotation. Runs
               on every picture. Stops finding a face somewhere past 45 degrees.
    FarTurn    6DRepNet: rotation only, from a crop of the face. Reads a head out to a
               full profile, so it covers the turns Face Mesh can't see.

Both give the rotation in the player's own frame: x to the player's right, y up, z out
of the face toward the screen. Pictures are used and dropped; nothing here keeps one.

mediapipe and OpenCV are only imported when a model is made, so the rest of NOVA
doesn't need them installed.
"""

from __future__ import annotations

import hashlib
import shutil
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from dudecmd import system

MESH = "face_landmarker.task"
FAR = "head-pose-mobilenetv3-large.onnx"
# name -> (where it comes from, SHA-256, size in MB, licence)
FILES = {
    MESH: (
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/"
        "float16/1/face_landmarker.task",
        "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
        3.7,
        "Apache-2.0",
    ),
    FAR: (
        "https://github.com/yakhyo/head-pose-estimation/releases/download/v0.0.1/"
        "mobilenetv3_large.onnx",
        "3a68815fa00aba41ddc4e014bf631b637caba8619df71160383f1fee8c15a3c9",
        16.8,
        "MIT",
    ),
}
NEEDS = "This copy of NOVA doesn't include the camera library head tracking needs."


def models_dir() -> Path:
    """Beside NOVA's other models if they came with it; otherwise in NOVA's settings
    folder, which is always writable, so they can be downloaded there."""
    from dudecmd.speech.engine import models_dir as root
    from dudecmd.store import files

    shipped = root() / "headtrack"
    if (shipped / MESH).is_file():
        return shipped
    return files.data_root() / "models" / "headtrack"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def installed(folder: Path | None = None, far_turns: bool = True) -> bool:
    folder = folder or models_dir()
    return all((folder / name).is_file() for name in ((MESH, FAR) if far_turns else (MESH,)))


def fetch(folder: Path | None = None, say=print, open_url=urllib.request.urlopen) -> None:
    """Download whichever model files are missing, and check each against its hash
    before it's put in place."""
    folder = folder or models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, sha, size, _licence) in FILES.items():
        dest = folder / name
        if dest.is_file() and _sha256(dest) == sha:
            continue
        say(f"Fetching {name} ({size:.1f} MB)...")
        tmp = dest.with_suffix(dest.suffix + ".part")
        with open_url(url, timeout=60) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        if _sha256(tmp) != sha:
            tmp.unlink(missing_ok=True)
            raise system.SystemProblem(
                f"{name} didn't download correctly. Check your connection and try again."
            )
        tmp.replace(dest)


# -- rotations --


def head_rotation(matrix) -> np.ndarray:
    """MediaPipe's face-to-camera matrix as a rotation in the player's own frame. The
    camera looks back at the player, so its left and right are swapped."""
    r = np.asarray(matrix, dtype=float)[:3, :3]
    r = r / np.cbrt(np.linalg.det(r))  # drop the scale
    flip = np.diag([-1.0, 1.0, 1.0])
    return flip @ r @ flip


def mean_rotation(rotations) -> np.ndarray:
    """The rotation nearest the average of several."""
    u, _, vt = np.linalg.svd(np.mean(rotations, axis=0))
    return u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt


# 6DRepNet's rotation is the other way round and in image axes (y down, z into the
# picture). Checked against Face Mesh on test photos: they agree to 6 degrees on average.
_FAR_AXES = np.diag([1.0, -1.0, -1.0])


def far_rotation(output) -> np.ndarray:
    return _FAR_AXES @ np.asarray(output, dtype=float).T @ _FAR_AXES


# -- the picture --


class Boost:
    """Low-light boost: lifts local contrast in a dark picture, color left alone.
    Switches on below one brightness and off above a higher one, so it doesn't flicker."""

    def __init__(self, mode: str = "auto", on_below: float = 70.0, off_above: float = 90.0):
        self.mode, self.on_below, self.off_above = mode, on_below, off_above
        self.on = mode == "on"
        self._clahe = None

    def wanted(self, brightness: float) -> bool:
        if self.mode == "auto":
            self.on = brightness < (self.off_above if self.on else self.on_below)
        return self.on

    def apply(self, frame):
        import cv2

        if self._clahe is None:
            self._clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        lab[:, :, 0] = self._clahe.apply(lab[:, :, 0])
        return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def brightness(frame) -> float:
    return float(frame[::8, ::8].mean())


@dataclass
class Face:
    rotation: np.ndarray
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 in pixels
    points: object = None  # Face Mesh's landmarks, for drawing the mask
    distance: float | None = None  # from the camera, in centimeters, roughly


class FaceMesh:
    def __init__(self, folder: Path | None = None):
        try:
            import mediapipe as mp
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision
        except ImportError as e:
            raise system.SystemProblem(NEEDS) from e
        self._mp = mp
        self._landmarker = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(
                base_options=mp_python.BaseOptions(
                    model_asset_path=str((folder or models_dir()) / MESH)
                ),
                running_mode=vision.RunningMode.VIDEO,
                num_faces=1,
                output_facial_transformation_matrixes=True,
            )
        )
        self._last_ms = -1

    def find(self, frame, t: float) -> Face | None:
        """frame is the camera's picture (BGR). t is its time in seconds."""
        import cv2

        mp = self._mp
        ms = max(int(t * 1000), self._last_ms + 1)  # the model wants time to move on
        self._last_ms = ms
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        found = self._landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms
        )
        if not found.facial_transformation_matrixes or not found.face_landmarks:
            return None
        points = found.face_landmarks[0]
        h, w = frame.shape[:2]
        xs, ys = [p.x * w for p in points], [p.y * h for p in points]
        return Face(
            head_rotation(found.facial_transformation_matrixes[0]),
            (min(xs), min(ys), max(xs), max(ys)),
            points,
            abs(float(found.facial_transformation_matrixes[0][2][3])),
        )

    def close(self) -> None:
        self._landmarker.close()


_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)


def face_crop(shape, box) -> tuple[int, int, int, int]:
    """A square around the face box with room to spare, kept inside the picture."""
    h, w = shape[:2]
    x0, y0, x1, y1 = box
    cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0) * 0.6
    return (
        int(max(0, cx - half)),
        int(max(0, cy - half)),
        int(min(w, cx + half)),
        int(min(h, cy + half)),
    )


class FarTurn:
    def __init__(self, folder: Path | None = None):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1  # leave the cores to the game
        self._session = ort.InferenceSession(
            str((folder or models_dir()) / FAR), options, providers=["CPUExecutionProvider"]
        )
        self._input = self._session.get_inputs()[0].name

    def read(self, frame, box) -> np.ndarray | None:
        """The head's rotation from the part of the picture where the face last was."""
        import cv2

        x0, y0, x1, y1 = face_crop(frame.shape, box)
        if x1 - x0 < 16 or y1 - y0 < 16:
            return None
        crop = cv2.cvtColor(cv2.resize(frame[y0:y1, x0:x1], (224, 224)), cv2.COLOR_BGR2RGB)
        x = ((crop.astype(np.float32) / 255 - _MEAN) / _STD).transpose(2, 0, 1)[None]
        return far_rotation(self._session.run(None, {self._input: x})[0][0])

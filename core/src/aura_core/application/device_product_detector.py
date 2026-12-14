"""Opt-in CPU detector for a small vocabulary of everyday objects.

Model, BGR normalization, and 416 px centered letterbox follow the pinned
Apache-2.0 OpenCV Zoo NanoDet reference:
https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/object_detection_nanodet

This implementation returns only fixed categories and coarse crop-relative
zones, not generated text, bounding boxes, personal information, or metadata.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
import stat
import struct
from threading import Lock


MODEL_SHA256 = "4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186"
MODEL_SIZE = 3_800_954
# OpenCV Zoo pinned at the same commit, object_detection_yolox_2022nov.onnx.
# The upstream LFS pointer independently binds these bytes and their length.
YOLOX_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
YOLOX_SIZE = 35_858_002
OPENCV_VERSION = "5.1.0"
NO_PRODUCT = "Desteklenen bir nesneyi yeterli güvenle tanıyamadım."
_MAX_PNG = 2 * 1024 * 1024
_EDGE = 416
_SCORE_FLOOR = 0.53
_CLASS_MARGIN = 0.08
_LABELS = {
    # NanoDet's zero-based COCO class index.
    24: "sırt çantası",
    25: "şemsiye",
    26: "el çantası",
    28: "bavul",
    39: "şişe",
    41: "fincan veya bardak",
    45: "kâse",
    63: "dizüstü bilgisayar",
    64: "bilgisayar faresi",
    65: "uzaktan kumanda",
    66: "klavye",
    67: "cep telefonu",
    73: "kitap",
    74: "saat",
    75: "vazo",
    79: "diş fırçası",
}
# Pin names rather than assuming output enumeration interleaves heads.
_SCORE_HEADS = {"792": (1, 2704, 80), "814": (1, 676, 80), "836": (1, 169, 80)}


def _require_png(png: bytes) -> tuple[int, int]:
    if (type(png) is not bytes or not 57 <= len(png) <= _MAX_PNG
            or not png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR")
            or not png.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")):
        raise ValueError("Invalid bounded detector PNG")
    width, height, depth, color, compression, filtering, interlace = struct.unpack_from(">IIBBBBB", png, 16)
    if (not 1 <= width <= 1024 or not 1 <= height <= 1024 or depth != 8
            or color not in (2, 6) or any((compression, filtering, interlace))):
        raise ValueError("Invalid detector PNG dimensions or format")
    # Only the already-normalized gateway wire format reaches the native decoder.
    # Refuse metadata, multiple chunks, trailing bytes, and arbitrary formats.
    size, tag = struct.unpack_from(">I4s", png, 33)
    if tag != b"IDAT" or size < 1 or 45 + size + 12 != len(png):
        raise ValueError("Invalid canonical detector PNG")
    return width, height


def _model_bytes(path: Path, sha256: str, *, expected=MODEL_SHA256, size=MODEL_SIZE) -> bytes:
    if type(sha256) is not str or not hmac.compare_digest(sha256.encode("utf-8"), expected.encode("ascii")):
        raise ValueError("Only the pinned CPU detector model is supported")
    # The returned bytes, not a second read of the path, are passed to OpenCV.
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("Detector weights require a canonical absolute path")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        record = os.fstat(stream.fileno())
        if (not stat.S_ISREG(record.st_mode) or record.st_uid != os.getuid()
                or record.st_nlink != 1 or stat.S_IMODE(record.st_mode) != 0o600
                or record.st_size != size):
            raise ValueError("Detector weights must be an owner-private pinned file")
        model = stream.read(size + 1)
    if len(model) != size or not hmac.compare_digest(hashlib.sha256(model).hexdigest(), expected):
        raise ValueError("Pinned CPU detector model integrity check failed")
    return model


def _label(outputs, np):
    candidates = []
    for output, shape in zip(outputs, _SCORE_HEADS.values(), strict=True):
        if output.shape != shape or not np.isfinite(output).all():
            raise RuntimeError("Unexpected NanoDet class head")
        scores = output[0]
        winners = scores.argmax(axis=1)
        for class_id, label in _LABELS.items():
            anchors = scores[winners == class_id]
            if not len(anchors):
                continue
            best = anchors[anchors[:, class_id].argmax()]
            score = float(best[class_id])
            runner_up = float(np.partition(best, -2)[-2])
            if score >= _SCORE_FLOOR and score - runner_up >= _CLASS_MARGIN:
                candidates.append((score, class_id, label))
    if not candidates:
        return NO_PRODUCT
    score, class_id, label = max(candidates)
    if any(other_id != class_id and score - other_score < _CLASS_MARGIN
           for other_score, other_id, _ in candidates):
        return NO_PRODUCT
    return f"Fotoğrafta {label} görünüyor."


class DeviceProductDetector:
    """Load verified local weights once; no network, writes, or history."""

    def __init__(self, model_path: Path, model_sha256: str):
        model = _model_bytes(model_path, model_sha256)
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("Pinned CPU detector dependencies are unavailable") from exc
        if cv2.__version__ != OPENCV_VERSION:
            raise RuntimeError("Unsupported OpenCV version for pinned NanoDet")
        self._cv = cv2
        self._np = np
        self._mean = np.array([103.53, 116.28, 123.675], dtype=np.float32)
        self._std = np.array([57.375, 57.12, 58.395], dtype=np.float32)
        self._guard = Lock()
        try:
            self._net = cv2.dnn.readNetFromONNX(np.frombuffer(model, dtype=np.uint8))
            if not set(_SCORE_HEADS).issubset(self._net.getUnconnectedOutLayersNames()):
                raise RuntimeError("Missing pinned NanoDet class heads")
        except cv2.error as exc:
            raise RuntimeError("Unable to load pinned CPU detector") from exc

    def _infer_pixels(self, pixels, width, height):
        cv, np = self._cv, self._np
        short = max(1, int(_EDGE * min(width, height) / max(width, height)))
        dst_w, dst_h = (_EDGE, short) if width >= height else (short, _EDGE)
        resized = cv.resize(pixels, (dst_w, dst_h), interpolation=cv.INTER_AREA if max(width, height) > _EDGE else cv.INTER_LINEAR)
        padded = np.zeros((_EDGE, _EDGE, 3), dtype=np.uint8)
        x, y = (_EDGE - dst_w) // 2, (_EDGE - dst_h) // 2
        padded[y:y+dst_h, x:x+dst_w] = resized
        normalized = (padded.astype(np.float32) - self._mean) / self._std
        self._net.setInput(np.ascontiguousarray(normalized.transpose(2, 0, 1)[None]))
        return _label(self._net.forward(tuple(_SCORE_HEADS)), np)

    def detect(self, png: bytes) -> str:
        width, height = _require_png(png)
        cv, np = self._cv, self._np
        if not self._guard.acquire(blocking=False):
            raise RuntimeError("CPU detector is already in use")
        try:
            pixels = cv.imdecode(np.frombuffer(png, dtype=np.uint8), cv.IMREAD_UNCHANGED)
            if (pixels is None or pixels.shape[:2] != (height, width)
                    or pixels.ndim != 3 or pixels.shape[2] not in (3, 4)
                    or pixels.dtype != np.uint8):
                raise ValueError("Unable to decode detector PNG")
            if pixels.shape[2] == 4:
                # Match a visible white backdrop; invisible RGB never counts.
                alpha = pixels[:, :, 3:4].astype(np.uint16)
                pixels = ((pixels[:, :, :3].astype(np.uint16) * alpha
                           + 255 * (255 - alpha) + 127) // 255).astype(np.uint8)
            return self._infer_pixels(pixels, width, height)
        except cv.error as exc:
            raise RuntimeError("Unable to process detector PNG") from exc
        finally:
            self._guard.release()


def _yolox_label(output, np):
    # The pinned 640-pixel model emits 80 classes + objectness on 8400
    # anchors. Consider every class, including the intentionally unsupported
    # ones: a strong dog/person/background class must not become a product.
    if output.shape != (1, 8400, 85) or not np.isfinite(output).all():
        raise RuntimeError("Unexpected YOLOX output")
    probabilities = output[0, :, 4:]
    if (probabilities < 0).any() or (probabilities > 1).any():
        raise RuntimeError("Unexpected YOLOX confidence scores")
    scores = (probabilities[:, :1] * probabilities[:, 1:]).max(axis=0)
    winner = int(scores.argmax())
    runner_up = float(np.partition(scores, -2)[-2])
    if (winner not in _LABELS or float(scores[winner]) < _SCORE_FLOOR
            or float(scores[winner]) - runner_up < _CLASS_MARGIN):
        return NO_PRODUCT
    return f"Fotoğrafta {_LABELS[winner]} görünüyor."


_ZONES = (("sol üstte", "üst ortada", "sağ üstte"),
          ("sol ortada", "merkezde", "sağ ortada"),
          ("sol altta", "alt ortada", "sağ altta"))


def _yolox_spatial_summary(output, np, width: int, height: int) -> str:
    single_label = _yolox_label(output, np)  # Existing strict shape/range validation.
    rows = output[0]
    scores = rows[:, 4:5] * rows[:, 5:]
    winners = scores.argmax(axis=1)
    best = scores[np.arange(len(rows)), winners]
    second = np.partition(scores, -2, axis=1)[:, -2]
    selected = np.flatnonzero((best >= _SCORE_FLOOR) & (best - second >= _CLASS_MARGIN))
    # Consider unsupported classes while suppressing colliding predictions.
    # This never discloses an unsupported class, a count, or raw coordinates.
    ordered = sorted(selected, key=lambda row: (-float(best[row]), int(row)))[:128]
    boxes = []
    observed = {}
    for index in ordered:
        stride = 8 if index < 6400 else 16 if index < 8000 else 32
        offset = 0 if stride == 8 else 6400 if stride == 16 else 8000
        y_grid, x_grid = divmod(int(index) - offset, 640 // stride)
        x, y = (float(rows[index, 0]) + x_grid) * stride, (float(rows[index, 1]) + y_grid) * stride
        if not (0 <= x < width and 0 <= y < height and
                -8 <= rows[index, 2] <= 6 and -8 <= rows[index, 3] <= 6):
            continue
        w, h = float(np.exp(rows[index, 2])) * stride, float(np.exp(rows[index, 3])) * stride
        candidate = (max(0., x - w / 2), max(0., y - h / 2), min(width, x + w / 2), min(height, y + h / 2))
        area = (candidate[2] - candidate[0]) * (candidate[3] - candidate[1])
        if area < 64 or area < 0.6 * w * h:
            continue  # Letterbox, heavily clipped or implausibly tiny candidate.
        conflict = False
        for other, other_area in boxes:
            intersect = max(0., min(candidate[2], other[2]) - max(candidate[0], other[0])) * (
                max(0., min(candidate[3], other[3]) - max(candidate[1], other[1])))
            if intersect / (area + other_area - intersect) >= 0.35:
                conflict = True
                break
        if conflict:
            continue
        boxes.append((candidate, area))
        label = int(winners[index])
        if label in _LABELS and label not in observed:
            observed[label] = _ZONES[int(y * 3 / height)][int(x * 3 / width)]
        if len(observed) == 6:
            break
    if len(observed) < 2:
        return single_label
    return "Seçilen bölgede yaklaşık konumlar: " + "; ".join(
        f"{zone} {_LABELS[label]}" for label, zone in observed.items()) + "."


class DeviceProductDetectorYoloX(DeviceProductDetector):
    """Explicit v3 local model; inherits the same bounded single PNG path."""

    def __init__(self, model_path: Path, model_sha256: str):
        model = _model_bytes(model_path, model_sha256, expected=YOLOX_SHA256, size=YOLOX_SIZE)
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("Pinned CPU detector dependencies are unavailable") from exc
        if cv2.__version__ != OPENCV_VERSION:
            raise RuntimeError("Unsupported OpenCV version for pinned YOLOX")
        self._cv, self._np, self._guard = cv2, np, Lock()
        try:
            self._net = cv2.dnn.readNetFromONNX(np.frombuffer(model, dtype=np.uint8))
            self._net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
            self._net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
            if len(self._net.getUnconnectedOutLayersNames()) != 1:
                raise RuntimeError("Missing pinned YOLOX output")
        except cv2.error as exc:
            raise RuntimeError("Unable to load pinned CPU detector") from exc

    def _infer_pixels(self, pixels, width, height):
        # OpenCV Zoo YOLOX reference: RGB, float 0..255, top-left 640
        # letterbox, constant padding 114. No external runtime/network.
        cv, np = self._cv, self._np
        ratio = 640 / max(width, height)
        dst_w, dst_h = max(1, int(width * ratio)), max(1, int(height * ratio))
        resized = cv.resize(pixels, (dst_w, dst_h), interpolation=cv.INTER_LINEAR)
        padded = np.full((640, 640, 3), 114, dtype=np.float32)
        padded[:dst_h, :dst_w] = resized[:, :, ::-1]
        self._net.setInput(np.ascontiguousarray(padded.transpose(2, 0, 1)[None]))
        return _yolox_spatial_summary(self._net.forward(), np, dst_w, dst_h)

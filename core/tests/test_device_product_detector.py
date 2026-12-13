"""Contract checks plus opt-in actual NanoDet on operator-provided photos."""
from pathlib import Path
import os
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from aura_core.application import device_product_detector as detector


def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def _png(width=1, height=1, *, extra=b""):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + extra
            + _chunk(b"IDAT", zlib.compress(bytes(4))) + _chunk(b"IEND", b""))


class ProductDetectorTests(unittest.TestCase):
    def test_only_one_bounded_metadata_free_png(self):
        self.assertEqual(detector._require_png(_png()), (1, 1))
        for bad in (b"JPEG", _png(width=1025), _png(height=0), _png(extra=_chunk(b"tEXt", b"private")),
                    _png(extra=_chunk(b"IDAT", b"second")), _png() + b"trailing", bytes(2_097_153)):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                detector._require_png(bad)

    def test_rejects_bad_operator_hash_before_any_loader(self):
        path = Path("/missing")
        with patch("builtins.__import__", side_effect=AssertionError("unexpected import")):
            with self.assertRaises(ValueError):
                detector.DeviceProductDetector(path, "0" * 64)

    @unittest.skipUnless(os.name == "posix", "private POSIX detector")
    def test_rejects_writable_or_symlink_weights_and_pinned_byte_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            model = root / "model.onnx"
            with model.open("wb") as stream:
                stream.truncate(detector.MODEL_SIZE)
            model.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "owner-private"):
                detector._model_bytes(model, detector.MODEL_SHA256)
            model.chmod(0o600)
            alias = root / "alias.onnx"
            alias.symlink_to(model)
            with self.assertRaisesRegex(ValueError, "canonical absolute"):
                detector._model_bytes(alias, detector.MODEL_SHA256)
            with self.assertRaisesRegex(ValueError, "integrity"):
                detector._model_bytes(model, detector.MODEL_SHA256)

    @unittest.skipUnless(os.environ.get("AURA_NATIVE_NANODET_ONNX"), "operator supplies pinned model")
    def test_native_model_classifies_known_photo_and_abstains_on_negative(self):
        # Supply actual photographs, not fixtures committed to the application.
        model = Path(os.environ["AURA_NATIVE_NANODET_ONNX"])
        known = Path(os.environ["AURA_NATIVE_NANODET_CUP_PNG"])
        unknown = Path(os.environ["AURA_NATIVE_NANODET_NEGATIVE_PNG"])
        service = detector.DeviceProductDetector(model, detector.MODEL_SHA256)
        self.assertEqual(service.detect(known.read_bytes()), "Fotoğrafta fincan veya bardak görünüyor.")
        self.assertEqual(service.detect(unknown.read_bytes()), detector.NO_PRODUCT)
        # Hidden RGB must not identify a cup through a fully transparent image.
        import cv2
        import numpy as np
        bgr = cv2.imdecode(np.frombuffer(known.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        transparent = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA)
        transparent[:, :, 3] = 0
        # Construct the exact normalized one-IDAT PNG accepted from the gateway.
        height, width = transparent.shape[:2]
        rgba = transparent[:, :, [2, 1, 0, 3]]
        image = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                 + _chunk(b"IDAT", zlib.compress(b"".join(b"\0" + row.tobytes() for row in rgba)))
                 + _chunk(b"IEND", b""))
        self.assertEqual(service.detect(image), detector.NO_PRODUCT)
        with service._guard, self.assertRaisesRegex(RuntimeError, "already in use"):
            service.detect(known.read_bytes())


if __name__ == "__main__":
    unittest.main()

"""Contract checks plus opt-in actual NanoDet on operator-provided photos."""
from pathlib import Path
from importlib.util import find_spec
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

    def test_yolox_cannot_use_nanodet_hash_or_wrong_owner_asset(self):
        for pin in (detector.MODEL_SHA256, "0" * 64):
            with self.subTest(pin=pin), self.assertRaisesRegex(ValueError, "pinned"):
                detector.DeviceProductDetectorYoloX(Path("/missing"), pin)

    @unittest.skipUnless(find_spec("numpy"), "optional local detector dependency")
    def test_yolox_abstains_when_any_class_is_ambiguous_or_dominant_and_unsupported(self):
        import numpy as np

        def logits(product, other_class, other):
            data = np.zeros((1, 8400, 85), dtype=np.float32)
            data[0, :2, 4] = 1
            data[0, 0, 5 + 66] = product
            data[0, 1, 5 + other_class] = other
            return data

        self.assertIn("klavye", detector._yolox_label(logits(.85, 16, .40), np))
        for values in ((.71, 28, .68), (.8, 16, .95), (.49, 16, .25)):
            self.assertEqual(detector._yolox_label(logits(*values), np), detector.NO_PRODUCT)
        with self.assertRaises(RuntimeError):
            detector._yolox_label(logits(1.2, 16, .25), np)

    @unittest.skipUnless(find_spec("numpy"), "optional local detector dependency")
    def test_yolox_reports_only_distinct_safe_crop_relative_zones(self):
        import numpy as np
        model_output = np.zeros((1, 8400, 85), dtype=np.float32)

        def put(index, cx, cy, label, score, second=0):
            row = model_output[0, index]
            grid_y, grid_x = divmod(index, 80)
            row[:] = 0
            row[:5] = [cx / 8 - grid_x, cy / 8 - grid_y, np.log(10), np.log(10), 1]
            row[5 + label] = score
            row[5 + 15] = second

        put(400, 100, 145, 41, .96)
        put(401, 102, 144, 41, .90)  # Nearby duplicate, never count it.
        put(402, 520, 145, 39, .87)
        put(403, 320, 520, 74, .93)  # Padding is not in the approved pixels.
        put(404, 320, 145, 66, .90, .85)  # Ambiguous class.
        self.assertEqual(detector._yolox_spatial_summary(model_output, np, 640, 320),
                         "Seçilen bölgede yaklaşık konumlar: sol ortada fincan veya bardak; sağ ortada şişe.")
        put(405, 520, 144, 0, .99)  # More confident unsupported object overlaps the bottle.
        self.assertNotIn("yaklaşık konumlar", detector._yolox_spatial_summary(model_output, np, 640, 320))
        with self.assertRaises(RuntimeError):
            detector._yolox_spatial_summary(model_output[:, :1], np, 640, 320)

    @unittest.skipUnless(os.environ.get("AURA_NATIVE_YOLOX_ONNX"), "operator supplies pinned model")
    def test_native_yolox_comparison_set(self):
        service = detector.DeviceProductDetectorYoloX(
            Path(os.environ["AURA_NATIVE_YOLOX_ONNX"]), detector.YOLOX_SHA256,
        )
        cases = {
            "cup": "Fotoğrafta fincan veya bardak görünüyor.",
            "bottle": "Fotoğrafta şişe görünüyor.",
            "keyboard": "Fotoğrafta klavye görünüyor.",
            "unfamiliar": detector.NO_PRODUCT,
            "dog": detector.NO_PRODUCT,
            "blank": detector.NO_PRODUCT,
        }
        directory = Path(os.environ["AURA_NATIVE_YOLOX_FIXTURES"])
        for name, result in cases.items():
            with self.subTest(name=name):
                self.assertEqual(service.detect((directory / f"{name}.png").read_bytes()), result)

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

"""成员一扩展测试：像素/位置指标与 JSON 导出。"""
import json
import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from bmp_factory import color_image, gray_image, make_color_bmp
from lsb_lab import bmp
from lsb_lab.analysis import (
    ComparisonMetrics,
    compare_images,
    compare_lsb_positions,
    export_metrics,
)
from lsb_lab.models import BmpImage, PixelFormat


def _with_pixel_values(image: BmpImage, changes: dict[int, int]) -> BmpImage:
    """按逻辑通道索引改写字节，模拟"损坏后"的图像。"""
    offsets = list(bmp.iter_carrier_offsets(image))
    data = bytearray(image.raw_bytes)
    for position, value in changes.items():
        data[offsets[position]] = value
    return replace(image, raw_bytes=bytes(data))


class CompareImagesTests(unittest.TestCase):
    def test_identical_images_produce_zero_metrics(self):
        image = gray_image(8, 8)
        metrics = compare_images(image, image)
        self.assertIsInstance(metrics, ComparisonMetrics)
        self.assertEqual(metrics.channel_count, 64)
        self.assertEqual(metrics.changed_channels, 0)
        self.assertEqual(metrics.mse, 0.0)
        self.assertIsNone(metrics.psnr_db)
        self.assertEqual(metrics.lsb_error_count, 0)
        self.assertEqual(metrics.lsb_error_rate, 0.0)

    def test_single_lsb_flip(self):
        before = gray_image(8, 8, bytes(range(64)))
        after = _with_pixel_values(before, {5: 6})  # 5 -> 6，LSB 改变
        metrics = compare_images(before, after)
        self.assertEqual(metrics.channel_count, 64)
        self.assertEqual(metrics.changed_channels, 1)
        self.assertAlmostEqual(metrics.mse, 1 / 64)
        self.assertAlmostEqual(metrics.psnr_db, 10 * math.log10(255 ** 2 / (1 / 64)))
        self.assertEqual(metrics.lsb_error_count, 1)
        self.assertAlmostEqual(metrics.lsb_error_rate, 1 / 64)

    def test_change_of_two_does_not_flip_lsb(self):
        before = gray_image(8, 8, bytes(range(64)))
        after = _with_pixel_values(before, {5: 7})
        metrics = compare_images(before, after)
        self.assertEqual(metrics.changed_channels, 1)
        self.assertAlmostEqual(metrics.mse, 4 / 64)
        self.assertEqual(metrics.lsb_error_count, 0)
        self.assertEqual(metrics.lsb_error_rate, 0.0)

    def test_manual_mixed_changes(self):
        before = gray_image(4, 1, bytes((10, 20, 30, 40)))
        after = _with_pixel_values(before, {0: 11, 1: 18, 3: 44})
        metrics = compare_images(before, after)
        self.assertEqual(metrics.channel_count, 4)
        self.assertEqual(metrics.changed_channels, 3)
        self.assertAlmostEqual(metrics.mse, (1 + 4 + 16) / 4)
        self.assertAlmostEqual(metrics.psnr_db,
                               10 * math.log10(255 ** 2 / ((1 + 4 + 16) / 4)))
        self.assertEqual(metrics.lsb_error_count, 1)
        self.assertAlmostEqual(metrics.lsb_error_rate, 0.25)

    def test_geometry_mismatch_is_rejected(self):
        base = gray_image(8, 8)
        cases = [
            gray_image(4, 8),
            gray_image(8, 4),
            color_image(8, 8),
            gray_image(8, 8, top_down=True),
        ]
        for other in cases:
            with self.subTest(width=other.width, height=other.height,
                              pixel_format=other.pixel_format.name,
                              top_down=other.top_down):
                with self.assertRaises(ValueError):
                    compare_images(base, other)
                with self.assertRaises(ValueError):
                    compare_images(other, base)

    def test_different_pixel_offset_is_allowed(self):
        before = color_image(4, 1)
        shifted = BmpImage(4, 1, PixelFormat.BGR24, False, 57, 12,
                           make_color_bmp(4, 1, gap=b"XYZ"))
        metrics = compare_images(before, shifted)
        self.assertEqual(metrics.channel_count, 12)
        self.assertEqual(metrics.changed_channels, 0)
        self.assertIsNone(metrics.psnr_db)

    def test_row_padding_is_ignored(self):
        pixels = bytes((10, 20, 0, 0, 30, 40, 0, 0))
        before = BmpImage(2, 2, PixelFormat.GRAY8, False, 0, 4, pixels)
        padded = bytes((10, 20, 99, 99, 30, 40, 88, 88))
        after = BmpImage(2, 2, PixelFormat.GRAY8, False, 0, 4, padded)
        metrics = compare_images(before, after)
        self.assertEqual(metrics.channel_count, 4)
        self.assertEqual(metrics.changed_channels, 0)
        self.assertEqual(metrics.mse, 0.0)

    def test_inputs_are_not_modified(self):
        before = gray_image(8, 8)
        after = _with_pixel_values(before, {0: 1})
        before_raw, after_raw = before.raw_bytes, after.raw_bytes
        compare_images(before, after)
        self.assertEqual(before.raw_bytes, before_raw)
        self.assertEqual(after.raw_bytes, after_raw)

    def test_top_down_images_are_supported(self):
        before = gray_image(8, 8, bytes(range(64)), top_down=True)
        after = _with_pixel_values(before, {0: 1})
        metrics = compare_images(before, after)
        self.assertEqual(metrics.channel_count, 64)
        self.assertEqual(metrics.changed_channels, 1)
        self.assertEqual(compare_lsb_positions(before, after, [0]), (1, 1, 1.0))


class CompareLsbPositionsTests(unittest.TestCase):
    def test_empty_positions(self):
        before = gray_image(8, 8)
        after = _with_pixel_values(before, {0: 1})
        self.assertEqual(compare_lsb_positions(before, after, []), (0, 0, 0.0))
        self.assertEqual(compare_lsb_positions(before, after, iter(())), (0, 0, 0.0))

    def test_subset_and_error_rate(self):
        before = gray_image(4, 1, bytes((10, 20, 30, 40)))
        after = _with_pixel_values(before, {1: 21, 2: 31})
        self.assertEqual(compare_lsb_positions(before, after, [1, 2]), (2, 2, 1.0))
        self.assertEqual(compare_lsb_positions(before, after, [0, 1]), (1, 2, 0.5))
        self.assertEqual(compare_lsb_positions(before, after, (1, 2, 3)), (2, 3, 2 / 3))
        self.assertEqual(compare_lsb_positions(before, after, range(4)), (2, 4, 0.5))

    def test_positions_follow_logical_index_across_padding(self):
        before = BmpImage(2, 2, PixelFormat.GRAY8, False, 0, 4,
                          bytes((10, 20, 0, 0, 30, 40, 0, 0)))
        after = BmpImage(2, 2, PixelFormat.GRAY8, False, 0, 4,
                         bytes((10, 20, 0, 0, 31, 40, 0, 0)))
        # 逻辑索引 2 对应第二行第一个像素（文件偏移 4），不是偏移 2 的填充。
        self.assertEqual(compare_lsb_positions(before, after, [2]), (1, 1, 1.0))
        self.assertEqual(compare_lsb_positions(before, after, [3]), (0, 1, 0.0))
        self.assertEqual(compare_lsb_positions(before, after, [0, 1]), (0, 2, 0.0))

    def test_duplicate_positions_are_rejected(self):
        before = gray_image(8, 8)
        with self.assertRaises(ValueError):
            compare_lsb_positions(before, before, [2, 2])

    def test_out_of_range_positions_are_rejected(self):
        before = gray_image(8, 8)  # 64 个通道
        for position in (-1, 64, 65):
            with self.subTest(position=position):
                with self.assertRaises(ValueError):
                    compare_lsb_positions(before, before, [position])

    def test_non_integer_positions_are_rejected(self):
        before = gray_image(8, 8)
        for position in (True, 1.0, "1", None):
            with self.subTest(position=position):
                with self.assertRaises(ValueError):
                    compare_lsb_positions(before, before, [position])

    def test_geometry_must_match(self):
        before = gray_image(8, 8)
        after = gray_image(4, 8)
        with self.assertRaises(ValueError):
            compare_lsb_positions(before, after, [0])


class ExportMetricsTests(unittest.TestCase):
    def _records(self):
        return [
            {"mode": "sequential-v1", "seed": 0, "ratio": 0.01,
             "amplitude": 1, "image": "bgr24", "payload_bytes": 118,
             "mse": 0.25, "psnr_db": 54.15, "extraction_ok": False,
             "note": "中文保留"},
            {"mode": "control", "seed": 0, "ratio": 0.0, "amplitude": 0,
             "mse": 0.0, "psnr_db": None, "extraction_ok": True},
        ]

    def test_round_trip_and_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metrics.json"
            records = self._records()
            export_metrics(path, records)
            text = path.read_text(encoding="utf-8")
            self.assertIn("中文保留", text)  # ensure_ascii=False
            self.assertEqual(json.loads(text), records)

    def test_accepts_str_path_and_tuple(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metrics.json"
            export_metrics(str(path), tuple(self._records()))
            self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))), 2)

    def test_nan_and_inf_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(value=value):
                    with self.assertRaises(ValueError):
                        export_metrics(Path(tmp) / "m.json",
                                       [{"psnr_db": value}])

    def test_parent_directory_is_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                export_metrics(Path(tmp) / "missing" / "m.json", [])

    def test_extension_is_not_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "records"
            export_metrics(target, [])
            self.assertTrue(target.is_file())
            self.assertFalse((Path(tmp) / "records.json").exists())
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), [])

    def test_empty_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.json"
            export_metrics(path, [])
            self.assertEqual(path.read_text(encoding="utf-8").strip(), "[]")


if __name__ == "__main__":
    unittest.main()

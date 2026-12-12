"""成员一扩展测试：随机噪声。只使用标准库和共享 BMP 夹具。"""
import math
import random
import unittest
from dataclasses import FrozenInstanceError

from bmp_factory import (
    color_image,
    gray_image,
    make_color_bmp,
    make_gray_bmp,
    row_stride,
)
from lsb_lab import bmp
from lsb_lab.models import BmpImage, PixelFormat
from lsb_lab.noise import NoiseResult, add_random_noise


def _image_with_extra_bytes(width: int, height: int, bit_count: int,
                            *, gap: bytes, trailing: bytes = b"") -> BmpImage:
    """构造像素偏移前有间隔、尾部有附加字节的 BmpImage。"""
    if bit_count == 8:
        raw = make_gray_bmp(width, height, gap=gap, trailing=trailing)
        offset = 54 + 1024 + len(gap)
        pixel_format = PixelFormat.GRAY8
    else:
        raw = make_color_bmp(width, height, gap=gap, trailing=trailing)
        offset = 54 + len(gap)
        pixel_format = PixelFormat.BGR24
    stride = row_stride(width, bit_count)
    return BmpImage(width, height, pixel_format, False, offset, stride, raw)


def _padded_gray(pixels: bytes, width: int = 2, height: int = 2) -> BmpImage:
    """手工构造带行填充的灰度图：per_row=2，row_stride=4。"""
    return BmpImage(width, height, PixelFormat.GRAY8, False, 0, 4, pixels)


class NoiseSemanticsTests(unittest.TestCase):
    def test_ratio_zero_is_identity_but_returns_new_image(self):
        source = gray_image(16, 8)
        result = add_random_noise(source, ratio=0.0, seed=7)
        self.assertIsInstance(result, NoiseResult)
        self.assertIsNot(result.image, source)
        self.assertEqual(result.selected_channels, 0)
        self.assertEqual(result.changed_channels, 0)
        self.assertEqual(result.image.raw_bytes, source.raw_bytes)

    def test_floor_of_carrier_count_times_ratio(self):
        source = gray_image(16, 8)  # 128 个有效通道
        self.assertEqual(source.carrier_count, 128)
        expectations = [(0.0, 0), (0.007, 0), (0.1, 12), (0.5, 64), (1.0, 128)]
        for ratio, expected in expectations:
            with self.subTest(ratio=ratio):
                result = add_random_noise(source, ratio=ratio, seed=1)
                self.assertEqual(result.selected_channels, expected)

    def test_ratio_one_selects_every_channel(self):
        source = color_image(8, 4)  # 96 个通道
        result = add_random_noise(source, ratio=1.0, amplitude=1, seed=0)
        self.assertEqual(result.selected_channels, source.carrier_count)
        self.assertLessEqual(result.changed_channels, result.selected_channels)
        offsets = list(bmp.iter_carrier_offsets(source))
        changed = [offset for offset in offsets
                   if source.raw_bytes[offset] != result.image.raw_bytes[offset]]
        self.assertEqual(len(changed), result.changed_channels)
        self.assertEqual(len(set(changed)), len(changed))

    def test_same_seed_reproduces_exactly(self):
        source = color_image(16, 8)
        first = add_random_noise(source, ratio=0.5, amplitude=3, seed=42)
        second = add_random_noise(source, ratio=0.5, amplitude=3, seed=42)
        self.assertEqual(first.image.raw_bytes, second.image.raw_bytes)
        self.assertEqual(first.selected_channels, second.selected_channels)
        self.assertEqual(first.changed_channels, second.changed_channels)

    def test_different_seed_changes_result(self):
        source = color_image(16, 8)
        first = add_random_noise(source, ratio=0.5, amplitude=3, seed=0)
        second = add_random_noise(source, ratio=0.5, amplitude=3, seed=1)
        self.assertNotEqual(first.image.raw_bytes, second.image.raw_bytes)

    def test_does_not_touch_global_random_state(self):
        source = gray_image(16, 8)
        random.seed(20261124)
        expected = random.random()
        random.seed(20261124)
        add_random_noise(source, ratio=1.0, amplitude=5, seed=0)
        self.assertEqual(random.random(), expected)

    def test_input_image_and_metadata_unchanged(self):
        source = color_image(8, 8)
        before = source.raw_bytes
        result = add_random_noise(source, ratio=1.0, amplitude=4, seed=3)
        self.assertEqual(source.raw_bytes, before)
        self.assertEqual(result.image.width, source.width)
        self.assertEqual(result.image.height, source.height)
        self.assertEqual(result.image.pixel_format, source.pixel_format)
        self.assertEqual(result.image.top_down, source.top_down)
        self.assertEqual(result.image.pixel_offset, source.pixel_offset)
        self.assertEqual(result.image.row_stride, source.row_stride)
        self.assertEqual(len(result.image.raw_bytes), len(before))

    def test_non_pixel_regions_are_preserved(self):
        source = _image_with_extra_bytes(8, 4, 24, gap=b"\xAB" * 9, trailing=b"TAIL")
        result = add_random_noise(source, ratio=1.0, amplitude=6, seed=11)
        start = source.pixel_offset
        end = start + source.row_stride * source.height
        self.assertEqual(result.image.raw_bytes[:start], source.raw_bytes[:start])
        self.assertEqual(result.image.raw_bytes[end:], source.raw_bytes[end:])

    def test_gray_palette_is_preserved(self):
        source = gray_image(8, 4)
        result = add_random_noise(source, ratio=1.0, amplitude=2, seed=5)
        self.assertEqual(result.image.raw_bytes[54:1078], source.raw_bytes[54:1078])

    def test_row_padding_is_preserved(self):
        pixels = bytes(16)  # 2x2，每行两个有效通道 + 两个填充
        source = _padded_gray(pixels)
        result = add_random_noise(source, ratio=1.0, amplitude=1, seed=0)
        for offset in (2, 3, 6, 7):
            self.assertEqual(result.image.raw_bytes[offset], 0)
        changed = [offset for offset in (0, 1, 4, 5)
                   if result.image.raw_bytes[offset] != 0]
        self.assertEqual(result.changed_channels, len(changed))

    def test_only_selected_offsets_change(self):
        source = color_image(16, 8)
        result = add_random_noise(source, ratio=0.25, amplitude=2, seed=9)
        offsets = list(bmp.iter_carrier_offsets(source))
        channel_offsets = set(offsets)
        diffs = [offset for offset in range(len(source.raw_bytes))
                 if source.raw_bytes[offset] != result.image.raw_bytes[offset]]
        for offset in diffs:
            self.assertIn(offset, channel_offsets)
            delta = abs(source.raw_bytes[offset] - result.image.raw_bytes[offset])
            self.assertLessEqual(delta, 2)
        self.assertEqual(len(diffs), result.changed_channels)
        self.assertLessEqual(result.changed_channels, result.selected_channels)

    def test_amplitude_one_changes_by_exactly_one(self):
        source = color_image(16, 8)
        result = add_random_noise(source, ratio=1.0, amplitude=1, seed=2)
        for offset in bmp.iter_carrier_offsets(source):
            delta = abs(source.raw_bytes[offset] - result.image.raw_bytes[offset])
            self.assertLessEqual(delta, 1)

    def test_amplitude_five_is_not_just_lsb_flipping(self):
        source = gray_image(32, 32)
        result = add_random_noise(source, ratio=1.0, amplitude=5, seed=0)
        deltas = [abs(source.raw_bytes[offset] - result.image.raw_bytes[offset])
                  for offset in bmp.iter_carrier_offsets(source)]
        self.assertGreater(max(deltas), 1)

    def test_boundary_pixels_are_clipped_and_counted_separately(self):
        source = gray_image(4, 1, bytes((0, 255, 100, 200)))
        result = add_random_noise(source, ratio=1.0, amplitude=10, seed=0)
        offsets = list(bmp.iter_carrier_offsets(source))
        zero, full, mid_low, mid_high = (result.image.raw_bytes[offset]
                                         for offset in offsets)
        self.assertIn(zero, {0, *range(1, 11)})
        self.assertIn(full, {255, *range(245, 255)})
        self.assertIn(mid_low, range(90, 111))
        self.assertNotEqual(mid_low, 100)
        self.assertIn(mid_high, range(190, 211))
        self.assertNotEqual(mid_high, 200)
        self.assertLessEqual(result.changed_channels, result.selected_channels)

    def test_max_amplitude_respects_byte_range(self):
        source = gray_image(8, 8, bytes(range(64)))
        result = add_random_noise(source, ratio=1.0, amplitude=255, seed=0)
        for offset in bmp.iter_carrier_offsets(source):
            self.assertIn(result.image.raw_bytes[offset], range(256))

    def test_negative_height_image_supported(self):
        source = color_image(8, 4, top_down=True)
        result = add_random_noise(source, ratio=1.0, amplitude=3, seed=4)
        self.assertTrue(result.image.top_down)
        self.assertEqual(result.selected_channels, source.carrier_count)
        self.assertNotEqual(result.image.raw_bytes, source.raw_bytes)

    def test_result_is_frozen(self):
        result = add_random_noise(gray_image(8, 8), ratio=0.5)
        with self.assertRaises(FrozenInstanceError):
            result.selected_channels = 0


class NoiseParameterTests(unittest.TestCase):
    def test_invalid_ratio(self):
        source = gray_image(8, 8)
        for ratio in (-0.01, 1.01, math.nan, math.inf, -math.inf, True,
                      False, "0.5", None):
            with self.subTest(ratio=ratio):
                with self.assertRaises(ValueError):
                    add_random_noise(source, ratio=ratio)

    def test_invalid_amplitude(self):
        source = gray_image(8, 8)
        for amplitude in (0, 256, -1, 1.5, True, "1", None):
            with self.subTest(amplitude=amplitude):
                with self.assertRaises(ValueError):
                    add_random_noise(source, ratio=0.5, amplitude=amplitude)

    def test_boundary_values_are_accepted(self):
        source = gray_image(8, 8)
        for ratio, amplitude in ((0.0, 1), (1.0, 255), (0.5, 1), (0.5, 255)):
            with self.subTest(ratio=ratio, amplitude=amplitude):
                result = add_random_noise(source, ratio=ratio, amplitude=amplitude)
                self.assertEqual(result.selected_channels,
                                 math.floor(source.carrier_count * ratio))


if __name__ == "__main__":
    unittest.main()

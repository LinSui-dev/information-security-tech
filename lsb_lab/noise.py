"""成员一实现：随机噪声（必做扩展）。

接口与语义以 docs/extensions-assignment.md 为准；只使用标准库，像素遍历复用
bmp.iter_carrier_offsets，不重新解析 BMP，也不引入任何图片处理库。

本模块只把噪声叠加到有效像素通道的最低位附近（幅度由 amplitude 控制），
绝不修改头部、调色板、行填充、间隔或尾部字节，也不修改输入 BmpImage。
"""
from __future__ import annotations

import math
import numbers
import random
from dataclasses import dataclass, replace

from . import bmp
from .models import BmpImage

__all__ = ["NoiseResult", "add_random_noise"]

_MAX_AMPLITUDE = 255


@dataclass(frozen=True)
class NoiseResult:
    """一次加噪的结果。

    selected_channels：按 floor(carrier_count × ratio) 选中的通道数。
    changed_channels：裁剪后字节值实际发生变化的通道数；边界像素（0 或 255）
    可能因裁剪而保持不变，因此该值可以小于 selected_channels。
    """

    image: BmpImage
    selected_channels: int
    changed_channels: int


def _check_ratio(ratio: float) -> float:
    """ratio 必须是 [0, 1] 内的有限实数；bool 不视为数值。"""
    if isinstance(ratio, bool) or not isinstance(ratio, numbers.Real):
        raise ValueError("ratio 必须是 [0, 1] 内的有限实数")
    value = float(ratio)
    if not math.isfinite(value) or value < 0.0 or value > 1.0:
        raise ValueError(f"ratio={ratio!r} 不是 [0, 1] 内的有限实数")
    return value


def _check_amplitude(amplitude: int) -> int:
    """amplitude 必须是 1～255 的整数；bool 不视为整数。"""
    if isinstance(amplitude, bool) or not isinstance(amplitude, int):
        raise ValueError("amplitude 必须是 1～255 的整数")
    if amplitude < 1 or amplitude > _MAX_AMPLITUDE:
        raise ValueError(f"amplitude={amplitude} 不在 1～255 范围内")
    return amplitude


def add_random_noise(image: BmpImage, *, ratio: float,
                     amplitude: int = 1, seed: int = 0) -> NoiseResult:
    """按比例随机选择有效像素通道，叠加非零均匀整数扰动并裁剪到 [0, 255]。

    - 位置按逻辑通道索引无放回抽样：使用局部 random.Random(seed)，不污染全局
      随机状态；种子只用于复现实验，不代表密码学安全。
    - 每个选中通道独立取 [-amplitude, amplitude] 内不含 0 的均匀整数扰动，再
      裁剪到 [0, 255]；边界处可能不改变，分别报告选中数与实际改变数。
    - 返回新 BmpImage，输入对象与非像素区（头部、调色板、行填充、间隔、尾部）
      保持不变。只改动选中通道，绝不只是翻转 LSB。
    """
    ratio_value = _check_ratio(ratio)
    amplitude_value = _check_amplitude(amplitude)

    total = image.carrier_count
    selected = math.floor(total * ratio_value)

    rng = random.Random(seed)
    # 逻辑索引 -> 文件偏移；顺序与 bmp.iter_carrier_offsets 完全一致。
    offsets = list(bmp.iter_carrier_offsets(image))
    positions = rng.sample(range(total), selected)

    data = bytearray(image.raw_bytes)
    changed = 0
    for position in positions:
        offset = offsets[position]
        old = data[offset]
        delta = 0
        while delta == 0:  # 均匀取 [-a, a] 且排除 0
            delta = rng.randint(-amplitude_value, amplitude_value)
        value = old + delta
        if value < 0:
            value = 0
        elif value > 255:
            value = 255
        if value != old:
            data[offset] = value
            changed += 1

    return NoiseResult(replace(image, raw_bytes=bytes(data)), selected, changed)

"""成员一实现：像素/位置对比指标与 JSON 导出（必做扩展）。

公开接口见 docs/extensions-assignment.md：
- compare_images：整幅有效像素通道的 MSE/PSNR/LSB 统计；
- compare_lsb_positions：按逻辑通道索引统计指定位置（如 v1 帧头/正文）的 LSB；
- export_metrics：UTF-8 JSON 导出，供实验复现。

本模块只读取原始字节，不修改输入图，也不依赖 keyed_stego。文件末尾的
``python -m lsb_lab.analysis`` 入口用已完成的顺序 LSB v1 做真实磁盘噪声实验，
导入本模块不会执行实验。算法成功率在实验脚本中调用 stego.extract_text 得出。
"""
from __future__ import annotations

import json
import math
import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import bmp
from .models import BmpImage, PixelFormat

__all__ = [
    "ComparisonMetrics",
    "compare_images",
    "compare_lsb_positions",
    "export_metrics",
]

_MAX_CHANNEL = 255
_MAX_SQUARE = _MAX_CHANNEL * _MAX_CHANNEL


@dataclass(frozen=True)
class ComparisonMetrics:
    """两幅同几何图像的有效通道对比结果。

    mse 的分母是有效通道数；psnr_db 为 10×log10(255²/MSE)，MSE=0 时为 None
    （表示正无穷，便于严格 JSON 导出）。lsb_error_rate 是全图有效通道的 LSB
    不同数量/通道数，不能当作正文位错误率。
    """

    channel_count: int
    changed_channels: int
    mse: float
    psnr_db: float | None
    lsb_error_count: int
    lsb_error_rate: float


def _check_same_geometry(before: BmpImage, after: BmpImage) -> None:
    """宽、高、位深与 top_down 必须一致；不做裁剪、对齐或格式转换。"""
    if (before.width != after.width
            or before.height != after.height
            or before.pixel_format is not after.pixel_format
            or before.top_down != after.top_down):
        raise ValueError(
            "图像几何不一致："
            f"{before.width}x{before.height}/{before.pixel_format.name}/"
            f"top_down={before.top_down} 与 "
            f"{after.width}x{after.height}/{after.pixel_format.name}/"
            f"top_down={after.top_down}")


def _channel_bytes(image: BmpImage) -> bytes:
    """按文件行顺序拼接有效通道字节，忽略行填充、头部、调色板和尾部。"""
    per_row = image.width * image.channel_count
    rows = []
    for row in range(image.height):
        start = image.pixel_offset + row * image.row_stride
        rows.append(image.raw_bytes[start:start + per_row])
    return b"".join(rows)


def _logical_offset(image: BmpImage, position: int) -> int:
    """逻辑通道索引 -> 文件偏移，与 bmp.iter_carrier_offsets 的映射一致。"""
    per_row = image.width * image.channel_count
    row, column = divmod(position, per_row)
    return image.pixel_offset + row * image.row_stride + column


def compare_images(before: BmpImage, after: BmpImage) -> ComparisonMetrics:
    """比较整幅有效像素通道；两图各自按自己的 pixel_offset 读取。"""
    _check_same_geometry(before, after)
    left = _channel_bytes(before)
    right = _channel_bytes(after)
    channel_count = len(left)

    changed = 0
    squared_error = 0
    lsb_errors = 0
    for old, new in zip(left, right):  # 几何一致，长度必然相同
        if old != new:
            changed += 1
            delta = old - new
            squared_error += delta * delta
        lsb_errors += (old ^ new) & 1

    mse = squared_error / channel_count
    psnr = None if mse == 0.0 else 10.0 * math.log10(_MAX_SQUARE / mse)
    return ComparisonMetrics(channel_count, changed, mse, psnr,
                             lsb_errors, lsb_errors / channel_count)


def compare_lsb_positions(before: BmpImage, after: BmpImage,
                          positions: Iterable[int]) -> tuple[int, int, float]:
    """统计指定逻辑通道索引的 LSB 差异，返回 (错误位数, 比较位数, 错误率)。

    positions 是 0～carrier_count-1 的逻辑通道索引（不是文件偏移），必须唯一且
    合法；空集合返回 (0, 0, 0.0)。图像兼容条件与 compare_images 相同。
    """
    _check_same_geometry(before, after)
    total = before.carrier_count

    seen: set[int] = set()
    indexes: list[int] = []
    for position in positions:
        if isinstance(position, bool) or not isinstance(position, int):
            raise ValueError("positions 必须是整数逻辑通道索引")
        if position < 0 or position >= total:
            raise ValueError(f"逻辑通道索引 {position} 超出 0～{total - 1}")
        if position in seen:
            raise ValueError(f"逻辑通道索引 {position} 重复")
        seen.add(position)
        indexes.append(position)

    if not indexes:
        return (0, 0, 0.0)

    errors = 0
    for position in indexes:
        old = before.raw_bytes[_logical_offset(before, position)]
        new = after.raw_bytes[_logical_offset(after, position)]
        errors += (old ^ new) & 1
    compared = len(indexes)
    return (errors, compared, errors / compared)


def export_metrics(path: str | Path, records: Sequence[dict]) -> None:
    """把调用者提供的记录写成 UTF-8 JSON。

    使用 ensure_ascii=False、allow_nan=False；不创建父目录、不添加扩展名。
    记录中应包含调用者注明的模式、种子、ratio、amplitude、图像类型、正文长度
    及提取是否成功；数据库与隐藏明文不写入。
    """
    text = json.dumps(list(records), ensure_ascii=False, allow_nan=False, indent=2)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text + "\n")


# ---------------------------------------------------------------------------
# 实验入口：python -m lsb_lab.analysis
# ---------------------------------------------------------------------------

_EXPERIMENT_TEXT = ("LSB 噪声实验：中文正文与 ASCII 混排，用于观察提取稳定性。\n"
                    "Second line for round-trip comparison.")
_FILE_HEADER = struct.Struct("<2sIHHI")
_INFO_HEADER = struct.Struct("<IiiHHIIiiII")
_COLOR_OFFSET = 54


def _pixels(bit_count: int, width: int, height: int) -> bytes:
    """确定性平滑渐变，肉眼可用于观察噪声（不是课程提供的图片）。"""
    if bit_count == 8:
        return bytes(((x + y) // 2) & 0xFF for y in range(height) for x in range(width))
    out = bytearray()
    for y in range(height):
        for x in range(width):
            out += bytes((x & 0xFF, y & 0xFF, ((x + y) // 2) & 0xFF))
    return bytes(out)


def _carrier(bit_count: int, width: int = 512, height: int = 512) -> BmpImage:
    """构造内存中的合法 BMP（宽为 4 的倍数，文件序自下而上）。"""
    pixels = _pixels(bit_count, width, height)
    stride = ((width * bit_count + 31) // 32) * 4
    palette = (b"".join(bytes((i, i, i, 0)) for i in range(256))
               if bit_count == 8 else b"")
    offset = _COLOR_OFFSET + len(palette)
    info = _INFO_HEADER.pack(40, width, height, 1, bit_count, 0,
                             stride * height, 0, 0, 256 if bit_count == 8 else 0, 0)
    header = _FILE_HEADER.pack(b"BM", offset + len(pixels), 0, 0, offset)
    pixel_format = PixelFormat.GRAY8 if bit_count == 8 else PixelFormat.BGR24
    return BmpImage(width, height, pixel_format, False, offset, stride,
                    header + info + palette + pixels)


def _try_extract(image: BmpImage) -> tuple[bool, str | None, str | None]:
    """真实提取：失败必须由 InvalidPayloadError 明确给出。"""
    from . import stego
    from .errors import InvalidPayloadError

    try:
        result = stego.extract_text(image)
    except InvalidPayloadError as exc:
        return False, None, str(exc)
    return True, result.text, None


def _run_experiment() -> list[dict]:
    """真实磁盘往返的噪声实验；输出到 output/noise/，返回记录列表。"""
    from . import contracts

    output = Path(__file__).resolve().parents[1] / "output" / "noise"
    output.mkdir(parents=True, exist_ok=True)

    payload = _EXPERIMENT_TEXT.encode("utf-8")
    frame_bits = (contracts.HEADER_BYTES + len(payload)) * 8
    header_positions = range(contracts.HEADER_BYTES * 8)
    body_positions = range(contracts.HEADER_BYTES * 8, frame_bits)
    frame_positions = range(frame_bits)

    cases = [
        ("bgr24", 24, "A", (0.01, 0.05, 0.10), 1),
        ("gray8", 8, "A", (0.01, 0.05, 0.10), 1),
        # 补充组：低于 1% 时仍可能出现"恰好未命中帧位置"的偶然成功。
        ("bgr24", 24, "B", (0.0005,), 1),
    ]
    records: list[dict] = []
    rows: list[str] = []
    seen_controls: set[str] = set()

    for label, bit_count, group, ratios, amplitude in cases:
        carrier = _carrier(bit_count)
        carrier_path = output / f"carrier-{label}.bmp"
        bmp.save_bmp(carrier, carrier_path)
        carrier = bmp.load_bmp(carrier_path)  # 真实磁盘基线

        stego_image = _embed_for_experiment(carrier)
        stego_path = output / f"stego-{label}.bmp"
        bmp.save_bmp(stego_image, stego_path)
        stego_disk = bmp.load_bmp(stego_path)

        capacity = contracts.capacity_for(stego_disk)
        check_ok, extracted, error = _try_extract(stego_disk)
        if not check_ok or extracted != _EXPERIMENT_TEXT:
            raise RuntimeError(f"基线提取失败：{error}")

        base = {
            "mode": "sequential-lsb-v1",
            "image": label,
            "width": stego_disk.width,
            "height": stego_disk.height,
            "top_down": stego_disk.top_down,
            "payload_bytes": len(payload),
            "capacity_bytes": capacity.max_payload_bytes,
        }
        if label not in seen_controls:
            seen_controls.add(label)
            metrics = compare_images(stego_disk, stego_disk)
            records.append({
                **base, "group": "control", "ratio": 0.0, "amplitude": 0,
                "seed": 0, "selected_channels": 0, "changed_channels": 0,
                "mse": metrics.mse, "psnr_db": metrics.psnr_db,
                "whole_lsb_error_rate": metrics.lsb_error_rate,
                "frame_lsb_error_rate": 0.0,
                "header_lsb_error_rate": 0.0,
                "body_lsb_error_rate": 0.0,
                "extraction_ok": True, "extracted_matches": True,
                "extraction_error": None,
            })
            rows.append(
                f"| control | {label} | 0 | 0 | 0 | 0 | 0.0 | - | 0.0 | 0.0 | ok |")

        for ratio in ratios:
            for seed in range(5):
                noisy = _add_noise_for_experiment(
                    stego_disk, ratio=ratio, amplitude=amplitude, seed=seed)
                noisy_path = output / f"noisy-{label}-r{ratio:g}-s{seed}.bmp"
                bmp.save_bmp(noisy.image, noisy_path)
                noisy_disk = bmp.load_bmp(noisy_path)

                metrics = compare_images(stego_disk, noisy_disk)
                frame = _rate(stego_disk, noisy_disk, frame_positions)
                header = _rate(stego_disk, noisy_disk, header_positions)
                body = _rate(stego_disk, noisy_disk, body_positions)
                ok, text, error = _try_extract(noisy_disk)
                matches = bool(ok and text == _EXPERIMENT_TEXT)

                records.append({
                    **base, "group": group, "ratio": ratio,
                    "amplitude": amplitude, "seed": seed,
                    "selected_channels": noisy.selected_channels,
                    "changed_channels": noisy.changed_channels,
                    "mse": metrics.mse, "psnr_db": metrics.psnr_db,
                    "whole_lsb_error_rate": metrics.lsb_error_rate,
                    "frame_lsb_error_rate": frame,
                    "header_lsb_error_rate": header,
                    "body_lsb_error_rate": body,
                    "extraction_ok": ok, "extracted_matches": matches,
                    "extraction_error": error,
                })
                status = "ok" if matches else ("extracted-mismatch" if ok else "failed")
                rows.append(
                    f"| {group} | {label} | {ratio:g} | {seed} | "
                    f"{noisy.selected_channels} | {noisy.changed_channels} | "
                    f"{metrics.mse:.6f} | "
                    f"{'-' if metrics.psnr_db is None else f'{metrics.psnr_db:.3f}'} | "
                    f"{metrics.lsb_error_rate:.6f} | {frame:.6f} | {status} |")

                if label == "bgr24" and ratio == 0.10 and seed == 0:
                    # 预览核对：保存 10% 噪声样本的 PPM，供肉眼检查噪点分布。
                    preview = bmp.to_preview(noisy_disk)
                    (output / "preview-noisy-bgr24-r10-s0.ppm").write_bytes(
                        preview.ppm_bytes)

    export_metrics(output / "metrics.json", records)

    summary = "\n".join([
        "# 噪声实验结果（自动生成）",
        "",
        f"正文长度 {len(payload)} 字节；帧占 {frame_bits} 个载体位。",
        "",
        "| 组 | 图像 | ratio | seed | 选中通道 | 改变通道 | MSE | PSNR(dB) | 全图 LSB 错误率 | 帧位置 LSB 错误率 | 提取 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        *rows,
        "",
    ])
    (output / "summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    print(f"记录已写入：{output / 'metrics.json'}")
    return records


def _embed_for_experiment(image: BmpImage) -> BmpImage:
    """延迟导入 stego，避免模块导入期把算法模块拉进依赖链。"""
    from . import stego
    return stego.embed_text(image, _EXPERIMENT_TEXT)


def _add_noise_for_experiment(image: BmpImage, *, ratio: float,
                              amplitude: int, seed: int):
    """延迟导入 noise，保持 analysis 的公共接口只依赖 bmp/models。"""
    from .noise import add_random_noise
    return add_random_noise(image, ratio=ratio, amplitude=amplitude, seed=seed)


def _rate(before: BmpImage, after: BmpImage, positions: Iterable[int]) -> float:
    return compare_lsb_positions(before, after, positions)[2]


def main() -> int:
    _run_experiment()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

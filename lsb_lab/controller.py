"""会话控制器：失败时不提交状态变更。"""
from dataclasses import replace
from pathlib import Path
import struct
from . import bmp, keyed_stego, stego
from .analysis import compare_images
from .contracts import capacity_for
from .errors import InvalidBmpError, InvalidPayloadError, LabError, UnsupportedBmpError
from .models import SessionState, Capacity, ExtractionResult, PreviewData
from .noise import add_random_noise


class LabController:
    def __init__(self) -> None:
        self.state = SessionState()
        self.clean_state = None

    def open_source(self, path: str | Path) -> Capacity:
        image = bmp.load_bmp(path)
        capacity = capacity_for(image)
        self.state = SessionState(source=image, source_path=Path(path).resolve())
        self.clean_state = None
        return capacity

    def set_input_text(self, text: str) -> None:
        if text != self.state.input_text:
            self.clean_state = None
            self.state = replace(self.state, input_text=text, stego=None, dirty=False)

    def embed(self, text: str, *, key: str | None = None) -> None:
        if self.state.source is None:
            raise LabError("请先打开原图")
        image = (stego.embed_text(self.state.source, text) if key is None else
                 keyed_stego.embed_text(self.state.source, text, key=key))
        self.state = replace(self.state, stego=image, input_text=text, dirty=True,
                             extracted_text="", extracted_image=None, extracted_path=None)
        self.clean_state = None

    def save_stego(self, path: str | Path) -> None:
        if self.state.stego is None:
            raise LabError("请先嵌入信息")
        target = Path(path).resolve()
        source = self.state.source_path
        if source is not None and (target == source or
                (target.exists() and source.exists() and target.samefile(source))):
            raise LabError("不能覆盖原图，请选择其他保存路径")
        bmp.save_bmp(self.state.stego, target)
        self.state = replace(self.state, dirty=False)

    def extract_from(self, path: str | Path, *, key: str | None = None) -> ExtractionResult:
        path = Path(path)
        mode = "顺序 LSB" if key is None else "带密钥 LSB"
        context = f"文件：{path.name}\n提取模式：{mode}"
        try:
            image = bmp.load_bmp(path)
        except (InvalidBmpError, UnsupportedBmpError) as exc:
            details = ""
            recommendation = "请确认文件为实验支持的未压缩 8 位灰度或 24 位真彩 BMP。"
            try:
                with path.open("rb") as stream:
                    header = stream.read(54)
                if header.startswith(b"BM") and len(header) >= 54:
                    size, width, height, _, depth, compression = struct.unpack_from("<IiiHHI", header, 14)
                    if size >= 40:
                        details = f"\nBMP 文件头：{width} × {abs(height)}，{depth} 位，压缩字段 {compression}"
                        if depth == 32:
                            recommendation = "请从裁剪结果另存为 24 位位图，保持裁后尺寸和 RGB 值。宽度需为 4 的倍数，再尝试提取。"
            except OSError:
                pass
            raise type(exc)(f"{context}{details}\n\n失败阶段：BMP 读取\n原因：{exc}\n"
                            f"程序尚未读取隐藏信息。{recommendation}") from exc
        try:
            result = self._extract(image, key)
        except InvalidPayloadError as exc:
            reason = str(exc)
            if "标记" in reason:
                advice = "文件已通过 BMP 校验，但读出的隐藏帧头无法识别。"
            elif key is not None:
                advice = "请用原密钥和未经处理的载体做对照。像素变化也可能导致校验失败。"
            else:
                advice = "请用相同模式提取未经处理的载体，对照检查帧头和正文是否在处理后受损。"
            raise InvalidPayloadError(
                f"{context}\n图片：{image.width} × {image.height}，{image.pixel_format.value} 位，"
                f"{len(image.raw_bytes):,} 字节\n\n失败阶段：LSB 提取\n原因：{reason}\n{advice}"
            ) from exc
        self.state = replace(self.state, extracted_image=image,
                             extracted_path=Path(path).resolve(), extracted_text=result.text,
                             stego=None, dirty=False)
        self.clean_state = None
        return result

    @staticmethod
    def _extract(image, key):
        return (stego.extract_text(image) if key is None else
                keyed_stego.extract_text(image, key=key))

    def apply_noise(self, *, ratio: float, amplitude: int, seed: int,
                    key: str | None = None) -> str:
        carrier = (self.clean_state or self.state).stego
        if carrier is None:
            raise LabError("请先嵌入信息，再对载体添加噪声")
        noisy = add_random_noise(carrier, ratio=ratio, amplitude=amplitude, seed=seed)
        metrics = compare_images(carrier, noisy.image)
        try:
            result = self._extract(noisy.image, key)
            text = result.text
            outcome = "提取成功，原文一致" if text == self.state.input_text else "提取结果与原文不同"
        except InvalidPayloadError as exc:
            text = ""
            outcome = f"提取失败：{exc}"
        self.clean_state = self.clean_state or self.state
        self.state = replace(self.state, stego=noisy.image, dirty=True, extracted_text=text)
        psnr = "∞" if metrics.psnr_db is None else f"{metrics.psnr_db:.2f}"
        return (f"噪声选中 {noisy.selected_channels} 个通道，改变 {noisy.changed_channels} 个 · "
                f"PSNR {psnr} dB · 全图 LSB 错误率 {metrics.lsb_error_rate:.2%}\n{outcome}")

    def restore_clean(self):
        if self.clean_state is not None:
            self.state = self.clean_state
            self.clean_state = None

    def get_source_preview(self) -> PreviewData | None:
        return bmp.to_preview(self.state.source) if self.state.source is not None else None

    def get_result_preview(self) -> PreviewData | None:
        image = self.state.stego or self.state.extracted_image
        return bmp.to_preview(image) if image is not None else None

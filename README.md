# LSB 信息隐藏课程实验

使用 Python 3.11+，仅需标准库。支持未压缩的 8 位标准灰度 BMP 和 24 位真彩 BMP，宽高不超过 512，宽度为 4 的倍数。

## 基础实验

在仓库根目录运行：

    python -m lsb_lab.ui

点击“添加图片”并选择 [真彩样图](samples/color.bmp) 或 [灰度样图](samples/gray.bmp)，输入文本，点击“嵌入文本”并另存 BMP。再用“打开载体”提取文本，核对原文。容量以 UTF-8 字节计。图形界面需要 Tkinter 和桌面环境。

## 随机噪声

嵌入后点击“保存载体”保留对照图。设置噪声百分比、幅度和种子，点击“加噪并提取”。右侧显示加噪载体，下方显示通道变化、PSNR、全图 LSB 错误率和提取结果。每次都从未加噪载体开始。“保存加噪图片”可单独保存实验结果，“恢复未加噪载体”可回到对照图。

批量复现实验仍可运行：

    python -m lsb_lab.analysis

运行后将样图、统计数据和汇总写入 output/noise/。参数和结果见 [噪声实验记录](docs/noise-experiment.md)。

## 带密钥随机间隔 LSB

在界面勾选“带密钥模式”，填写密钥后嵌入并另存。重新打开载体提取时，选用相同模式并输入相同密钥。加噪后也按界面当前选择的模式和密钥尝试提取。

也可以在仓库根目录执行以下 PowerShell 示例：

    @'
    from pathlib import Path
    from lsb_lab import bmp, keyed_stego

    source = bmp.load_bmp("samples/color.bmp")
    path = Path("output/keyed-demo.bmp")
    path.parent.mkdir(exist_ok=True)
    key = "course-demo-key"
    message = "Keyed LSB demo"
    print(keyed_stego.capacity_for_keyed(source).max_payload_bytes)
    bmp.save_bmp(keyed_stego.embed_text(source, message, key=key), path)
    result = keyed_stego.extract_text(bmp.load_bmp(path), key=key)
    assert result.text == message
    print(result.text)
    '@ | python -

协议及验证见 [带密钥实验文档](docs/keyed-stego.md)。

## JPEG 与剪裁

先确认顺序模式生成的载体能正确提取。JPEG 实验用 Windows「画图」将载体另存为 JPEG，重新打开 JPEG 并另存为 24 位 BMP，再尝试提取。剪裁实验可用同一未压缩载体分别制作左右剪裁样本，保持宽度为 4 的倍数，再比较提取结果。[详细步骤](docs/report-guide.md)

## 测试与文档

    python -m unittest discover -s tests -v

全量测试包含 Tkinter 控件测试，需要图形桌面。

- [架构和协议](docs/architecture.md)
- [联调细则](docs/integration.md)
- [基础验证记录](docs/validation.md)
- [样图说明](samples/README.md)
- [实验报告](docs/LSB信息隐藏实验报告.docx)

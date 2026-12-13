"""Tkinter 基础功能界面；导入本模块不创建窗口。"""
import tkinter as tk
import sys
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from .controller import LabController
from .contracts import capacity_for
from .keyed_stego import capacity_for_keyed
from .errors import LabError


class LabApp(ttk.Frame):
    def __init__(self, master: tk.Tk, controller: LabController | None = None):
        super().__init__(master, padding=10)
        self.controller = controller or LabController()
        self._refreshing = False
        self._images = {}
        self._displayed = {}
        self.pack(fill="both", expand=True)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        master.title("LSB 信息隐藏实验")
        master.protocol("WM_DELETE_WINDOW", self.close)
        toolbar = ttk.Frame(self)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        toolbar.columnconfigure((0, 1), weight=1, uniform="actions")
        left = ttk.Frame(toolbar)
        left.grid(row=0, column=0, sticky="ew")
        right = ttk.Frame(toolbar)
        right.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        ttk.Button(left, text="添加图片", command=self.open_source).pack(side="left")
        self.embed_button = ttk.Button(left, text="嵌入文本", command=self.embed)
        self.embed_button.pack(side="left", padx=4)
        self.save_button = ttk.Button(left, text="保存载体", command=self.save)
        self.save_button.pack(side="left", padx=4)
        ttk.Button(right, text="打开载体", command=self.extract).pack(side="left")
        settings = ttk.Frame(self)
        settings.grid(row=1, column=0, sticky="e", pady=(0, 6))
        self.keyed = tk.BooleanVar(self, False)
        self.key = tk.StringVar(self)
        ttk.Checkbutton(settings, text="带密钥模式", variable=self.keyed,
                        command=self.refresh).pack(side="left", padx=4)
        self.key_entry = ttk.Entry(settings, textvariable=self.key, show="*", width=16)
        self.key_entry.pack(side="left")
        self.key.trace_add("write", lambda *_: self.refresh())
        self.mode_hint = ttk.Label(right, foreground="#155982")
        self.mode_hint.pack(side="left", padx=10)
        self.capacity_label = ttk.Label(self, foreground="#155982")
        self.capacity_label.grid(row=1, column=0, sticky="w", pady=(0, 8))
        pictures = ttk.Frame(self)
        pictures.grid(row=2, column=0, sticky="nsew")
        pictures.columnconfigure((0, 1), weight=1, uniform="pictures")
        pictures.rowconfigure(0, weight=1)
        self.source_frame = ttk.LabelFrame(pictures, text="原图", padding=5)
        self.result_frame = ttk.LabelFrame(pictures, text="结果", padding=5)
        self.source_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.result_frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.source_canvas = self._canvas(self.source_frame)
        self.result_canvas = self._canvas(self.result_frame)
        text_area = ttk.Frame(self)
        text_area.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        text_area.columnconfigure((0, 1), weight=1, uniform="texts")
        ttk.Label(text_area, text="待嵌入文本 · UTF-8").grid(row=0, column=0, sticky="w")
        ttk.Label(text_area, text="提取结果（只读）").grid(row=0, column=1, sticky="w")
        input_frame = ttk.Frame(text_area)
        output_frame = ttk.Frame(text_area)
        input_frame.grid(row=1, column=0, sticky="ew", padx=(0, 5))
        output_frame.grid(row=1, column=1, sticky="ew", padx=(5, 0))
        self.input = tk.Text(input_frame, height=4, width=1, wrap="word", undo=True, padx=6, pady=4)
        self.output = tk.Text(output_frame, height=4, width=1, wrap="word", state="disabled", padx=6, pady=4)
        for frame, widget in ((input_frame, self.input), (output_frame, self.output)):
            scrollbar = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
            widget.configure(yscrollcommand=scrollbar.set)
            scrollbar.pack(side="right", fill="y")
            widget.pack(side="left", fill="x", expand=True)
        self.input.bind("<<Modified>>", self._input_changed)
        self.status = ttk.Label(self, foreground="#145278", anchor="w",
                                text="添加图片后可嵌入文本，打开载体即可提取。")
        noise_bar = ttk.Frame(self)
        noise_bar.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.noise_values = []
        for label, default in (("噪声 %", "5"), ("幅度", "1"), ("种子", "0")):
            ttk.Label(noise_bar, text=label).pack(side="left", padx=(0, 4))
            value = tk.StringVar(self, default)
            self.noise_values.append(value)
            ttk.Entry(noise_bar, textvariable=value, width=7).pack(side="left", padx=(0, 10))
        self.noise_button = ttk.Button(noise_bar, text="加噪并提取", command=self.apply_noise)
        self.noise_button.pack(side="left")
        self.restore_button = ttk.Button(noise_bar, text="恢复未加噪载体", command=self.restore)
        self.restore_button.pack(side="left", padx=6)
        self.noisy_save = ttk.Button(noise_bar, text="保存加噪图片", padding=(12, 3), command=self.save)
        self.noisy_save.pack(side="left")
        self.status.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        self.status.bind("<Configure>", lambda e: self.status.configure(wraplength=max(100, e.width-8)))
        self.refresh()

    def _canvas(self, parent):
        canvas = tk.Canvas(parent, width=1, height=1, background="#eeeeee", highlightthickness=0)
        canvas.bind("<Configure>", lambda event: self._center_placeholder(canvas))
        xbar = ttk.Scrollbar(parent, orient="horizontal", command=canvas.xview)
        ybar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        xbar.grid(row=1, column=0, sticky="ew")
        ybar.grid(row=0, column=1, sticky="ns")
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        return canvas

    def _center_placeholder(self, canvas):
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if canvas.find_withtag("photo"):
            photo = self._images["source" if canvas is self.source_canvas else "result"]
            canvas.coords("photo", max(0, (w-photo.width())//2), max(0, (h-photo.height())//2))
            canvas.configure(scrollregion=(0, 0, max(w, photo.width()), max(h, photo.height())))
        if canvas.find_withtag("placeholder"):
            canvas.coords("placeholder", canvas.winfo_width() / 2, canvas.winfo_height() / 2)

    def _confirm_discard(self):
        clean = self.controller.clean_state
        return not (self.controller.state.dirty or (clean and clean.dirty)) or messagebox.askokcancel(
            "未保存的载体", "继续将丢弃未保存的嵌入结果。是否继续？", parent=self.winfo_toplevel())

    def _run(self, operation, success):
        try:
            result = operation()
        except (LabError, OSError, ValueError) as exc:
            messagebox.showerror("操作失败", str(exc), parent=self.winfo_toplevel())
            return False
        self.refresh()
        self.status.configure(text=result if isinstance(result, str) else success)
        return True

    def _replace_text(self, widget, text, readonly=False):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        if readonly:
            widget.configure(state="disabled")

    def _input_changed(self, event=None):
        if self._refreshing or not self.input.edit_modified():
            return
        self.input.edit_modified(False)
        text = self.input.get("1.0", "end-1c")
        if text == self.controller.state.input_text:
            return
        if not self._confirm_discard():
            self.refresh()
            return
        self.controller.set_input_text(text)
        self.status.configure(text="文本已更新，点击“嵌入文本”生成载体。")
        self.refresh()

    def refresh(self):
        self._refreshing = True
        try:
            state = self.controller.state
            if self.input.get("1.0", "end-1c") != state.input_text:
                self._replace_text(self.input, state.input_text)
            self.input.edit_modified(False)
            self._replace_text(self.output, state.extracted_text, readonly=True)
            for key, canvas, current, get_preview in (
                ("source", self.source_canvas, state.source, self.controller.get_source_preview),
                ("result", self.result_canvas, state.stego or state.extracted_image,
                 self.controller.get_result_preview)):
                if key in self._displayed and self._displayed[key] is current:
                    continue
                preview = get_preview()
                self._displayed[key] = current
                canvas.delete("all")
                canvas.xview_moveto(0)
                canvas.yview_moveto(0)
                if preview is None:
                    self._images.pop(key, None)
                    canvas.configure(scrollregion=(0, 0, 0, 0))
                    hint = "打开 BMP 原图" if key == "source" else "嵌入后预览，或打开已有载体"
                    canvas.create_text(0, 0, text=hint, fill="#52677a", tags="placeholder")
                    self._center_placeholder(canvas)
                else:
                    photo = tk.PhotoImage(master=self, data=preview.ppm_bytes, format="PPM")
                    self._images[key] = photo
                    canvas.create_image(0, 0, anchor="nw", image=photo, tags="photo")
                    self._center_placeholder(canvas)
            noisy = self.controller.clean_state is not None
            self.source_frame.configure(text=f"原图 · {state.source_path.name[:32]}" if state.source_path else "原图")
            self.result_frame.configure(text=("加噪载体" if noisy
                                              else "嵌入结果") if state.stego is not None else
                                        "提取载体" if state.extracted_image is not None else "结果")
            try:
                used = len(state.input_text.encode("utf-8"))
            except UnicodeEncodeError:
                used = None
            enabled = False
            if state.source is None:
                label = "未加载原图"
            else:
                image = state.source
                cap = capacity_for_keyed(image) if self.keyed.get() else capacity_for(image)
                label = f"{image.width} × {image.height} · {image.pixel_format.value} 位 · 已用 {used if used is not None else '编码错误'} / 最大 {cap.max_payload_bytes} 字节"
                if not cap.can_store_header:
                    label += " · 图片不足以容纳帧头"
                enabled = used is not None and cap.can_store_header and used <= cap.max_payload_bytes
            self.capacity_label.configure(text=label, foreground="#a23720" if state.source and not enabled else "#155982")
            self.mode_hint.configure(text=("带密钥 · 请输入密钥" if not self.key.get() else "带密钥")
                                     if self.keyed.get() else "顺序 LSB")
            self.key_entry.configure(state="normal" if self.keyed.get() else "disabled")
            enabled = enabled and (not self.keyed.get() or bool(self.key.get()))
            self.embed_button.configure(state="normal" if enabled else "disabled")
            self.save_button.configure(state="normal" if state.stego is not None and not noisy else "disabled")
            for button in (self.restore_button, self.noisy_save):
                button.configure(state="normal" if noisy else "disabled")
            self.noise_button.configure(state="normal" if state.stego is not None else "disabled")
        finally:
            self._refreshing = False

    def open_source(self):
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), filetypes=[("BMP 图片", "*.bmp")])
        if path and self._confirm_discard():
            self._run(lambda: self.controller.open_source(path), "原图已加载")

    def embed(self):
        if self._confirm_discard():
            def operation():
                self.controller.embed(self.input.get("1.0", "end-1c"), key=self._selected_key())
            self._run(operation, "嵌入完成，请另存载体")

    def _selected_key(self):
        if not self.keyed.get():
            return None
        if not self.key.get():
            raise ValueError("请输入密钥")
        return self.key.get()

    def apply_noise(self):
        def operation():
            ratio, amplitude, seed = (value.get() for value in self.noise_values)
            result = self.controller.apply_noise(ratio=float(ratio) / 100, amplitude=int(amplitude),
                                                 seed=int(seed), key=self._selected_key())
            return result
        self._run(operation, "")

    def restore(self):
        self._run(self.controller.restore_clean, "已恢复未加噪载体，可重新加噪或保存。")

    def save(self):
        source = self.controller.state.source_path
        suffix = "-noisy" if self.controller.clean_state else "-stego"
        path = filedialog.asksaveasfilename(parent=self.winfo_toplevel(), defaultextension=".bmp",
                                          initialfile=f"{source.stem if source else 'image'}{suffix}.bmp",
                                          filetypes=[("BMP 图片", "*.bmp")], confirmoverwrite=True)
        if path:
            self._run(lambda: self.controller.save_stego(path), f"已保存 · {Path(path).name}")

    def extract(self):
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), filetypes=[("BMP 载体", "*.bmp")])
        if path and self._confirm_discard():
            self._run(lambda: self.controller.extract_from(path, key=self._selected_key()),
                      f"提取成功，已通过校验 · {Path(path).name}")

    def close(self):
        if self._confirm_discard():
            self.winfo_toplevel().destroy()


def main():
    # 使用物理像素计量，避免 Windows 缩放将 960×540 放大到超过四分之一屏。
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.minsize(800, 480)
    x = max(0, (root.winfo_screenwidth() - 960) // 2)
    y = max(0, (root.winfo_screenheight() - 540) // 2)
    root.geometry(f"960x540+{x}+{y}")
    LabApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

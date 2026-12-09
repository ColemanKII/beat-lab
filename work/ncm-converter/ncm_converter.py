import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk

from ncmdump.ncm_core import decrypt_to_file
from tkinterdnd2 import COPY, DND_FILES, TkinterDnD


FFMPEG = Path(__file__).resolve().parents[1] / "bin" / "ffmpeg.exe"


def extract_audio(source, target):
    result = decrypt_to_file(str(source), str(target))
    if result.truncated or not result.fmt or result.fmt == "bin":
        raise ValueError("无法识别完整的音频内容")
    return result.fmt


def convert(source):
    if source.suffix.lower() != ".ncm" or not source.is_file():
        raise ValueError("请选择有效的 .ncm 文件")

    target = source.with_suffix(".mp3")
    if target.exists():
        return f"跳过 · {target.name} 已存在"

    with TemporaryDirectory(prefix=".ncm-convert-", dir=source.parent) as temp:
        audio = Path(temp) / "audio"
        mp3 = Path(temp) / "audio.mp3"
        audio_format = extract_audio(source, audio)
        codec = ["-c:a", "copy"] if audio_format == "mp3" else [
            "-c:a", "libmp3lame", "-q:a", "2",
        ]
        completed = subprocess.run(
            [str(FFMPEG), "-nostdin", "-v", "error", "-xerror", "-i", str(audio),
             "-map", "0:a:0", *codec, str(mp3)],
            capture_output=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if completed.returncode or not mp3.is_file() or not mp3.stat().st_size:
            raise ValueError(completed.stderr.strip() or "FFmpeg 未生成有效的 MP3")

        try:
            os.rename(mp3, target)
        except FileExistsError:
            return f"跳过 · {target.name} 已存在"

    return f"完成 · {target.name}"


def create_app(parent):
    TkinterDnD._require(parent)
    window = tk.Toplevel(parent)
    window.title("NCM 转 MP3")
    window.geometry("620x420")
    window.minsize(440, 310)
    window.configure(background="#eef2f4")

    content = ttk.Frame(window, padding=24)
    content.pack(fill="both", expand=True)

    drop_area = tk.Label(
        content, text="把 .ncm 文件拖到这里", font=("Microsoft YaHei UI", 18, "bold"),
        foreground="#153341", background="#dceff0", height=4,
        highlightbackground="#7da6ab", highlightthickness=1,
    )
    drop_area.pack(fill="x")
    ttk.Label(content, text="MP3 保存在原文件旁边。保留原文件，跳过已有同名 MP3。").pack(
        anchor="w", pady=(12, 8)
    )

    tasks = Queue()
    messages = Queue()
    status = tk.StringVar(value="等待文件")
    pending = 0

    results = tk.Listbox(content, font=("Microsoft YaHei UI", 10), activestyle="none")
    results.pack(fill="both", expand=True, pady=(12, 0))

    def worker():
        while True:
            path = tasks.get()
            if path is None:
                return
            try:
                message = convert(Path(path))
            except Exception as error:
                message = f"失败 · {Path(path).name} — {error}"
            messages.put(message)

    def enqueue(paths):
        nonlocal pending
        for path in paths:
            tasks.put(path)
            pending += 1
        if pending:
            status.set(f"处理中，剩余 {pending} 个")

    def receive_drop(event):
        enqueue(window.tk.splitlist(event.data))
        return COPY

    def poll():
        nonlocal pending, poll_timer
        while True:
            try:
                message = messages.get_nowait()
            except Empty:
                break
            pending -= 1
            results.insert(tk.END, message)
            results.see(tk.END)
            status.set(f"处理中，剩余 {pending} 个" if pending else "处理完毕")
        poll_timer = window.after(100, poll)

    toolbar = ttk.Frame(content)
    toolbar.pack(fill="x", before=results)
    ttk.Button(toolbar, text="选择文件…", command=lambda: enqueue(filedialog.askopenfilenames(
        parent=window, filetypes=[("网易云音乐", "*.ncm")]
    ))).pack(side="left")
    ttk.Label(toolbar, textvariable=status).pack(side="right")

    for widget in (window, drop_area, results):
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<Drop>>", receive_drop)

    def close():
        if pending:
            status.set("正在转换，完成后即可关闭")
            return
        window.after_cancel(poll_timer)
        tasks.put(None)
        window.destroy()

    window.protocol("WM_DELETE_WINDOW", close)
    Thread(target=worker, daemon=True).start()
    poll_timer = window.after(100, poll)
    return window

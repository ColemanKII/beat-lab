import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time
import uuid

ROOT = Path(__file__).resolve().parent
PREFERENCES = ROOT / "work" / "preferences.json"
FFMPEG = ROOT / "work" / "bin" / "ffmpeg.exe"
MODELS = {
    "quality": "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
    "mel": "vocals_mel_band_roformer.ckpt",
    "fast": "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
    "stems": "htdemucs.yaml",
}

def run(source, destination, preset, report=None):
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    ffmpeg_dir = str(ROOT / "work" / "bin")
    path_entries = os.environ["PATH"].split(os.pathsep)
    if ffmpeg_dir not in path_entries:
        os.environ["PATH"] = os.pathsep.join([ffmpeg_dir, *path_entries])

    import soundfile
    import torch
    from audio_separator.separator import Separator

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable. Check the NVIDIA driver and CUDA PyTorch installation.")
    try:
        input_subtype = soundfile.info(source).subtype
    except soundfile.LibsndfileError:
        input_subtype = None
    # libsndfile reports MPEG-in-WAV as valid but cannot write it here.
    use_soundfile = input_subtype is None or (
        not input_subtype.startswith("MPEG_") and soundfile.check_format("WAV", input_subtype)
    )
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    destination = Path(destination) / f"{Path(source).stem[:80]}-{preset}-{uuid.uuid4().hex[:8]}"
    destination.mkdir(parents=True)
    separator = Separator(
        model_file_dir=str(ROOT / "work" / "models"),
        output_dir=str(destination),
        output_format="WAV",
        use_soundfile=use_soundfile,
        mdxc_params={"batch_size": 1, "overlap": 2 if preset == "fast" else 4},
        demucs_params={"shifts": 1, "overlap": 0.25, "segments_enabled": True},
    )
    if separator.torch_device.type != "cuda":
        raise RuntimeError(f"Unexpected device: {separator.torch_device}")
    if report:
        report("正在加载分离模型…")
    separator.load_model(MODELS[preset])
    torch.cuda.synchronize()
    inference_start = time.perf_counter()
    if report:
        report("正在分离音轨并写入 WAV…")
    outputs = separator.separate(str(source))
    torch.cuda.synchronize()
    if report:
        report("正在整理输出文件…")
    print(f"CUDA device: {torch.cuda.get_device_name()}; PyTorch {torch.__version__}")
    print(f"Seconds incl. load: {time.perf_counter()-start:.2f}; separation: {time.perf_counter()-inference_start:.2f}; peak allocated: {torch.cuda.max_memory_allocated()/1048576:.0f} MiB; peak reserved: {torch.cuda.max_memory_reserved()/1048576:.0f} MiB")
    print(outputs)
    return destination

def separate_input(source, destination, preset, report):
    source = Path(source)
    if source.suffix.lower() != ".ncm":
        return run(source, destination, preset, report)

    from ncm_converter import extract_audio

    report("正在读取 NCM 音频…")
    with TemporaryDirectory(prefix="beat-lab-") as folder:
        audio = Path(folder) / "input.audio"
        wav = Path(folder) / f"{source.stem.rstrip()[:80]}.wav"
        extract_audio(source, audio)
        decoded = subprocess.run(
            [str(FFMPEG), "-nostdin", "-v", "error", "-xerror", "-i", str(audio),
             "-map", "0:a:0", "-c:a", "pcm_s16le", str(wav)],
            capture_output=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if decoded.returncode:
            raise ValueError(decoded.stderr.strip() or "无法读取 NCM 音频")
        return run(wav, destination, preset, report)


def load_preferences():
    try:
        preferences = json.loads(PREFERENCES.read_text(encoding="utf-8"))
        return preferences if isinstance(preferences, dict) else {}
    except (OSError, ValueError):
        return {}


def save_preferences(destination, preset):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=PREFERENCES.parent,
                                prefix=".preferences-", delete=False) as file:
            temporary = Path(file.name)
            json.dump({"destination": destination, "preset": preset}, file, ensure_ascii=False)
        temporary.replace(PREFERENCES)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def gui():
    import threading
    import winsound
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    window = tk.Tk()
    sys.path.insert(0, str(ROOT / "work" / "ncm-converter"))
    window.title("Beat Lab")
    icon = ROOT / "Beat-Lab.ico"
    if icon.is_file():
        window.iconbitmap(default=str(icon))
    window.geometry("820x660")
    window.minsize(720, 630)

    background = "#EDF2F6"
    ink = "#122432"
    muted = "#526473"
    accent = "#087C72"
    header = "#122634"
    window.configure(background=background)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure("Beat.TButton", font=("Microsoft YaHei UI", 10), padding=(14, 8),
                    background="#E5EDF2", foreground=ink, borderwidth=0)
    style.map("Beat.TButton", background=[("active", "#D4E3EB")])
    style.configure("Primary.Beat.TButton", background=accent, foreground="white",
                    font=("Microsoft YaHei UI", 10, "bold"), padding=(22, 10))
    style.map("Primary.Beat.TButton",
              background=[("disabled", "#CCD8DD"), ("active", "#066459")],
              foreground=[("disabled", "#42545E"), ("active", "white")])
    style.configure("Beat.TEntry", padding=8, fieldbackground="#F3F6F8")
    style.configure("Beat.TCombobox", padding=7)
    style.map("Beat.TCombobox", fieldbackground=[("readonly", "#F3F6F8")])
    style.configure("Beat.Horizontal.TProgressbar", background=accent, troughcolor="#E2EAEF",
                    borderwidth=0, lightcolor=accent, darkcolor=accent)

    banner = tk.Frame(window, bg=header, padx=28, pady=17)
    banner.pack(fill="x")
    tk.Label(banner, text="Beat Lab", bg=header, fg="white",
             font=("Segoe UI", 23, "bold")).pack(side="left")
    converter_window = None

    def open_converter():
        nonlocal converter_window
        if converter_window is not None and converter_window.winfo_exists():
            converter_window.lift()
            converter_window.focus_set()
            return
        try:
            from ncm_converter import create_app

            converter_window = create_app(window)
        except Exception as error:
            messagebox.showerror("无法打开 NCM 转换器", str(error), parent=window)

    ttk.Button(banner, text="NCM 转 MP3…", style="Beat.TButton",
               command=open_converter).pack(side="right")

    presets = {
        "高质量 · BS-RoFormer": ("quality", "输出伴奏和人声。适合优先追求分离质量时使用。"),
        "快速 · BS-RoFormer": ("fast", "输出伴奏和人声。减少处理时间。"),
        "备选 · Mel-Band RoFormer": ("mel", "输出伴奏和人声。可以对比另一种模型的效果。"),
        "四轨 · Demucs": ("stems", "分别输出人声、鼓、贝斯和其他乐器。"),
    }
    preferences = load_preferences()
    saved_destination = preferences.get("destination")
    saved_preset = preferences.get("preset")
    source = tk.StringVar()
    dest = tk.StringVar(value=saved_destination if isinstance(saved_destination, str) and saved_destination else str(ROOT / "tracks"))
    initial_preset = next((label for label, (key, _) in presets.items() if key == saved_preset), next(iter(presets)))
    selected = tk.StringVar(value=initial_preset)
    detail = tk.StringVar(value=presets[selected.get()][1])
    status = tk.StringVar(value="请选择一首音频")
    result_dir = None
    tracks = {}

    panel = tk.Frame(window, bg="white", padx=24, pady=16,
                     highlightbackground="#D8E3EA", highlightthickness=1)
    panel.pack(fill="both", expand=True, padx=24, pady=(18, 12))
    panel.columnconfigure(0, weight=1)
    tk.Label(panel, text="分离人声和伴奏", bg="white", fg=ink,
             font=("Microsoft YaHei UI", 18, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 11))

    def remember():
        try:
            save_preferences(dest.get().strip(), presets[selected.get()][0])
        except OSError:
            status.set("无法保存设置，下次启动可能需要重新选择")

    def choose_audio():
        path = filedialog.askopenfilename(parent=window, title="选择源音频", filetypes=[
            ("音频文件", "*.ncm *.mp3 *.wav *.flac *.m4a *.ogg *.aac *.opus"), ("所有文件", "*.*"),
        ])
        if path:
            source.set(path)

    def choose_output():
        path = filedialog.askdirectory(parent=window, title="选择输出文件夹")
        if path:
            dest.set(path)
            remember()

    for row, label, value, action, caption in (
        (1, "源音频", source, choose_audio, "选择文件…"),
        (3, "输出文件夹", dest, choose_output, "更换目录…"),
    ):
        tk.Label(panel, text=label, bg="white", fg=ink,
                 font=("Microsoft YaHei UI", 10, "bold")).grid(row=row, column=0, sticky="w", pady=(7, 4))
        entry = ttk.Entry(panel, textvariable=value, style="Beat.TEntry")
        entry.grid(row=row + 1, column=0, sticky="ew", padx=(0, 10))
        ttk.Button(panel, text=caption, command=action, style="Beat.TButton").grid(row=row + 1, column=1, sticky="ew")
        if row == 1:
            source_entry = entry

    tk.Label(panel, text="分离预设", bg="white", fg=ink,
             font=("Microsoft YaHei UI", 10, "bold")).grid(row=5, column=0, sticky="w", pady=(10, 4))
    combo = ttk.Combobox(panel, state="readonly", style="Beat.TCombobox",
                         values=list(presets), textvariable=selected)
    combo.grid(row=6, column=0, columnspan=2, sticky="ew")
    def preset_changed(event):
        detail.set(presets[selected.get()][1])
        remember()

    combo.bind("<<ComboboxSelected>>", preset_changed)
    tk.Label(panel, textvariable=detail, bg="white", fg=muted,
             font=("Microsoft YaHei UI", 9)).grid(row=7, column=0, columnspan=2, sticky="w", pady=(5, 0))

    def receive_drop(event):
        paths = window.tk.splitlist(event.data)
        if len(paths) != 1 or not Path(paths[0]).is_file():
            status.set("请一次拖入一个音频文件")
            return REFUSE_DROP
        source.set(paths[0])
        return COPY

    try:
        from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD

        TkinterDnD._require(window)
        for target in (panel, source_entry):
            target.drop_target_register(DND_FILES)
            target.dnd_bind("<<Drop>>", receive_drop)
    except (ImportError, RuntimeError, tk.TclError):
        pass
    else:
        status.set("拖入音频（支持 NCM），或点击「选择文件」")

    results_panel = tk.Frame(panel, bg="white")
    results_panel.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(17, 0))
    results_panel.columnconfigure(1, weight=1)
    results_panel.grid_remove()
    tk.Label(results_panel, text="试听结果", bg="white", fg=ink,
             font=("Microsoft YaHei UI", 10, "bold")).grid(row=0, column=0, padx=(0, 12))
    track_choice = ttk.Combobox(results_panel, state="readonly", style="Beat.TCombobox")
    track_choice.grid(row=0, column=1, sticky="ew", padx=(0, 8))

    def preview():
        path = tracks.get(track_choice.get())
        if path is None:
            return
        try:
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except RuntimeError as error:
            messagebox.showerror("无法试听", str(error), parent=window)

    def stop_preview():
        winsound.PlaySound(None, 0)

    ttk.Button(results_panel, text="播放", style="Beat.TButton", command=preview).grid(row=0, column=2, padx=(0, 6))
    ttk.Button(results_panel, text="停止", style="Beat.TButton", command=stop_preview).grid(row=0, column=3)

    footer = tk.Frame(window, bg=background)
    footer.pack(side="bottom", fill="x", padx=24, pady=(0, 18), before=panel)
    footer.columnconfigure(0, weight=1)
    tk.Label(footer, textvariable=status, bg=background, fg=muted, anchor="w",
             font=("Microsoft YaHei UI", 10)).grid(row=0, column=0, sticky="ew", padx=(0, 8))
    progress = ttk.Progressbar(footer, mode="indeterminate", style="Beat.Horizontal.TProgressbar")
    progress.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(8, 0))
    progress.grid_remove()

    def open_result():
        if result_dir is not None:
            try:
                os.startfile(result_dir)
            except OSError as error:
                messagebox.showerror("无法打开输出文件夹", str(error), parent=window)

    def finish(result=None, error=None):
        nonlocal result_dir
        progress.stop()
        progress.grid_remove()
        start_button.state(["!disabled"])
        if error:
            status.set("分离失败")
            messagebox.showerror("分离失败", error, parent=window)
            return
        result_dir = result
        preset_key = result.name.rsplit("-", 2)[-2]
        stem_labels = {"instrumental": "伴奏", "vocals": "人声", "bass": "贝斯",
                       "drums": "鼓", "other": "伴奏" if preset_key == "mel" else "其他乐器"}
        tracks.clear()
        for path in sorted(result.glob("*.wav")):
            stem = path.stem.rsplit("_(", 1)[-1].split(")_", 1)[0].lower()
            tracks[stem_labels.get(stem, path.name)] = path
        if tracks:
            track_choice.configure(values=list(tracks))
            track_choice.current(0)
            results_panel.grid()
        status.set("分离完成 · WAV 已保存")
        result_button.state(["!disabled"])

    def start():
        nonlocal result_dir
        src, output = source.get().strip(), dest.get().strip()
        if not Path(src).is_file() or not output:
            messagebox.showerror("检查路径", "请选择有效的音频和输出文件夹。", parent=window)
            return
        preset = presets[selected.get()][0]
        remember()
        stop_preview()
        result_dir = None
        results_panel.grid_remove()
        result_button.state(["disabled"])
        start_button.state(["disabled"])
        status.set("正在分离…")
        progress.grid()
        progress.start(14)

        def task():
            try:
                result = separate_input(src, output, preset, lambda phase: window.after(0, status.set, phase))
            except Exception as error:
                window.after(0, finish, None, str(error))
            else:
                window.after(0, finish, result)

        threading.Thread(target=task, daemon=True).start()

    result_button = ttk.Button(footer, text="打开结果", command=open_result, style="Beat.TButton", state="disabled")
    result_button.grid(row=0, column=1, padx=(0, 8))
    start_button = ttk.Button(footer, text="开始分离", command=start, style="Primary.Beat.TButton")
    start_button.grid(row=0, column=2)
    window.mainloop()


if __name__ == "__main__":
    import tempfile

    app_temp = ROOT / "work" / "temp"
    app_temp.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = str(app_temp)
    tempfile.tempdir = str(app_temp)
    if len(sys.argv) == 4:
        run(*sys.argv[1:])
    else:
        gui()

import os
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parent
MODELS = {
    "quality": "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
    "mel": "vocals_mel_band_roformer.ckpt",
    "fast": "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
    "stems": "htdemucs.yaml",
}

def run(source, destination, preset):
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
    separator.load_model(MODELS[preset])
    torch.cuda.synchronize()
    inference_start = time.perf_counter()
    outputs = separator.separate(str(source))
    torch.cuda.synchronize()
    print(f"CUDA device: {torch.cuda.get_device_name()}; PyTorch {torch.__version__}")
    print(f"Seconds incl. load: {time.perf_counter()-start:.2f}; separation: {time.perf_counter()-inference_start:.2f}; peak allocated: {torch.cuda.max_memory_allocated()/1048576:.0f} MiB; peak reserved: {torch.cuda.max_memory_reserved()/1048576:.0f} MiB")
    print(outputs)
    return destination

def gui():
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    window = tk.Tk()
    sys.path.insert(0, str(ROOT / "work" / "ncm-converter"))
    window.title("Beat Lab · 本地伴奏提取")
    window.geometry("680x260")
    presets = {"高质量 · BS-RoFormer": "quality", "备选 · Mel-Band RoFormer": "mel",
               "快速 · BS-RoFormer": "fast", "四轨 · Demucs": "stems"}
    source = tk.StringVar()
    dest = tk.StringVar(value=str(ROOT / "tracks"))
    selected = tk.StringVar(value=next(iter(presets)))
    status = tk.StringVar(value="选择歌曲和预设。默认输出 WAV。")
    panel = ttk.Frame(window, padding=20)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)
    for row, (label, value, browse) in enumerate((
        ("源音频", source, filedialog.askopenfilename),
        ("输出目录", dest, filedialog.askdirectory),
    )):
        ttk.Label(panel, text=label).grid(row=row, column=0, padx=(0, 10))
        ttk.Entry(panel, textvariable=value).grid(row=row, column=1, sticky="ew", pady=5)
        def pick(callback=browse, variable=value):
            path = callback()
            if path:
                variable.set(path)
        ttk.Button(panel, text="选择…", command=pick).grid(row=row, column=2, padx=5)

    ttk.Label(panel, text="预设").grid(row=2, column=0)
    ttk.Combobox(panel, state="readonly", values=list(presets), textvariable=selected).grid(row=2, column=1, sticky="ew", pady=5)

    def start():
        src, output, preset = source.get(), dest.get(), presets[selected.get()]
        if not Path(src).is_file() or not output.strip():
            messagebox.showerror("检查路径", "请选择有效的音频文件和输出目录。")
            return
        button.state(["disabled"])
        status.set("CUDA 分离进行中。")
        def finish(message, result=None):
            status.set(message)
            button.state(["!disabled"])
            if result:
                os.startfile(result)
            else:
                messagebox.showerror("分离失败", message)
        def task():
            try:
                result = run(src, output, preset)
                window.after(0, finish, "分离完成，已打开输出文件夹。", result)
            except Exception as error:
                window.after(0, finish, str(error))
        threading.Thread(target=task, daemon=True).start()

    button = ttk.Button(panel, text="开始分离", command=start)
    button.grid(row=3, column=1, sticky="w", pady=10)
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

    ttk.Button(panel, text="NCM 转 MP3…", command=open_converter).grid(
        row=3, column=1, sticky="e", pady=10
    )
    ttk.Label(panel, textvariable=status, wraplength=610).grid(row=4, column=0, columnspan=3, sticky="w")
    window.mainloop()

if __name__ == "__main__":
    if len(sys.argv) == 4:
        run(*sys.argv[1:])
    else:
        gui()

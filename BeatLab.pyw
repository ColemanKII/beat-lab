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
    from beat_library import mount_library
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    import ctypes

    # Give Explorer a dedicated taskbar group before Tk creates any windows.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BeatLab.Desktop.Studio")
    ctypes.windll.user32.SetProcessDPIAware()
    window = tk.Tk()
    from beat_ui import setup_scale, px, animate, mix

    setup_scale(window)
    sys.path.insert(0, str(ROOT / "work" / "ncm-converter"))
    window.title("Beat Lab")
    icon = ROOT / "Beat-Lab.ico"
    if icon.is_file():
        window.iconbitmap(default=str(icon))
        window.iconbitmap(str(icon))
    from beat_ui import (
        BG,
        INK,
        MUTED,
        RED,
        GRAY,
        LINE,
        SOFT,
        Button,
        canvas,
        label,
        rect,
        txt,
        icon,
        font,
        fit,
    )

    window.geometry(
        f"{min(px(1190), window.winfo_screenwidth() - 60)}x{min(px(795), window.winfo_screenheight() - 90)}"
    )
    window.minsize(px(960), px(670))
    window.geometry(
        f"+{max(0, (window.winfo_screenwidth() - px(1190)) // 2)}+{max(0, (window.winfo_screenheight() - px(795) - px(60)) // 2)}"
    )
    background, ink, muted, accent = BG, INK, MUTED, RED
    window.configure(bg=BG)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure(
        "Beat.TButton",
        font=font(14),
        padding=(px(16), px(10)),
        background=GRAY,
        foreground=INK,
        borderwidth=0,
    )
    style.map("Beat.TButton", background=[("active", LINE)])
    style.configure(
        "Primary.Beat.TButton",
        background=RED,
        foreground=BG,
        font=font(15, True),
        padding=(px(26), px(11)),
    )
    style.map(
        "Primary.Beat.TButton",
        background=[("disabled", LINE), ("active", "#ca1635")],
        foreground=[("disabled", MUTED), ("active", BG)],
    )
    style.configure(
        "Beat.Horizontal.TProgressbar",
        background=RED,
        troughcolor=GRAY,
        borderwidth=0,
        lightcolor=RED,
        darkcolor=RED,
        thickness=4,
    )
    style.layout(
        "Library.Vertical.TScrollbar",
        [
            (
                "Vertical.Scrollbar.trough",
                {
                    "sticky": "ns",
                    "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})],
                },
            )
        ],
    )
    style.configure(
        "Library.Vertical.TScrollbar",
        background=LINE,
        troughcolor=BG,
        bordercolor=BG,
        lightcolor=BG,
        darkcolor=BG,
        arrowsize=px(9),
        gripcount=0,
    )
    player = tk.Frame(window, bg=BG)
    player.pack(side="bottom", fill="x")
    tk.Frame(window, bg=LINE, height=1).pack(side="bottom", fill="x")
    sidebar = tk.Frame(window, bg=GRAY, width=px(211), padx=px(14), pady=px(26))
    sidebar.pack(side="left", fill="y")
    sidebar.pack_propagate(False)
    tk.Frame(window, bg=LINE, width=1).pack(side="left", fill="y")
    brand = canvas(sidebar, width=178, height=50)
    brand.pack(fill="x", pady=(0, px(30)))
    rect(brand, 10, 5, 40, 40, 12, RED)
    for i, h in enumerate([9, 18, 28, 15, 8]):
        brand.create_line(
            20 + i * 5, 25 - h / 2, 20 + i * 5, 25 + h / 2, fill=BG, width=3, capstyle="round"
        )
    txt(brand, 61, 24, "Beat Lab", 23, INK, True)
    workspace = tk.Frame(window, bg=BG)
    workspace.pack(fill="both", expand=True)
    studio = tk.Frame(workspace, bg=BG, padx=px(36), pady=px(26))
    library = tk.Frame(workspace, bg=BG, padx=px(34), pady=px(26))
    nav_buttons = {}

    visible = None

    def show(page):
        nonlocal visible
        window.focus_set()
        if page is visible:
            return
        previous = visible
        visible = page
        for view, button in nav_buttons.items():
            button.active = view is page
            button.draw()
        page.place(relwidth=1, relheight=1, x=0, y=0)
        page.lift()
        if previous:
            previous.place_forget()
            animate(workspace, "page", 195, lambda t: page.place_configure(y=px(18 * (1 - t))))

    window.show_library = lambda: show(library)
    label(sidebar, "资料库", 12, MUTED, True).pack(anchor="w", padx=px(13), pady=(0, px(9)))
    for page, caption, symbol in ((library, "分离记录", "library"), (studio, "新建分离", "add")):
        button = Button(sidebar, lambda view=page: show(view), caption, symbol, h=44, kind="nav")
        button.pack(fill="x", pady=px(2))
        nav_buttons[page] = button
    label(sidebar, "工具", 12, MUTED, True).pack(anchor="w", padx=px(13), pady=(px(32), px(9)))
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
            converter_window.geometry(f"{px(620)}x{px(420)}")
        except Exception as error:
            messagebox.showerror("无法打开 NCM 转换器", str(error), parent=window)

    Button(sidebar, open_converter, "NCM 转 MP3", "convert", h=44, kind="nav").pack(fill="x")

    def open_output():
        try:
            folder = Path(dest.get().strip())
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except OSError as error:
            messagebox.showerror("无法打开输出目录", str(error), parent=window)

    Button(sidebar, open_output, "输出文件夹", "folder", h=44, kind="nav").pack(fill="x", pady=px(4))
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
    dest = tk.StringVar(
        value=saved_destination
        if isinstance(saved_destination, str) and saved_destination
        else str(ROOT / "tracks")
    )
    initial_preset = next(
        (label for label, (key, _) in presets.items() if key == saved_preset), next(iter(presets))
    )
    selected = tk.StringVar(value=initial_preset)
    detail = tk.StringVar(value=presets[selected.get()][1])
    status = tk.StringVar(value="请选择一首音频")
    result_dir = None
    history_index = ROOT / "work" / "history.json"
    public_desktop = Path.home() / "Desktop"

    def history_roots():
        output = dest.get().strip()
        roots = [ROOT / "tracks", public_desktop]
        if output:
            roots.append(Path(output).absolute())
        return roots

    refresh_history, stop_playback = mount_library(
        library,
        player,
        history_index,
        history_roots,
        window,
        tk,
        ttk,
        messagebox,
        (background, ink, muted, accent),
        FFMPEG,
    )

    panel = tk.Frame(studio, bg=BG)
    panel.pack(fill="both", expand=True)
    label(panel, "新建分离", 30, INK, True).pack(anchor="w", pady=(0, px(19)))

    def remember():
        try:
            save_preferences(dest.get().strip(), presets[selected.get()][0])
        except OSError:
            status.set("无法保存设置，下次启动可能需要重新选择")

    def choose_audio():
        path = filedialog.askopenfilename(
            parent=window,
            title="选择源音频",
            filetypes=[
                ("音频文件", "*.ncm *.mp3 *.wav *.flac *.m4a *.ogg *.aac *.opus"),
                ("所有文件", "*.*"),
            ],
        )
        if path:
            source.set(path)

    def choose_output():
        path = filedialog.askdirectory(parent=window, title="选择输出文件夹")
        if path:
            dest.set(path)
            remember()

    drop = canvas(panel, width=1, height=130, cursor="hand2")
    drop.pack(fill="x")
    can_drop = False

    def draw_drop(*_):
        w = drop.cw()
        drop.delete("all")
        rect(drop, 0, 0, w, 130, 18, SOFT)
        icon(drop, w / 2, 31, "music" if source.get() else "upload", RED, 26)
        prompt = "拖入音频或点击选择文件" if can_drop else "点击选择音频文件"
        txt(
            drop,
            w / 2,
            67,
            fit(Path(source.get()).name if source.get() else prompt, w - 50, 17, True),
            17,
            INK,
            True,
            anchor="center",
        )
        txt(
            drop,
            w / 2,
            99,
            "点击更换文件"
            if source.get()
            else "NCM  /  WAV  /  MP3  /  FLAC  /  M4A  /  OGG  /  AAC  /  OPUS",
            13,
            MUTED,
            anchor="center",
        )

    source.trace_add("write", draw_drop)
    drop.bind("<Configure>", draw_drop)
    drop.bind("<Button-1>", lambda e: choose_audio())
    window.bind("<Control-o>", lambda e: (show(studio), choose_audio()))
    label(panel, "分离预设", 16, INK, True).pack(anchor="w", pady=(px(20), px(10)))
    cards = tk.Frame(panel, bg=BG)
    cards.pack(fill="x")
    choices = []

    def choose_preset(name):
        selected.set(name)
        detail.set(presets[name][1])
        remember()
        animate(cards, "select", 175, lambda t: draw_cards(progress=t))

    def draw_cards(*_, progress=1.0):
        for c, name in choices:
            on = name == selected.get()
            w = c.cw()
            c.delete("all")
            rect(c, 0, 0, w, 85, 12, mix(LINE, RED, progress) if on else LINE)
            rect(c, 1, 1, w - 2, 83, 11, mix(BG, SOFT, progress) if on else BG)
            title, model = name.split(" · ")
            txt(c, 14, 26, title, 16, RED if on else INK, True)
            if on:
                icon(c, w - 22, 25, "check", RED)
            txt(c, 14, 57, fit(model, w - 22, 12), 12, MUTED)

    for i, name in enumerate(presets):
        cards.columnconfigure(i, weight=1, uniform="preset")
        card = canvas(cards, width=1, height=85, cursor="hand2")
        card.grid(row=0, column=i, sticky="ew", padx=(0, 10 if i < 3 else 0))
        choices.append((card, name))
        card.bind("<Configure>", draw_cards)
        card.bind("<Button-1>", lambda e, n=name: choose_preset(n))
    label(panel, "", 13, MUTED, textvariable=detail).pack(anchor="w", pady=(px(9), 0))
    label(panel, "输出文件夹", 16, INK, True).pack(anchor="w", pady=(px(19), px(9)))
    output_row = tk.Frame(panel, bg=GRAY, padx=px(10), pady=px(4))
    output_row.pack(fill="x")
    Button(output_row, choose_output, "更换目录", w=92).pack(side="right")
    out = tk.Entry(
        output_row, textvariable=dest, font=font(14), bg=GRAY, fg=INK, bd=0, insertbackground=RED
    )
    out.pack(side="left", fill="x", expand=True, padx=px(6))

    def receive_drop(event):
        paths = window.tk.splitlist(event.data)
        if len(paths) != 1 or not Path(paths[0]).is_file():
            status.set("请一次拖入一个音频文件")
            return REFUSE_DROP
        source.set(paths[0])
        show(studio)
        return COPY

    try:
        from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD

        TkinterDnD._require(window)
        for target in (workspace, panel, drop):
            target.drop_target_register(DND_FILES)
            target.dnd_bind("<<Drop>>", receive_drop)
        can_drop = True
    except (ImportError, RuntimeError, tk.TclError):
        pass

    def source_changed(*_):
        if not start_button.instate(["disabled"]):
            status.set("已选择音频" if source.get() else "请选择一首音频")

    source.trace_add("write", source_changed)
    footer = tk.Frame(studio, bg=background)
    footer.pack(side="bottom", fill="x", pady=(px(12), 0), before=panel)
    footer.columnconfigure(0, weight=1)
    tk.Label(
        footer,
        textvariable=status,
        bg=background,
        fg=muted,
        anchor="w",
        font=("Microsoft YaHei UI", 10),
    ).grid(row=0, column=0, sticky="ew", padx=(0, px(8)))
    progress = ttk.Progressbar(footer, mode="indeterminate", style="Beat.Horizontal.TProgressbar")
    progress.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(px(8), 0))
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
        refresh_history(result.resolve())
        show(library)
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
        result_dir = None
        result_button.state(["disabled"])
        start_button.state(["disabled"])
        status.set("正在分离…")
        progress.grid()
        progress.start(14)

        def task():
            try:
                result = separate_input(
                    src, output, preset, lambda phase: window.after(0, status.set, phase)
                )
            except Exception as error:
                window.after(0, finish, None, str(error))
            else:
                window.after(0, finish, result)

        threading.Thread(target=task, daemon=True).start()

    result_button = Button(footer, open_result, "打开结果", w=108, h=42, kind="gray")
    result_button.state(["disabled"])
    result_button.grid(row=0, column=1, padx=(0, px(8)))
    start_button = Button(footer, start, "开始分离", w=144, h=42, kind="primary")
    start_button.grid(row=0, column=2)

    def close():
        if start_button.instate(["disabled"]) and not messagebox.askyesno(
            "正在分离", "退出将中断当前分离，确定退出吗？", parent=window
        ):
            return
        stop_playback()
        window.destroy()

    window.protocol("WM_DELETE_WINDOW", close)
    show(library)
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

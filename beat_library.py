import ctypes
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory


from beat_ui import (
    animate,
    cancel,
    mix,
    panel_image,
    BG,
    INK,
    MUTED,
    RED,
    SOFT,
    GRAY,
    LINE,
    Button,
    canvas,
    label,
    rect,
    txt,
    icon,
    font,
    fit,
    art,
    vinyl,
    px,
    logical,
)
from functools import lru_cache


JOB_NAME = re.compile(r"(.+)-(quality|fast|mel|stems)-[0-9a-f]{8}$")
STEM_NAME = re.compile(r"_\(([^()]+)\)_")
LABELS = {"vocals": "人声", "instrumental": "伴奏", "bass": "贝斯", "drums": "鼓", "other": "其他乐器"}
PRESETS = {"quality": "高质量", "fast": "快速", "mel": "Mel-Band", "stems": "四轨"}


def catalog(index, roots, folders=()):
    try:
        items = json.loads(index.read_text(encoding="utf-8"))
        saved = (
            [Path(item) for item in items if isinstance(item, str)] if isinstance(items, list) else []
        )
    except (OSError, ValueError):
        saved = []
    candidates = {*saved, *folders}
    for root in roots:
        try:
            candidates.update(path for path in root.iterdir() if JOB_NAME.fullmatch(path.name))
        except OSError:
            continue
    records = []
    for folder in candidates:
        match = JOB_NAME.fullmatch(folder.name)
        if not match:
            continue
        try:
            tracks = sorted(
                path for path in folder.glob("*") if path.is_file() and path.suffix.lower() == ".wav"
            )
            if tracks:
                records.append((folder, match[1], match[2], folder.stat().st_mtime, tracks))
        except OSError:
            continue
    return sorted(records, key=lambda record: (-record[3], str(record[0]).casefold()))


def save_catalog(index, records):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=index.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump([str(record[0]) for record in records], file, ensure_ascii=False)
        temporary.replace(index)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def names(song):
    artist, sep, title = song.partition(" - ")
    return (title, artist) if sep else (song, "")


def stem_name(path, preset):
    match = STEM_NAME.search(path.stem)
    key = match[1].lower() if match else ""
    return "伴奏" if key == "other" and preset == "mel" else LABELS.get(key, path.stem)


def clock(ms):
    minutes, seconds = divmod(max(0, int(ms)) // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


@lru_cache(512)
def audio_info(path, peaks=False):
    import soundfile as sf

    try:
        with sf.SoundFile(path) as f:
            length = clock(len(f) * 1000 / f.samplerate)
            levels = []
            if peaks and len(f):
                for i in range(60):
                    f.seek(i * len(f) // 60)
                    levels.append(float(abs(f.read(1024, dtype="float32")).max()))
                top = max(max(levels), 0.001)
                levels = [max(2, int(21 * v / top)) for v in levels]
            return length, levels
    except (OSError, ValueError, RuntimeError):
        return "—", []


def mount_library(page, player, index, roots, window, tk, ttk, messagebox, colors, ffmpeg):
    records = []
    entries = {}
    expanded = set()
    collapsed_search = set()
    query = tk.StringVar()
    current = None
    mode = "stopped"
    duration = position = 0
    dragging = False
    preview_temp = None
    winmm = ctypes.windll.winmm

    def mci(command):
        buffer = ctypes.create_unicode_buffer(256)
        error = winmm.mciSendStringW(command, buffer, len(buffer), None)
        if error:
            winmm.mciGetErrorStringW(error, buffer, len(buffer))
            raise OSError(buffer.value)
        return buffer.value

    def stop(redraw=True):
        nonlocal current, mode, position, duration, preview_temp, dragging
        if current:
            winmm.mciSendStringW("close beatlab", None, 0, None)
        current = None
        mode = "stopped"
        position = duration = 0
        dragging = False
        if preview_temp:
            preview_temp.cleanup()
            preview_temp = None
        if redraw:
            update_player()

    def play(path):
        nonlocal current, mode, duration, preview_temp
        if path == current:
            toggle()
            return
        try:
            stop(False)
            try:
                mci(f'open "{path}" type waveaudio alias beatlab')
            except OSError:
                preview_temp = TemporaryDirectory(prefix="preview-", dir=index.parent)
                wav = Path(preview_temp.name) / "preview.wav"
                decoded = subprocess.run(
                    [
                        str(ffmpeg),
                        "-nostdin",
                        "-v",
                        "error",
                        "-i",
                        str(path),
                        "-map",
                        "0:a:0",
                        "-c:a",
                        "pcm_s16le",
                        str(wav),
                    ],
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                if decoded.returncode:
                    raise OSError(decoded.stderr.strip() or "无法解码音轨")
                mci(f'open "{wav}" type waveaudio alias beatlab')
            current = path
            mci("set beatlab time format milliseconds")
            duration = int(mci("status beatlab length"))
            mci("play beatlab")
            mode = "playing"
            update_player()
        except (OSError, ValueError) as error:
            stop()
            messagebox.showerror("无法播放音轨", str(error), parent=window)

    def toggle():
        nonlocal mode, position
        if not current:
            if entries:
                play(next(iter(entries)))
            return
        try:
            if mode == "playing":
                mci("pause beatlab")
                position = int(mci("status beatlab position"))
                mode = "paused"
            else:
                if position >= duration:
                    position = 0
                mci(f"play beatlab from {position}")
                mode = "playing"
            update_player()
        except OSError as error:
            stop()
            messagebox.showerror("播放失败", str(error), parent=window)

    def step(delta):
        paths = list(entries)
        if paths:
            i = paths.index(current) if current in paths else (-1 if delta > 0 else 0)
            play(paths[(i + delta) % len(paths)])

    def drag(e):
        nonlocal dragging, position
        if current:
            dragging = True
            position = int(duration * min(1, max(0, (logical(e.x) - 55) / max(1, seek.cw() - 110))))
            timeline()

    def release(e):
        nonlocal dragging
        if not dragging:
            return
        drag(e)
        dragging = False
        try:
            mci(f"seek beatlab to {position}")
            if mode == "playing":
                mci("play beatlab")
        except OSError as error:
            stop()
            messagebox.showerror("定位失败", str(error), parent=window)

    def tick():
        nonlocal position, mode
        if current and mode == "playing" and not dragging:
            try:
                position = int(mci("status beatlab position"))
                if mci("status beatlab mode") == "stopped":
                    if repeat.active:
                        mci("play beatlab from 0")
                        position = 0
                    else:
                        mode = "stopped"
                        position = duration
                        update_player()
                timeline()
            except (OSError, ValueError):
                stop()
        window.after(50 if mode == "playing" else 160, tick)

    def open_folder(folder):
        try:
            os.startfile(folder)
        except OSError as error:
            messagebox.showerror("无法打开文件夹", str(error), parent=window)

    def seek_relative(delta):
        nonlocal position
        if current and not dragging:
            position = max(0, min(duration - 1, position + delta))
            try:
                mci(f"seek beatlab to {position}")
                if mode == "playing":
                    mci("play beatlab")
                timeline()
            except OSError as error:
                stop()
                messagebox.showerror("定位失败", str(error), parent=window)

    def shortcut(e):
        if e.widget.winfo_toplevel() != window or isinstance(
            e.widget, (tk.Entry, ttk.Entry, ttk.Combobox, ttk.Button, Button)
        ):
            return
        if e.keysym == "space":
            toggle()
        else:
            seek_relative(5000 if e.keysym == "Right" else -5000)
        return "break"

    def locate():
        if current:
            window.show_library()
            reveal(current.parent)

    def loop():
        repeat.active = not repeat.active
        repeat.draw()

    player.columnconfigure(0, weight=1, uniform="side")
    player.columnconfigure(1, weight=2, uniform="side")
    player.columnconfigure(2, weight=1, uniform="side")
    info = canvas(player, width=1, height=94)
    info.grid(row=0, column=0, sticky="ew")
    info.bind("<Button-1>", lambda e: locate())
    middle = tk.Frame(player, bg=BG)
    middle.grid(row=0, column=1, sticky="ew")
    controls = tk.Frame(middle, bg=BG)
    controls.pack()
    Button(controls, lambda: step(-1), symbol="prev").pack(side="left")
    main = Button(controls, toggle, symbol="play", kind="round", w=46, h=46)
    main.pack(side="left", padx=px(17))
    Button(controls, lambda: step(1), symbol="next").pack(side="left")
    seek = canvas(middle, width=1, height=26, cursor="hand2")
    seek.pack(fill="x", pady=(px(3), 0))
    seek.bind("<Button-1>", drag)
    seek.bind("<B1-Motion>", drag)
    seek.bind("<ButtonRelease-1>", release)
    tools = tk.Frame(player, bg=BG)
    tools.grid(row=0, column=2, sticky="e", padx=px(24))
    repeat = Button(tools, loop, symbol="repeat")
    repeat.pack(side="left")
    Button(tools, stop, symbol="stop").pack(side="left", padx=px(4))
    Button(tools, lambda: current and open_folder(current.parent), symbol="folder").pack(side="left")

    seek.heat = 0.0

    def seek_hover(target):
        begin = seek.heat

        def paint(t):
            seek.heat = begin + (target - begin) * t
            timeline()

        animate(seek, "hover", 135, paint)

    seek.bind("<Enter>", lambda e: seek_hover(1.0))
    seek.bind("<Leave>", lambda e: seek_hover(0.0))

    def timeline(*_):
        seek.delete("all")
        w = seek.cw()
        txt(seek, 4, 13, clock(position), 12, MUTED)
        txt(seek, w - 4, 13, clock(duration), 12, MUTED, anchor="e")
        x = 55 + max(0, w - 110) * position / max(1, duration)
        radius = 1.65 + seek.heat * 0.8
        rect(seek, 55, 13 - radius, max(1, w - 110), radius * 2, radius, "#e3e3e8")
        if current:
            if x > 55:
                seek.create_line(55 + min(radius, x - 55), 13, x, 13, fill=RED, width=radius * 2)
                cap = px(radius * 2)
                seek.picture(55 + radius, 13, panel_image(cap, cap, cap // 2, RED))
            diameter = px(13 if dragging else 8 + 4 * seek.heat)
            seek.picture(x, 13, panel_image(diameter, diameter, diameter // 2, RED))

    def draw_info(*_):
        cancel(info, "song")
        info.delete("all")
        info.configure(cursor="hand2" if current else "")
        if current:
            song, stem = entries[current]
            title, artist = names(song)
            info.cover = art(song, 56)
            info.create_image(52, 47, image=info.cover)
            sub = "  ·  ".join(filter(None, [artist, stem]))
        else:
            rect(info, 24, 19, 56, 56, 10, GRAY)
            icon(info, 52, 47, "music", "#aaaab2", 25)
            title, sub = "未在播放", "选择音轨试听"
        w = info.cw() - 102
        txt(info, 94, 36, fit(title, w, 15, True), 15, INK, True)
        txt(info, 94, 59, fit(sub, w, 13), 13, MUTED)

    last_song = None

    def update_player():
        nonlocal last_song
        main.transport(mode == "playing")
        draw_info()
        if current and current != last_song:
            info.shift = 0

            def slide(t):
                offset = px(12 * (1 - t))
                info.move("all", offset - info.shift, 0)
                info.shift = offset

            animate(info, "song", 200, slide)
        elif not current:
            cancel(info, "song")
        last_song = current
        timeline()
        render()

    info.bind("<Configure>", draw_info)
    seek.bind("<Configure>", timeline)
    header = tk.Frame(page, bg=BG)
    header.pack(fill="x", pady=(0, px(20)))
    label(header, "分离记录", 30, INK, True).pack(side="left")
    Button(header, lambda: refresh(), symbol="refresh").pack(side="right", padx=(px(10), 0))
    box = canvas(header, width=256, height=38)
    box.pack(side="right")
    rect(box, 0, 0, 256, 38, 12, GRAY)
    icon(box, 20, 19, "search", MUTED)
    search = tk.Entry(
        box,
        textvariable=query,
        font=font(14),
        bg=GRAY,
        fg=INK,
        bd=0,
        insertbackground=RED,
        selectbackground=RED,
    )
    search.place(x=px(38), y=px(7), width=px(182), height=px(24))
    hint = label(box, "搜索歌曲、歌手或音轨", 13, MUTED)
    hint.configure(bg=GRAY)
    hint.place(x=px(38), y=px(9))
    hint.bind("<Button-1>", lambda e: search.focus_set())
    clear = Button(box, lambda: query.set(""), symbol="close", w=30, h=30)
    clear.configure(bg=GRAY)

    def placeholder(*_):
        hint.place_forget()
        clear.place_forget()
        if query.get():
            clear.place(x=px(221), y=px(4))
        elif window.focus_get() != search:
            hint.place(x=px(38), y=px(9))

    search.bind("<FocusIn>", placeholder)
    search.bind("<FocusOut>", placeholder)
    search.bind("<Escape>", lambda e: query.set(""))

    def focus_search(e):
        window.show_library()
        search.focus_set()
        search.selection_range(0, "end")
        return "break"

    window.bind("<Control-f>", focus_search)
    for key in ("<space>", "<Left>", "<Right>"):
        window.bind(key, shortcut)
    hero = canvas(page, height=184, width=1)
    hero.pack(fill="x")
    summary = tk.Frame(page, bg=BG)
    summary.pack(fill="x", pady=(px(17), px(5)))
    count = label(summary, "", 17, INK, True)
    count.pack(side="left")
    total = label(summary, "", 13, MUTED)
    total.pack(side="left", padx=px(12))
    reverse = False

    def reorder():
        nonlocal reverse
        reverse = not reverse
        sort.s = "最早分离" if reverse else "最近分离"
        sort.draw()
        listing.yview_moveto(0)
        render()

    sort = Button(summary, reorder, "最近分离", "sort", 110, 32)
    sort.pack(side="right")
    head = canvas(page, width=1, height=33)
    head.pack(fill="x", padx=(0, px(12)))
    body = tk.Frame(page, bg=BG)
    body.pack(fill="both", expand=True)
    listing = canvas(body, width=1, height=1)
    bar = ttk.Scrollbar(body, command=listing.yview, style="Library.Vertical.TScrollbar")
    bar_slot = tk.Frame(body, bg=BG, width=px(11))
    bar_slot.pack(side="right", fill="y")
    listing.configure(yscrollcommand=bar.set, yscrollincrement=1)
    listing.pack(fill="both", expand=True, side="left")

    def wheel(e):
        if content_height > listing.ch():
            listing.yview_scroll(-px(e.delta / 120 * 60), "units")

    listing.bind("<MouseWheel>", wheel)
    actions = []
    offsets = {}
    content_height = 0
    hero_actions = []

    hero.reveal = 0.0
    hero.over = None

    def featured():
        hero.delete("all")
        hero_actions.clear()
        w = hero.cw()
        if not records or query.get().strip():
            hero.pack_forget()
            return
        if not hero.winfo_manager():
            hero.pack(fill="x", before=summary)
        _, song, preset, _, tracks = records[0]
        title, artist = names(song)
        rect(hero, 0, 0, w, 184, 22, "#fff0ef")
        hero.disc = vinyl()
        hero.cover = art(song, 152)
        hero.disc_item = hero.create_image(w - 101 + hero.reveal * 14, 92, image=hero.disc)
        hero.create_image(w - 178, 92, image=hero.cover)
        txt(hero, 28, 29, "最近分离", 13, RED, True)
        txt(hero, 27, 65, fit(title, w - 316, 27, True), 27, INK, True)
        txt(
            hero,
            28,
            99,
            fit(
                "   ·   ".join(filter(None, [artist, PRESETS[preset], f"{len(tracks)} 条音轨"])),
                w - 310,
            ),
            14,
            MUTED,
        )
        hero.tiles = {}
        for i, path in enumerate(tracks[:2]):
            x = 28 + i * 122
            playing = current == path and mode == "playing"
            color = BG if not i else RED
            base = RED if not i else BG
            item = rect(hero, x, 126, 112, 38, 12, base)
            hero.tiles[path] = (item, base, "#c81839" if not i else "#ffe0e6")
            icon(hero, x + 20, 145, "pause" if playing else "play", color, 14)
            txt(
                hero,
                x + 36,
                145,
                fit(("暂停" if playing else "播放") + entries[path][1], 71, 14, True),
                14,
                color,
                True,
            )
            hero_actions.append((x, x + 112, path))

    def hero_hit(e):
        return next(
            (p for a, b, p in hero_actions if a <= logical(e.x) <= b and 126 <= logical(e.y) <= 164),
            None,
        )

    def hero_hover(e=None):
        target = hero_hit(e) if e else None
        hero.configure(cursor="hand2" if target else "")
        if hero.over == target:
            return
        old = hero.over
        hero.over = target
        start = hero.reveal

        def paint(t):
            hero.reveal = start + (float(bool(target)) - start) * t
            hero.coords(hero.disc_item, px(hero.cw() - 101 + hero.reveal * 14), px(92))
            for path, (item, base, hot) in hero.tiles.items():
                amount = t if path == target else 1 - t if path == old else 0
                image = panel_image(px(112), px(38), px(12), mix(base, hot, amount))
                hero.pictures[item] = image
                hero.itemconfigure(item, image=image)

        animate(hero, "reveal", 235, paint)

    hero.bind("<Motion>", hero_hover)
    hero.bind("<Leave>", lambda e: hero_hover())
    hero.bind("<Button-1>", lambda e: hero_hit(e) and play(hero_hit(e)))

    # Move the rows below an album as one canvas group. A mask clips the
    # unfolding tracks without repeatedly rebuilding the list or reading WAVs.
    def unfold(folder, opening):
        if folder not in offsets:
            return
        top, end = offsets[folder]
        base = top + 68
        height = end - base - 1
        if height <= 0:
            return
        tail = ends[folder]
        mask = listing.create_rectangle(0, 0, 1, 1, fill=BG, outline="")
        listing.tag_lower(mask, tail)
        for item in listing.find_all():
            if item >= tail and item != mask:
                listing.addtag_withtag("following", item)
        last = 0

        def paint(t):
            nonlocal last
            hidden = px(height * ((1 - t) if opening else t))
            listing.coords(mask, 0, px(end - 1) - hidden, listing.winfo_width(), px(end))
            listing.move("following", 0, last - hidden)
            last = hidden
            if t >= 1:
                listing.delete(mask)
                listing.dtag("all", "following")
                if not opening:
                    render()
                else:
                    ensure_visible(folder)

        animate(listing, "fold", 185, paint)

    def expand(folder):
        if "fold" in getattr(listing, "_motion", {}):
            render()
        closing = folder in offsets and offsets[folder][1] - offsets[folder][0] > 69

        if query.get().strip():
            collapsed_search.symmetric_difference_update([folder])
        elif folder in expanded:
            expanded.remove(folder)
        else:
            expanded.add(folder)
        if not closing:
            render()
        unfold(folder, not closing)

    def ensure_visible(folder):
        if folder in offsets:
            top, end = offsets[folder]
            h = listing.ch()
            if top < logical(listing.canvasy(0)) or end > logical(listing.canvasy(0)) + h:
                listing.yview_moveto(min(top, max(0, end - h)) / max(1, content_height))

    def reveal(folder):
        expanded.add(folder)
        query.set("")
        window.after(60, lambda: ensure_visible(folder))

    ends = {}

    def render(*_):
        nonlocal content_height, hover
        hover = None
        cancel(listing, "fold")
        cancel(listing, "hover")
        ends.clear()
        placeholder()
        featured()
        needle = query.get().strip().casefold()
        listing.delete("all")
        listing.images = []
        head.delete("all")
        actions.clear()
        offsets.clear()
        w = listing.cw()
        for x, s in [(82, "歌曲"), (w - 359, "预设"), (w - 262, "分离时间"), (w - 115, "时长")]:
            txt(head, x, 15, s, 12, MUTED)
        head.create_line(0, 32, w, 32, fill=LINE)
        y = n = t = 0
        for folder, song, preset, stamp, tracks in reversed(records) if reverse else records:
            if (
                needle
                and needle not in song.casefold()
                and not any(needle in (path.name + entries[path][1]).casefold() for path in tracks)
            ):
                continue
            n += 1
            t += len(tracks)
            start = y
            title, artist = names(song)
            opened = folder not in collapsed_search if needle else folder in expanded
            selected = current and current.parent == folder
            row = rect(listing, 0, y, w, 68, 10, GRAY if opened else BG)
            icon(listing, 15, y + 34, "down" if opened else "right", MUTED, 12)
            listing.images.append(art(song, 44))
            listing.create_image(53, y + 34, image=listing.images[-1])
            txt(listing, 82, y + 23, fit(title, w - 458, 15, True), 15, RED if selected else INK, True)
            txt(
                listing,
                82,
                y + 46,
                fit("  ·  ".join(filter(None, [artist, f"{len(tracks)} 条音轨"])), w - 458, 13),
                13,
                MUTED,
            )
            txt(listing, w - 359, y + 34, PRESETS[preset], 13, MUTED)
            txt(
                listing,
                w - 262,
                y + 34,
                datetime.fromtimestamp(stamp).strftime("%Y/%m/%d  %H:%M"),
                13,
                MUTED,
            )
            txt(listing, w - 115, y + 34, audio_info(tracks[0])[0], 13, MUTED)
            icon(listing, w - 23, y + 34, "folder", MUTED, 17)
            actions.append((y, y + 68, row, folder, None))
            y += 68
            if opened:
                for path in tracks:
                    active = current == path
                    color = RED if active else MUTED
                    row = rect(listing, 0, y, w, 46, 9, SOFT if active else BG)
                    icon(
                        listing,
                        53,
                        y + 23,
                        "pause" if active and mode == "playing" else "play",
                        RED,
                        15,
                    )
                    txt(listing, 82, y + 23, fit(entries[path][1], w - 465), 14, RED if active else INK)
                    length, levels = audio_info(path, True)
                    for i, h in enumerate(levels):
                        x = w - 359 + i * 3
                        listing.create_line(
                            x,
                            y + 23 - h / 2,
                            x,
                            y + 23 + h / 2,
                            width=2,
                            fill=RED if active else "#bcbdc6",
                        )
                    txt(listing, w - 115, y + 23, length, 13, color)
                    actions.append((y, y + 46, row, folder, path))
                    y += 46
            ends[folder] = listing.create_line(82, y, w, y, fill=LINE)
            y += 1
            offsets[folder] = (start, y)
        count.configure(text="搜索结果" if needle else "全部歌曲")
        total.configure(text=f"{n} 首歌曲  ·  {t} 条音轨")
        if not n:
            txt(
                listing,
                w / 2,
                72,
                "没有找到匹配的歌曲" if needle else "在「新建分离」中导入第一首歌",
                16,
                MUTED,
                anchor="center",
            )
        if y > listing.ch():
            bar.place(in_=bar_slot, x=0, y=0, relwidth=1, relheight=1)
            bar.lift()
        else:
            bar.place_forget()
        content_height = y
        listing.configure(scrollregion=(0, 0, px(w), px(max(y, listing.ch()))))

    hover = None

    def row_color(row, color):
        image = listing.pictures.get(row)
        if image is None:
            return
        image = panel_image(image.width(), image.height(), px(9), color)
        listing.pictures[row] = image
        listing.itemconfigure(row, image=image)

    def motion(e=None):
        nonlocal hover
        y = logical(listing.canvasy(e.y)) if e else -1
        hit = next(((row, folder, path) for a, b, row, folder, path in actions if a <= y < b), None)
        if hover and hit and hover[0] == hit[0]:
            return
        cancel(listing, "hover")
        if hover:
            row_color(*hover)
        hover = None
        if hit:
            row, folder, path = hit
            base = (
                (SOFT if path == current else BG)
                if path
                else (GRAY if offsets[folder][1] - offsets[folder][0] > 69 else BG)
            )
            target = "#ffe1e8" if path and current == path else "#eeeef2"
            hover = (row, base)
            animate(listing, "hover", 115, lambda t: row_color(row, mix(base, target, t)))
        listing.configure(cursor="hand2" if hover else "")

    def click(e):
        window.focus_set()
        if "fold" in getattr(listing, "_motion", {}):
            render()
        y = logical(listing.canvasy(e.y))
        for a, b, row, folder, path in actions:
            if a <= y < b:
                if path:
                    play(path)
                elif logical(e.x) > listing.cw() - 46:
                    open_folder(folder)
                else:
                    expand(folder)
                return

    def refresh(folder=None):
        audio_info.cache_clear()
        records[:] = catalog(index, roots(), [folder] if folder else ())
        if current and not any(current in r[4] for r in records):
            stop()
        entries.clear()
        for _, song, preset, _, tracks in records:
            for path in tracks:
                entries[path] = (song, stem_name(path, preset))
        if records:
            try:
                save_catalog(index, records)
            except OSError:
                messagebox.showwarning("曲库", "无法保存分离记录", parent=window)
        if folder:
            reveal(folder)
        else:
            render()

    listing.bind("<Motion>", motion)
    listing.bind("<Leave>", lambda e: motion())
    listing.bind("<Button-1>", click)
    listing.bind("<Configure>", render)
    hero.bind("<Configure>", lambda e: featured())

    def play_match(event):
        for _, _, _, _, path in actions:
            if path and (
                query.get().strip().casefold() in entries[path][1].casefold()
                or not any(
                    query.get().strip().casefold() in stem.casefold() for _, stem in entries.values()
                )
            ):
                window.focus_set()
                play(path)
                break
        return "break"

    search.bind("<Return>", play_match)

    def filter_changed(*_):
        collapsed_search.clear()
        listing.yview_moveto(0)
        render()

    query.trace_add("write", filter_changed)
    refresh()
    tick()
    return refresh, stop

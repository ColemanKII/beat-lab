import time
import ctypes
from PIL import ImageOps
import tkinter as tk
from tkinter.font import Font
from functools import lru_cache
import hashlib
import numpy as np
from PIL import Image, ImageTk, ImageDraw

BG = "#ffffff"
INK = "#19191e"
MUTED = "#707078"
RED = "#e82949"
SOFT = "#ffedf1"
GRAY = "#f5f5f7"
LINE = "#e8e8ec"
SCALE = 1.0


def setup_scale(window):
    global SCALE
    SCALE = min(
        window.winfo_fpixels("1i") / 96,
        (window.winfo_screenwidth() - 50) / 960,
        (window.winfo_screenheight() - 90) / 670,
    )


def px(n):
    return round(n * SCALE)


def logical(n):
    return n / SCALE


class Surface(tk.Canvas):
    """Layout and drawing coordinates are in 96 dpi logical pixels."""

    def __init__(self, parent, width, height, **kw):
        super().__init__(parent, width=px(width), height=px(height), **kw)

        self.pictures = {}

    def picture(self, x, y, image, **kw):
        item = self.create_image(x, y, image=image, **kw)
        self.pictures[item] = image
        return item

    def delete(self, *items):
        if "all" in items:
            self.pictures.clear()
        else:
            for item in items:
                self.pictures.pop(item, None)
        super().delete(*items)

    def cw(self):
        return logical(self.winfo_width())

    def ch(self):
        return logical(self.winfo_height())

    def _create(self, itemType, args, kw):
        if "width" in kw:
            kw["width"] = px(kw["width"])
        return super()._create(itemType, tuple(n * SCALE for n in args), kw)


def font(size=14, bold=False):
    return ("Microsoft YaHei UI", -px(size), "bold" if bold else "normal")


@lru_cache(32)
def measure(size, bold):
    return Font(font=font(size, bold)).measure


def fit(value, width, size=14, bold=False):
    width = px(width)
    length = measure(size, bold)
    if length(value) <= width:
        return value
    while value and length(value + "…") > width:
        value = value[:-1]
    return value + "…"


def label(parent, text, size=14, color=INK, bold=False, **kw):
    return tk.Label(
        parent, text=text, bg=parent["bg"], fg=color, font=font(size, bold), bd=0, padx=0, pady=0, **kw
    )


def canvas(parent, **kw):
    return Surface(parent, highlightthickness=0, bd=0, bg=parent["bg"], **kw)


def animations_enabled():
    enabled = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value)


def cancel(widget, key):
    jobs = vars(widget).setdefault("_motion", {})
    if key in jobs:
        widget.after_cancel(jobs.pop(key))


def animate(widget, key, ms, paint):
    cancel(widget, key)
    if not animations_enabled():
        paint(1.0)
        return
    start = time.perf_counter()

    def frame():
        widget._motion.pop(key, None)
        t = min(1.0, (time.perf_counter() - start) * 1000 / ms)
        paint(1 - (1 - t) ** 3)
        if t < 1:
            widget._motion[key] = widget.after(12, frame)

    frame()


def mix(a, b, t):
    return "#" + "".join(
        f"{round(x + (y - x) * t):02x}" for x, y in zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:]))
    )


@lru_cache(64)
def panel_image(w, h, r, color):
    # Only supersample one corner. Wide panels cost no extra high-resolution buffer.
    r = min(r, w // 2, h // 2)
    im = Image.new("RGBA", (w, h), color)
    if r:
        mask = Image.new("L", (r * 12, r * 12))
        ImageDraw.Draw(mask).ellipse((0, 0, r * 12 - 1, r * 12 - 1), fill=255)
        corner = mask.resize((r * 2, r * 2), Image.Resampling.LANCZOS).crop((0, 0, r, r))
        alpha = Image.new("L", (w, h), 255)
        for xy in [(0, 0), (0, h - r), (w - r, h - r), (w - r, 0)]:
            alpha.paste(corner, xy)
            corner = corner.transpose(Image.Transpose.ROTATE_90)
        im.putalpha(alpha)
    return ImageTk.PhotoImage(im)


def rect(c, x, y, w, h, r, color, **kw):
    image = panel_image(max(1, px(w)), max(1, px(h)), max(1, px(r)), color)
    return c.picture(x, y, image, anchor="nw", **kw)


@lru_cache(320)
def glyph(name, n, color):
    # Normalized 24-unit paths, rounded strokes and optical centering.
    m = n * 8
    im = Image.new("RGBA", (m, m))
    d = ImageDraw.Draw(im)

    def p(v):
        return round(v * (m - 1) / 24)

    def line(points, width=2):
        points = [(p(x), p(y)) for x, y in points]
        d.line(points, fill=color, width=p(width), joint="curve")
        r = p(width) / 2
        for x, y in points:
            d.ellipse((x - r, y - r, x + r, y + r), fill=color)

    def box(x, y, w, h, r):
        d.rounded_rectangle((p(x), p(y), p(x + w), p(y + h)), p(r), fill=color)

    def triangle(points):
        d.polygon([(p(x), p(y)) for x, y in points], fill=color)
        line(points + [points[0]], 2.45)

    if isinstance(name, int):
        # Split the triangle into two halves, then ease them into pause bars.
        t = name / 16
        for src, dst in [
            (
                [(6, 3.4), (13, 7.7), (13, 16.3), (6, 20.6)],
                [(5.8, 3.8), (8.6, 3.8), (8.6, 20.2), (5.8, 20.2)],
            ),
            (
                [(13, 7.7), (20, 12), (20, 12), (13, 16.3)],
                [(15.4, 3.8), (18.2, 3.8), (18.2, 20.2), (15.4, 20.2)],
            ),
        ]:
            triangle([(x + (a - x) * t, y + (b - y) * t) for (x, y), (a, b) in zip(src, dst)])
    elif name == "play":
        triangle([(6, 3.4), (20, 12), (6, 20.6)])
    elif name == "pause":
        for x in [4.6, 14.2]:
            box(x, 2.6, 5.2, 18.8, 1.6)
    elif name in ("next", "prev"):
        triangle([(2.9, 4), (15, 12), (2.9, 20)])
        box(17.5, 2.8, 3.9, 18.4, 1.55)
        if name == "prev":
            im = ImageOps.mirror(im)
    elif name == "stop":
        box(4, 4, 16, 16, 3.4)
    elif name == "folder":
        line(
            [
                (2, 8),
                (2, 5),
                (3, 4),
                (9, 4),
                (12, 7),
                (21, 7),
                (22, 8),
                (22, 19),
                (21, 20),
                (3, 20),
                (2, 19),
                (2, 8),
            ],
            1.85,
        )
    elif name == "repeat":
        line([(3, 12), (3, 9), (4, 7), (6, 6), (20, 6)])
        line([(17, 2.8), (20.3, 6), (17, 9.2)])
        line([(21, 12), (21, 15), (20, 17), (18, 18), (4, 18)])
        line([(7, 14.8), (3.7, 18), (7, 21.2)])
    elif name == "search":
        d.ellipse((p(3), p(3), p(17.5), p(17.5)), outline=color, width=p(2.3))
        line([(15.5, 15.5), (21, 21)], 2.3)
    elif name in ("down", "right"):
        line([(7.5, 4), (15.5, 12), (7.5, 20)], 2.5)
        if name == "down":
            im = im.transpose(Image.Transpose.ROTATE_270)
    elif name == "library":
        for x in [3, 9]:
            box(x, 3, 2.4, 18, 1)
        line([(15, 4), (21, 20)], 2.5)
    elif name == "add":
        line([(3, 12), (21, 12)], 2.3)
        line([(12, 3), (12, 21)], 2.3)
    elif name == "check":
        line([(3, 12), (9, 18), (21, 5)], 2.6)
    elif name == "close":
        line([(5, 5), (19, 19)])
        line([(19, 5), (5, 19)])
    elif name == "upload":
        line([(5, 10), (12, 3), (19, 10)])
        line([(12, 4), (12, 16)])
        line([(3, 16), (3, 20), (21, 20), (21, 16)])
    elif name == "convert":
        line([(3, 7), (21, 7), (17, 3)])
        line([(21, 17), (3, 17), (7, 21)])
    elif name == "sort":
        line([(6, 20), (6, 4), (2, 8)])
        line([(18, 4), (18, 20), (22, 16)])
    elif name == "refresh":
        d.arc((p(3), p(3), p(21), p(21)), start=-42, end=265, fill=color, width=p(2))
        line([(15, 7), (21, 7), (21, 1.8)])
    elif name == "music":
        line([(8, 17), (8, 6), (20, 3), (20, 15)], 2.2)
        line([(8, 9), (20, 6)], 2.2)
        for x, y in [(2, 15), (14, 13)]:
            box(x, y, 7, 6, 3)
    else:
        raise ValueError(name)
    return ImageTk.PhotoImage(im.resize((n, n), Image.Resampling.LANCZOS))


def icon(c, x, y, name, color=INK, size=16, **kw):
    return c.picture(x, y, glyph(name, max(1, px(size)), color), **kw)


def txt(c, x, y, s, size=14, color=INK, bold=False, anchor="w", **kw):
    return c.create_text(x, y, text=s, font=font(size, bold), fill=color, anchor=anchor, **kw)


class Button(Surface):
    def __init__(self, parent, cmd, s="", symbol=None, w=38, h=38, kind="plain", **kw):
        super().__init__(
            parent,
            width=w,
            height=h,
            bg=parent["bg"],
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            takefocus=True,
            **kw,
        )
        self.cmd, self.s, self.symbol, self.kind = cmd, s, symbol, kind
        self.active = self.hover = self.disabled = False
        self.tip_timer = None
        self.tip = None
        self.bind("<Configure>", self.draw)
        self.bind("<Unmap>", self.hide_tip)
        self.heat = self.depth = self.phase = 0.0
        self.bind("<ButtonPress-1>", self.press)
        for event in ("<Enter>", "<Leave>", "<FocusIn>", "<FocusOut>"):
            self.bind(event, self.highlight)
        self.bind("<ButtonRelease-1>", self.invoke)
        self.bind("<Return>", self.invoke)
        self.bind("<space>", self.invoke)

    def hide_tip(self, *_):
        if self.tip_timer:
            self.after_cancel(self.tip_timer)
            self.tip_timer = None
        if self.tip:
            self.tip.destroy()
            self.tip = None

    def show_tip(self):
        self.tip_timer = None
        caption = {
            "refresh": "重新扫描曲库",
            "prev": "上一轨",
            "next": "下一轨",
            "play": "播放  ·  空格",
            "pause": "暂停  ·  空格",
            "stop": "停止播放",
            "repeat": "关闭单曲循环" if self.active else "单曲循环",
            "folder": "打开当前音轨所在文件夹",
            "close": "清空搜索",
        }.get(self.symbol)
        if not caption or self.s or not self.winfo_ismapped():
            return
        self.tip = tk.Toplevel(self)
        self.tip.overrideredirect(True)
        self.tip.configure(bg=INK)
        label(self.tip, caption, 12, BG).pack(padx=px(9), pady=px(5))
        self.tip.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - self.tip.winfo_width()) // 2
        y = self.winfo_rooty() - self.tip.winfo_height() - px(6)
        self.tip.geometry(
            f"+{max(0, min(x, self.winfo_screenwidth() - self.tip.winfo_width()))}+{max(0, y)}"
        )

    def state(self, options):
        self.disabled = "disabled" in options
        self.configure(cursor="" if self.disabled else "hand2")
        self.draw()

    def instate(self, options):
        return self.disabled if "disabled" in options else not self.disabled

    def tween(self, attr, target, ms):
        start = getattr(self, attr)

        def paint(t):
            setattr(self, attr, start + (target - start) * t)
            self.draw()

        animate(self, attr, ms, paint)

    def transport(self, playing):
        target = "pause" if playing else "play"
        if self.symbol != target:
            self.symbol = target
            self.tween("phase", float(playing), 160)
        else:
            self.draw()

    def press(self, e):
        self.hide_tip()
        if not self.disabled:
            self.tween("depth", 1, 80)

    def invoke(self, e=None):
        self.tween("depth", 0, 145)
        if not self.disabled and (
            not e
            or e.keysym != "??"
            or 0 <= e.x < self.winfo_width()
            and 0 <= e.y < self.winfo_height()
        ):
            self.cmd()
        return "break"

    def highlight(self, e):
        self.hide_tip()
        if e.type == tk.EventType.Enter and not self.s:
            self.tip_timer = self.after(550, self.show_tip)
        self.hover = e.type in (tk.EventType.Enter, tk.EventType.FocusIn)
        self.tween("heat", float(self.hover), 135)

    def draw(self, *_):
        self.delete("all")
        w, h = self.cw(), self.ch()
        nav = self.kind == "nav"
        primary = self.kind in ("primary", "round")
        if primary:
            bg, fg = mix(RED, "#ce133b", self.heat), BG
        elif self.active:
            bg, fg = mix("#ffe2e9" if nav else SOFT, "#ffdae3", self.heat), RED
        else:
            bg, fg = mix(GRAY if self.kind == "gray" else self["bg"], "#ebebef", self.heat), INK
        if self.disabled:
            bg, fg = GRAY, "#aaaab2"
        if self.kind == "round":
            diameter = max(
                1,
                round(
                    min(self.winfo_width(), self.winfo_height())
                    * (0.91 + 0.077 * self.heat - 0.085 * self.depth)
                ),
            )
            image = panel_image(diameter, diameter, diameter // 2, bg)
            self.picture(w / 2, h / 2, image)
        else:
            inset = self.depth * 1.6
            rect(self, inset, inset, w - inset * 2, h - inset * 2, 10, bg)
        if self.symbol:
            icon(
                self,
                23 if nav else w / 2 if not self.s else 21,
                h / 2,
                round(self.phase * 16) if self.kind == "round" else self.symbol,
                RED if nav and not self.disabled else fg,
                (20 if self.kind == "round" else 19 if not self.s else 18 if nav else 15)
                * (1 - 0.1 * self.depth),
            )
        if self.s:
            txt(
                self,
                45 if nav else w / 2 + (10 if self.symbol else 0),
                h / 2,
                self.s,
                15 if nav else 14,
                fg,
                self.active or primary,
                "w" if nav else "center",
            )


@lru_cache(64)
def art(song, size):
    # A stable, locally generated print for each song.
    key = int.from_bytes(hashlib.sha1(song.encode()).digest()[:4], "big")
    rng = np.random.default_rng(key)
    palettes = [
        ["180f39", "701544", "eb3358", "ff8659", "ffedbb"],
        ["0d103b", "403197", "7358f1", "de91fe", "ffe5d8"],
        ["081f34", "125978", "0db6be", "a1e9cd", "ffefa2"],
        ["151031", "1d41ae", "258ffa", "a2def5", "fff7ee"],
        ["310f2d", "ad2246", "fa644f", "ffb143", "fffbc8"],
    ]
    colors = np.array([list(bytes.fromhex(s)) for s in palettes[key % len(palettes)]])
    if key % len(palettes) == 2 and (key // 5) % 2:
        colors = colors[:, [2, 0, 1]]
    y, x = np.mgrid[-1:1:320j, -1:1:320j]
    a = rng.uniform(-1.3, 1.3)
    u, v = x * np.cos(a) + y * np.sin(a), y * np.cos(a) - x * np.sin(a)
    z = 0.48 + 0.31 * v + 0.16 * np.sin(3 * u)
    for i in range(5):
        d = v + 0.98 - i * 0.46 + 0.38 * np.sin(2.6 * u + i * 0.72 + key % 5) + 0.14 * u * u
        z = np.where(d > 0, 0.12 + 0.78 * np.exp(-d * 3) + 0.17 * np.sin(4 * u + i * 2) + d * 0.16, z)
    pixels = np.stack([np.interp(z, [0, 0.26, 0.55, 0.79, 1], ch) for ch in colors.T], axis=2)
    img = Image.fromarray(np.clip(pixels + rng.normal(0, 6, (320, 320, 1)), 0, 255).astype("uint8"))
    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 319, 319), radius=32, fill=255)
    img.putalpha(mask)
    return ImageTk.PhotoImage(img.resize((px(size), px(size)), Image.Resampling.LANCZOS))


@lru_cache(1)
def vinyl():
    y, x = np.mgrid[-1:1:480j, -1:1:480j]
    r = np.hypot(x, y)
    g = 23 + 9 * np.sin(r * 390) + 48 * np.cos(2 * np.arctan2(y, x) + 0.85) ** 8
    p = np.stack([g, g, g + 4, (r < 1) * 255], axis=2).astype("uint8")
    p[r < 0.35] = [246, 75, 92, 255]
    p[r < 0.05] = [252, 233, 235, 255]
    return ImageTk.PhotoImage(Image.fromarray(p).resize((px(144), px(144)), Image.Resampling.LANCZOS))

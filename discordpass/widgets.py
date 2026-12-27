"""Arayuzun cizim katmani: renkler, yumusak kenarli sekiller, bilesenler.

Tkinter'in kendi dugmeleri 90'lardan kalma gorunur ve Canvas sekilleri
kenar yumusatma yapmaz. Yuvarlak koseleri, simgeleri ve grafigi piksel piksel
kendimiz hesaplayip resme ceviriyoruz; boylece ek paket gerekmiyor.
"""

from __future__ import annotations

import math
import struct
import tkinter as tk
import zlib
from tkinter import font as tkfont

BG = "#0c0c0f"
SIDE = "#111115"
SURFACE = "#17171c"
RAISED = "#24242b"
RAISED_HI = "#2f2f38"
LINE = "#2b2b34"
TEXT = "#f4f4f6"
MUTED = "#a6a6b2"
FAINT = "#5e5e6a"
ACCENT = "#e3173e"
ACCENT_HI = "#f5315a"
GREEN = "#2fd07f"
AMBER = "#f2b13c"
ERROR = "#ff7a8a"

# Kara parcalari, 76x28 nokta (onaltilik satirlar). Natural Earth, kamu mali.
WORLD = """
007df87f00008fff9c0 ffffffffff060000000 7fff843003fffffffff 21ff8e0013bffffff10
00ffff001bfffffff10 007ffe800ffffffff00 003ffe000fe6ffffc00 003ff80018fefffe800
003ff0001e0ffffe200 001fa0003ffffffe000 000e00007fff7ffe000 000340007fffcf78000
0001c0007ffb0630000 000000007fff0438000 00001f003fff0020000 00000fc001fe0026000
00001fe001fc0014600 00001ff801f80000180 00000ff800fc0000000 00000ff001f90000f80
000007f001f20003f80 000007e000f20007fc0 000007c000f00003fc0 00000780004000023c0
0000070000000000000 00000e0000000000000 00000c0000000000000 00000c0000000000000
""".split()
WORLD_COLUMNS = 76
HOME = (44, 7)              # Turkiye'nin haritadaki noktasi


# ------------------------------------------------------------------- cizim

def _rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
    """a ile b arasinda t oraninda (0..1) bir renk."""
    return "#%02x%02x%02x" % tuple(
        round(x + (y - x) * t) for x, y in zip(_rgb(a), _rgb(b)))


def _png(width, rows, alpha=False):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))
    raw = b"".join(b"\0" + bytes(row) for row in rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, 6 if alpha else 2,
                                         0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def _rounded(x, y, w, h, r):
    """(x, y) pikselinin yuvarlak koseli dikdortgence kaplanan orani."""
    dx = max(r - x - 0.5, x + 0.5 - (w - r), 0)
    dy = max(r - y - 0.5, y + 0.5 - (h - r), 0)
    return min(1.0, max(0.0, r - math.hypot(dx, dy) + 0.5))


class Bitmap:
    """Uzerine kenar yumusatmali sekiller cizilebilen RGB tuval."""

    def __init__(self, w, h, color):
        self.w, self.h = w, h
        self.rows = [bytearray(bytes(_rgb(color)) * w) for _ in range(h)]

    def fade(self, start, stop, color, amount):
        """start..stop arasinda soldan saga color'a dogru gecis."""
        row, c = self.rows[0], _rgb(color)
        for x in range(max(0, start), self.w):
            t = min(1.0, (x - start) / max(1, stop - start))
            t = t * t * (3 - 2 * t) * amount
            for k in range(3):
                row[3 * x + k] = round(row[3 * x + k] + (c[k] - row[3 * x + k]) * t)
        self.rows = [bytearray(row) for _ in range(self.h)]

    def blend(self, x, y, rgb, a):
        if a > 0 and 0 <= x < self.w and 0 <= y < self.h:
            row, i = self.rows[y], 3 * x
            for k in range(3):
                row[i + k] = round(row[i + k] + (rgb[k] - row[i + k]) * a)

    def line(self, points, width, color, alpha=1.0):
        """Yuvarlak uclu cizgi; tek nokta verilirse daire."""
        rgb, r, cover = _rgb(color), width / 2, {}
        for (x1, y1), (x2, y2) in zip(points, points[1:] or points):
            dx, dy = x2 - x1, y2 - y1
            length = dx * dx + dy * dy
            for y in range(int(min(y1, y2) - r - 1), int(max(y1, y2) + r + 2)):
                # bu satirda cizginin gecebilecegi aralik; gerisine bakma
                ends = [x1 + dx * min(1, max(0, (y + s - y1) / dy)) if dy else x
                        for s, x in ((-r - 1, x1), (r + 2, x2))]
                for x in range(int(min(ends) - r - 1), int(max(ends) + r + 2)):
                    px, py = x + 0.5 - x1, y + 0.5 - y1
                    t = min(1, max(0, (px * dx + py * dy) / length)) if length else 0
                    a = r - math.hypot(px - t * dx, py - t * dy) + 0.5
                    if a > 0:
                        cover[x, y] = max(cover.get((x, y), 0), min(1, a))
        for (x, y), a in cover.items():
            self.blend(x, y, rgb, a * alpha)

    def polygon(self, points, color):
        """Ici dolu cokgen. Her piksel satiri sekiz ince seritte taranir."""
        rgb, strips = _rgb(color), 8
        edges = list(zip(points, points[1:] + points[:1]))
        top, bottom = min(y for _, y in points), max(y for _, y in points)
        for y in range(int(top), min(self.h, math.ceil(bottom))):
            cover = [0.0] * (self.w + 1)
            for strip in range(strips):
                at = y + (strip + 0.5) / strips
                cuts = sorted(x1 + (at - y1) * (x2 - x1) / (y2 - y1)
                              for (x1, y1), (x2, y2) in edges if (y1 <= at) != (y2 <= at))
                for a, b in zip(cuts[::2], cuts[1::2]):
                    for x in range(max(0, int(a)), min(self.w, math.ceil(b))):
                        cover[x] += (min(b, x + 1) - max(a, x)) / strips
            for x, a in enumerate(cover):
                self.blend(x, y, rgb, min(1.0, a))

    def diagonal(self, *colors):
        """Sol ustten sag alta renk gecisi; butun tuvali boyar."""
        steps, parts = self.w + self.h, len(colors) - 1
        ramp = bytearray()
        for i in range(steps):
            t = i / steps * parts
            k = int(t)
            ramp += bytes(_rgb(mix(colors[k], colors[k + 1], t - k)))
        self.rows = [ramp[3 * y:3 * (y + self.w)] for y in range(self.h)]

    def fill_below(self, points, color):
        """Cizginin altini tuvalin dibine kadar doldurur."""
        tops, start = [], int(points[0][0])
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            tops += [int(y1 + (y2 - y1) * (x - x1) / (x2 - x1)) + 1
                     for x in range(int(x1), int(x2))]
        if not tops:
            return
        ink, full = bytes(_rgb(color)), max(tops)
        for y in range(min(tops), full):
            row = self.rows[y]
            for x, top in enumerate(tops, start):
                if y >= top:
                    row[3 * x:3 * x + 3] = ink
        for y in range(full, self.h):
            self.rows[y][3 * start:3 * (start + len(tops))] = ink * len(tops)

    def round_corners(self, r, bg):
        edge, rgb = math.ceil(r), _rgb(bg)
        for y in list(range(edge)) + list(range(self.h - edge, self.h)):
            for x in list(range(edge)) + list(range(self.w - edge, self.w)):
                self.blend(x, y, rgb, 1 - _rounded(x, y, self.w, self.h, r))

    def png(self):
        return _png(self.w, self.rows)

    def cutout(self, r):
        """RGBA satirlari; yuvarlatilan koselerin disi saydam."""
        rows = []
        for y, row in enumerate(self.rows):
            out = bytearray()
            for x in range(self.w):
                out += row[3 * x:3 * x + 3]
                out.append(round(255 * _rounded(x, y, self.w, self.h, r)))
            rows.append(out)
        return rows


def rounded_png(w, h, r, fill, bg, border=None, border_width=1):
    """Yuvarlak koseli dikdortgen. Yalnizca kose satirlari hesaplanir."""
    r = min(r, w / 2, h / 2)
    edge = math.ceil(r) + border_width

    def pixel(x, y):
        color = bg
        if border:
            color = mix(color, border, _rounded(x, y, w, h, r))
            b = border_width
            inner = 0.0
            if b <= x < w - b and b <= y < h - b:
                inner = _rounded(x - b, y - b, w - 2 * b, h - 2 * b, max(0, r - b))
        else:
            inner = _rounded(x, y, w, h, r)
        return bytes(_rgb(mix(color, fill, inner)))

    def row(y):
        if 2 * edge >= w:
            return b"".join(pixel(x, y) for x in range(w))
        left = [pixel(x, y) for x in range(edge)]
        return b"".join(left) + pixel(edge, y) * (w - 2 * edge) + b"".join(left[::-1])

    if 2 * edge >= h:
        return _png(w, [row(y) for y in range(h)])
    top = [row(y) for y in range(edge)]
    return _png(w, top + [row(edge)] * (h - 2 * edge) + top[::-1])


# 24x24 izgarada cizgiler: (noktalar, kalinlik)
ICONS = {
    "home": (([(4, 11.5), (12, 4.5), (20, 11.5)], 2),
             ([(6.5, 11), (6.5, 19.5), (17.5, 19.5), (17.5, 11)], 2)),
    "pulse": (([(3, 12.5), (7.5, 12.5), (10, 6), (14, 18.5), (16.5, 12.5), (21, 12.5)], 2),),
    "list": (([(9, 6.5), (20, 6.5)], 2), ([(9, 12), (20, 12)], 2),
             ([(9, 17.5), (20, 17.5)], 2), ([(4.5, 6.5)], 2.6), ([(4.5, 12)], 2.6),
             ([(4.5, 17.5)], 2.6)),
    "pc": (([(4, 5.5), (20, 5.5), (20, 15.5), (4, 15.5), (4, 5.5)], 1.8),
           ([(9, 19.5), (15, 19.5)], 1.8)),
    "server": (([(5, 4.5), (19, 4.5), (19, 10.5), (5, 10.5), (5, 4.5)], 1.8),
               ([(5, 13.5), (19, 13.5), (19, 19.5), (5, 19.5), (5, 13.5)], 1.8),
               ([(8.5, 7.5)], 2.2), ([(8.5, 16.5)], 2.2)),
    "chat": (([(5, 6), (19, 6), (19, 15), (12, 15), (8, 19), (8, 15), (5, 15), (5, 6)], 2),
             ([(9, 10.5)], 2.4), ([(12, 10.5)], 2.4), ([(15, 10.5)], 2.4)),
}

# Programin isareti: ileri ok biciminde bolunmus bir konusma balonu.
# 256x256 izgarada koseler: (x, y, yuvarlaklik)
LOGO = (((44, 60, 30), (123, 60, 7), (149, 116, 8), (123, 172, 7), (108, 172, 5),
         (74, 209, 8), (74, 172, 0), (44, 172, 30)),
        ((147, 60, 7), (212, 60, 30), (212, 172, 30), (147, 172, 7), (173, 116, 8)))
LOGO_COLORS = ("#ff4766", ACCENT, "#980c2d")


def _soften(corners):
    """Koseleri egriye cevirip duz bir nokta listesi verir."""
    points = []
    for i, (x, y, r) in enumerate(corners):
        ends = []
        for nx, ny, _ in (corners[i - 1], corners[(i + 1) % len(corners)]):
            t = r / math.hypot(nx - x, ny - y)
            ends.append((x + (nx - x) * t, y + (ny - y) * t))
        (ax, ay), (bx, by) = ends
        for step in range(13 if r else 1):
            t = step / 12
            # agirlikli egri: dik koselerde tam ceyrek daire
            a, m, b = (1 - t) ** 2, math.sqrt(2) * t * (1 - t), t * t
            points.append(((a * ax + m * x + b * bx) / (a + m + b),
                           (a * ay + m * y + b * by) / (a + m + b)) if r else (x, y))
    return points


def _draw_logo(art, size, color, zoom):
    # Balonun kenarlari tam piksele otursun, yarik kucuk boyda da kapanmasin.
    left = round(size * (1 - zoom * 168 / 256) / 2)
    k = (size - 2 * left) / 168
    top = round(size / 2 - 68 * k)
    push = max(0, 2 - 24 * k)
    for corners, shift in zip(LOGO, (-push, 0)):
        art.polygon([(left + (x - 44) * k + (shift if 100 < x < 160 else 0),
                      top + (y - 60) * k) for x, y in _soften(corners)], color)


def app_icon(size):
    """Programin simgesi, RGBA satirlari olarak."""
    art = Bitmap(size, size, ACCENT)
    art.diagonal(*LOGO_COLORS)
    _draw_logo(art, size, "#ffffff", 1.14 if size <= 24 else 1.06)
    return art.cutout(size * 0.24)


def app_icon_png(size):
    return _png(size, app_icon(size), alpha=True)


def icon_png(name, size, color, fill, bg, radius=0):
    """fill zeminli karenin ortasinda bir simge."""
    art = Bitmap(size, size, fill)
    if name == "logo":
        if fill == ACCENT:
            art.diagonal(*LOGO_COLORS)
        _draw_logo(art, size, color,
                   0.86 if radius * 2 >= size else 1.06)    # dairenin kosesi yok
    else:
        k = size / 24 * (0.72 if radius else 1)     # rozet: simge kareden biraz kucuk
        off = (size - 24 * k) / 2
        for points, width in ICONS[name]:
            art.line([(off + x * k, off + y * k) for x, y in points], width * k, color)
    if radius:
        art.round_corners(radius, bg)
    return art.png()


def banner_png(w, h, r, scale):
    """Kirmizi isikli zemin uzerinde noktali dunya haritasi."""
    art = Bitmap(w, h, SURFACE)
    art.fade(round(w * 0.48), w, ACCENT, 0.42)
    pitch = h * 0.94 / len(WORLD)
    left = w - WORLD_COLUMNS * pitch * 0.97
    for row, bits in enumerate(WORLD):
        bits = int(bits, 16)
        for col in range(WORLD_COLUMNS):
            if bits >> (WORLD_COLUMNS - 1 - col) & 1:
                x = left + (col + 0.5) * pitch
                near = min(1, max(0, (x - w * 0.50) / (w * 0.22)))     # yazinin altinda sonsun
                if near:
                    art.line([(x, h * 0.05 + (row + 0.5) * pitch)], pitch * 0.5,
                             "#ffffff", 0.20 * near)
    x, y = left + (HOME[0] + 0.5) * pitch, h * 0.05 + (HOME[1] + 0.5) * pitch
    art.line([(x, y)], 15 * scale, ACCENT_HI, 0.35)
    art.line([(x, y)], 7 * scale, "#ffffff")
    art.round_corners(r, BG)
    return art.png()


class Theme:
    """Olcek (Windows ekran buyutmesi), yazi tipleri ve resim onbellegi."""

    def __init__(self, root):
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        families = set(tkfont.families(root))
        base = next((f for f in ("Segoe UI", "Selawik", "Noto Sans")
                     if f in families), "TkDefaultFont")
        semi = next((f for f in ("Segoe UI Semibold", "Selawik Semibold")
                     if f in families), None)

        def font(px, strong=False):
            return tkfont.Font(root, family=semi if strong and semi else base,
                               size=-self.px(px),
                               weight="bold" if strong and not semi else "normal")

        self.title = font(24, True)
        self.number = font(20, True)
        self.strong = font(14, True)
        self.body = font(13)
        self.small = font(12)
        self._images = {}

    def px(self, value):
        return round(value * self.scale)

    def _cached(self, key, make):
        if key not in self._images:
            if len(self._images) > 300:
                self._images.clear()        # pencere surekli boyutlanirsa sismesin
            self._images[key] = tk.PhotoImage(data=make())
        return self._images[key]

    def rounded(self, w, h, r, fill, bg, border=None, border_width=1):
        r, border_width = self.px(r), max(1, self.px(border_width))
        return self._cached((w, h, r, fill, bg, border, border_width),
                            lambda: rounded_png(w, h, r, fill, bg, border, border_width))

    def icon(self, name, size, color, fill, bg=None, radius=0):
        size, radius = self.px(size), self.px(radius)
        return self._cached((name, size, color, fill, bg, radius),
                            lambda: icon_png(name, size, color, fill, bg, radius))

    def dot(self, size, color, bg):
        return self.rounded(self.px(size), self.px(size), size / 2, color, bg)


# --------------------------------------------------------------- bilesenler

class Card(tk.Canvas):
    """Yuvarlak koseli yuzey; icine normal sekilde pack edilebilir."""

    def __init__(self, master, theme, fill=SURFACE, radius=12, padx=18, pady=14):
        super().__init__(master, bg=master["bg"], highlightthickness=0, bd=0)
        self.theme, self.fill, self.radius = theme, fill, radius
        self.bind("<Configure>", self._draw)
        self.inner = tk.Frame(self, bg=fill)
        self.inner.pack(fill="both", expand=True, padx=theme.px(padx), pady=theme.px(pady))

    def _draw(self, event):
        self._image = self.theme.rounded(event.width, event.height, self.radius,
                                         self.fill, self["bg"])
        self.delete("all")
        self.create_image(0, 0, image=self._image, anchor="nw")


class _Pressable(tk.Canvas):
    """Fare ve klavyeyle basilabilen, kendi cizilen bilesenlerin temeli."""

    def __init__(self, master, theme, command, height, width=1, bg=None):
        super().__init__(master, bg=bg or master["bg"], highlightthickness=0, bd=0,
                         height=theme.px(height), width=width, takefocus=1,
                         cursor="hand2")
        self.theme, self.command = theme, command
        self.enabled, self.hover, self.pressed = True, False, False
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False, pressed=False))
        self.bind("<ButtonPress-1>", lambda e: self._set(pressed=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda e: self._invoke())
        self.bind("<space>", lambda e: self._invoke())
        self.bind("<FocusIn>", lambda e: self.draw())
        self.bind("<FocusOut>", lambda e: self.draw())

    def _set(self, **state):
        for key, value in state.items():
            setattr(self, key, value)
        self.draw()

    def _release(self, _event):
        inside = self.pressed and self.hover
        self._set(pressed=False)
        if inside:
            self._invoke()

    def _invoke(self):
        if self.enabled:
            self.command()

    def enable(self, enabled):
        if enabled != self.enabled:
            self.config(cursor="hand2" if enabled else "arrow",
                        takefocus=1 if enabled else 0)
            self._set(enabled=enabled)

    @property
    def focused(self):
        return self.enabled and self.focus_get() is self

    def background(self, radius, fill, border=None, border_width=1):
        w, h = self.winfo_width(), self.winfo_height()
        self._image = self.theme.rounded(w, h, radius, fill, self["bg"],
                                         border, border_width)
        self.delete("all")
        self.create_image(0, 0, image=self._image, anchor="nw")
        return w, h

    def draw(self):
        if self.winfo_width() > 1:
            self.render()

    def render(self):
        raise NotImplementedError


class Button(_Pressable):
    """kind: primary (tek ana eylem) ya da secondary."""

    COLORS = {                 # normal, uzerinde, yazi
        "primary": (ACCENT, ACCENT_HI, "#ffffff"),
        "secondary": (RAISED, RAISED_HI, TEXT),
    }

    def __init__(self, master, theme, text, command, kind="secondary", height=36,
                 pad=18, bg=None):
        self.font = theme.strong if height > 34 else theme.small
        super().__init__(master, theme, command, height, bg=bg)
        self.kind, self.text, self.pad = kind, text, pad
        self.fit()

    def fit(self):
        self.config(width=self.font.measure(self.text) + 2 * self.theme.px(self.pad))

    def set(self, text=None, kind=None):
        if (text or self.text, kind or self.kind) != (self.text, self.kind):
            self.text, self.kind = text or self.text, kind or self.kind
            self.fit()
            self.draw()

    def render(self):
        normal, hover, ink = self.COLORS[self.kind]
        fill = hover if self.hover and self.enabled else normal
        if self.pressed and self.enabled:
            fill = mix(fill, "#000000", 0.18)
        if not self.enabled:
            fill, ink = mix(fill, self["bg"], 0.6), mix(ink, self["bg"], 0.5)
        w, h = self.background(8, fill, TEXT if self.focused else None, 2)
        self.create_text(w // 2, h // 2, text=self.text, fill=ink, font=self.font)


class NavItem(_Pressable):
    """Kenar menusunun bir satiri."""

    def __init__(self, master, theme, icon, text, command):
        super().__init__(master, theme, command, height=42)
        self.icon, self.text, self.active = icon, text, False

    def select(self, active):
        if active != self.active:
            self._set(active=active)

    def render(self):
        px = self.theme.px
        fill = (mix(SIDE, ACCENT, 0.20) if self.active else
                RAISED if self.hover else SIDE)
        _w, h = self.background(8, fill, TEXT if self.focused else None, 2)
        ink = TEXT if self.active or self.hover else MUTED
        if self.active:
            self._bar = self.theme.rounded(px(3), px(18), 1.5, ACCENT_HI, fill)
            self.create_image(px(1), h // 2, image=self._bar, anchor="w")
        self._icon = self.theme.icon(self.icon, 20,
                                     ACCENT_HI if self.active else ink, fill)
        self.create_image(px(14), h // 2, image=self._icon, anchor="w")
        self.create_text(px(44), h // 2, text=self.text, anchor="w", fill=ink,
                         font=self.theme.strong if self.active else self.theme.body)


class Segmented(_Pressable):
    """Yan yana iki secenekten biri."""

    def __init__(self, master, theme, options, command, bg=None, height=42):
        self.options, self.value = options, options[0][0]
        self.cells = [theme.body.measure(text) + theme.px(30) for _key, text in options]
        super().__init__(master, theme, command, height, bg=bg,
                         width=sum(self.cells) + theme.px(8))
        self.bind("<Left>", lambda e: self._pick(0))
        self.bind("<Right>", lambda e: self._pick(1))

    def _release(self, event):
        inside = self.pressed and self.hover
        self._set(pressed=False)
        if inside:
            self._pick(int(event.x > self.cells[0] + self.theme.px(4)))

    def _invoke(self):          # bosluk / Enter: digerine gec
        self._pick(1 - [k for k, _t in self.options].index(self.value))

    def _pick(self, index):
        key = self.options[index][0]
        if self.enabled and key != self.value:
            self.command(key)

    def select(self, value):
        if value != self.value:
            self._set(value=value)

    def render(self):
        pad = self.theme.px(4)
        w, h = self.background(8, BG, TEXT if self.focused else LINE,
                               2 if self.focused else 1)
        x = pad
        for (key, text), cell in zip(self.options, self.cells):
            chosen = key == self.value
            if chosen:
                fill = RAISED_HI if self.enabled else RAISED
                self._chip = self.theme.rounded(cell, h - 2 * pad, 6, fill, BG)
                self.create_image(x, pad, image=self._chip, anchor="nw")
            ink = TEXT if chosen else MUTED
            if not self.enabled:
                ink = MUTED if chosen else FAINT
            self.create_text(x + cell // 2, h // 2, text=text, fill=ink,
                             font=self.theme.body)
            x += cell


class Banner(tk.Canvas):
    """Ust kart: uygulama, durum ve ana eylemler (dugmeler place ile konur)."""

    HEIGHT = 212

    def __init__(self, master, theme):
        super().__init__(master, bg=BG, height=theme.px(self.HEIGHT), width=1,
                         highlightthickness=0, bd=0)
        self.theme, self._pending = theme, None
        self._image, self._size = None, 0
        self.state = dict(app="", title="", detail="", color=FAINT, error=False)
        self.bind("<Configure>", self._resized)

    def set(self, **state):
        state = {**self.state, **state}
        if state != self.state:
            self.state = state
            self.draw()

    def _resized(self, _event):
        # Zemini her pikselde yeniden hesaplamak yerine boyutlanma durunca
        if self._pending:
            self.after_cancel(self._pending)
        self._pending = self.after(30 if self._image else 1, self.draw)

    def draw(self):
        px, t = self.theme.px, self.theme
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1:
            return
        if self._size != w:
            self._image = tk.PhotoImage(data=banner_png(w, h, px(14), t.scale))
            self._size = w
        s = self.state
        self._badge = t.icon("chat", 46, "#ffffff", ACCENT, SURFACE, 12)
        self._dot = t.dot(11, s["color"], SURFACE)
        self.delete("all")
        self.create_image(0, 0, image=self._image, anchor="nw")
        self.create_image(px(22), px(20), image=self._badge, anchor="nw")
        self.create_text(px(82), px(18), text="Discord", anchor="nw", fill=TEXT,
                         font=t.title)
        self.create_text(px(83), px(49), text=s["app"], anchor="nw", fill=MUTED,
                         font=t.small)
        self.create_image(px(24), px(93), image=self._dot, anchor="w")
        self.create_text(px(44), px(93), text=s["title"], anchor="w", fill=TEXT,
                         font=t.strong)
        self.create_text(px(22), px(107), text=s["detail"], anchor="nw",
                         fill=ERROR if s["error"] else MUTED, font=t.small,
                         width=min(w - px(44), px(430)))


class Route(tk.Canvas):
    """Bilgisayar -> discordpass -> Discord; veri akarken noktalar ilerler."""

    def __init__(self, master, theme):
        super().__init__(master, bg=master["bg"], height=theme.px(84), width=1,
                         highlightthickness=0, bd=0)
        self.theme = theme
        self.live, self.moving, self.server = False, False, ""
        self.bind("<Configure>", lambda e: self.draw(0))

    def draw(self, tick):
        px, t = self.theme.px, self.theme
        w, bg = self.winfo_width(), self["bg"]
        if w <= 1:
            return
        self.delete("all")
        self._keep = []
        y, half = px(22), px(20)
        spots = (px(64), w // 2, w - px(64))
        color = ACCENT_HI if self.live else AMBER if self.moving else FAINT
        for a, b in zip(spots, spots[1:]):
            start, end = a + half + px(10), b - half - px(10)
            if self.live:
                self.create_rectangle(start, y - px(1), end, y + px(1),
                                      fill=mix(bg, color, 0.55), width=0)
            step = px(34) if self.live else px(12)
            shift = tick * px(3) % step if self.live or self.moving else 0
            dot = t.dot(6 if self.live else 3, "#ffffff" if self.live else color, bg)
            self._keep.append(dot)
            for x in range(start + px(4) + shift, end - px(3), step):
                self.create_image(x, y, image=dot)
        for x, icon, name, note in zip(
                spots, ("pc", "logo", "server"),
                ("Bilgisayarın", "discordpass", "Discord"),
                ("", "Şifreli DNS + paket bölme", self.server)):
            on = self.live or icon == "pc"
            image = t.icon(icon, 40, "#ffffff" if on else MUTED,
                           ACCENT if self.live and icon == "logo" else RAISED_HI if on
                           else RAISED, bg, 20)
            self._keep.append(image)
            self.create_image(x, y, image=image)
            self.create_text(x, y + px(33), text=name, fill=TEXT, font=t.small)
            if note:
                self.create_text(x, y + px(49), text=note, fill=MUTED, font=t.small)


class Graph(tk.Canvas):
    """Son iki dakikanin gecikmesi. Basarisiz olcumde cizgi kopar."""

    def __init__(self, master, theme, points, every):
        super().__init__(master, bg=master["bg"], height=theme.px(90), width=1,
                         highlightthickness=0, bd=0)
        self.theme, self.points, self.every = theme, points, every
        self.values, self._mouse, self._image = [], None, None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", lambda e: self._point(e.x))
        self.bind("<Leave>", lambda e: self._point(None))

    def set(self, values):
        if values != self.values:
            self.values = values
            self.draw()

    def _point(self, x):
        self._mouse = x
        self._hover()

    def draw(self):
        px, t, bg = self.theme.px, self.theme, self["bg"]
        w, h = self.winfo_width(), self.winfo_height()
        if w <= px(80) or h <= px(40):
            return
        self.delete("all")
        known = [v for v in self.values if v is not None]
        if not known:
            self.create_text(w // 2, h // 2, fill=MUTED, font=t.small,
                             text="Bağlanınca gecikme burada görünür"
                             if not self.values else "Discord sunucusu yanıt vermiyor")
            return
        top = next(n for n in (20, 50, 100, 200, 400, 1000, 2000, 5000)
                   if n >= max(known) * 1.1 or n == 5000)
        left, bottom = px(44), h - px(20)
        gw, gh = w - left, bottom - px(8)
        self._box = (left, px(8), gw, gh, top)
        art = Bitmap(gw, gh, bg)
        runs, run = [], []
        for i, value in enumerate(self.values):
            if value is None:
                run = []
            else:
                if not run:
                    runs.append(run)
                run.append(self._spot(i, value))
        for run in runs:
            art.fill_below(run, mix(bg, ACCENT_HI, 0.10))
        for y in (0, gh // 2, gh - 1):
            art.rows[y][:] = bytes(_rgb(LINE)) * gw
        for run in runs:
            art.line(run, px(2), ACCENT_HI)
        self._image = tk.PhotoImage(data=art.png())
        self.create_image(left, px(8), image=self._image, anchor="nw")
        for value, y in ((top, 0), (top // 2, gh // 2), (0, gh - 1)):
            self.create_text(left - px(8), px(8) + y, text=value, anchor="e",
                             fill=MUTED, font=t.small)
        span = self.points * self.every // 60
        self.create_text(left, h, text="%d dk önce" % span, anchor="sw",
                         fill=MUTED, font=t.small)
        self.create_text(w, h, text="şimdi", anchor="se", fill=MUTED, font=t.small)
        self._hover()

    def _spot(self, index, value):
        _l, _t, gw, gh, top = self._box
        pad = self.theme.px(5)
        x = gw - pad - (len(self.values) - 1 - index) * (gw - 2 * pad) / (self.points - 1)
        return x, gh - 1 - min(value, top) / top * (gh - 2 - pad)

    def _hover(self):
        self.delete("hover")
        if self._mouse is None or not any(v is not None for v in self.values):
            return
        px, t = self.theme.px, self.theme
        left, top, gw, gh, _max = self._box
        index = min(range(len(self.values)),
                    key=lambda i: abs(left + self._spot(i, 0)[0] - self._mouse))
        value, ago = self.values[index], (len(self.values) - 1 - index) * self.every
        x, y = self._spot(index, value or 0)
        self.create_line(left + x, top, left + x, top + gh, fill=FAINT, tags="hover")
        if value is not None:
            self._mark = t.rounded(px(10), px(10), 5, ACCENT_HI, self["bg"], TEXT, 2)
            self.create_image(left + x, top + y, image=self._mark, tags="hover")
        text = "%s  ·  %s" % ("%d ms" % round(value) if value is not None else "yanıt yok",
                              "%d sn önce" % ago if ago else "şimdi")
        tw, th = t.small.measure(text) + px(18), px(24)
        tx = min(max(left + x - tw // 2, left), left + gw - tw)
        self._tip = t.rounded(tw, th, 6, RAISED_HI, self["bg"])
        self.create_image(tx, top, image=self._tip, anchor="nw", tags="hover")
        self.create_text(tx + tw // 2, top + th // 2, text=text, fill=TEXT,
                         font=t.small, tags="hover")


class Targets(tk.Canvas):
    """Baglanti hedeflerinin canli durumu: her satir bir hedef."""

    def __init__(self, master, theme):
        super().__init__(master, bg=master["bg"], width=theme.px(196), height=1,
                         highlightthickness=0, bd=0)
        self.theme, self.rows = theme, ()
        self.bind("<Configure>", lambda e: self.draw())

    def set(self, rows):
        if rows != self.rows:
            self.rows = rows
            self.draw()

    def draw(self):
        px, t = self.theme.px, self.theme
        w, h = self.winfo_width(), self.winfo_height()
        self.delete("all")
        self._keep = []
        for i, (label, detail, ok) in enumerate(self.rows):
            y = round(h * (i + 0.5) / len(self.rows))
            dot = t.dot(8, GREEN if ok else FAINT, self["bg"])
            self._keep.append(dot)
            self.create_image(0, y - px(8), image=dot, anchor="w")
            self.create_text(px(18), y - px(8), text=label, anchor="w", fill=TEXT,
                             font=t.body)
            self.create_text(px(18), y + px(9), text=detail, anchor="w",
                             fill=GREEN if ok else MUTED, font=t.small)
            if i:
                line = round(h * i / len(self.rows))
                self.create_line(0, line, w, line, fill=LINE)


class ScrollText(tk.Frame):
    """Ince kaydirma cubuguyla salt okunur metin."""

    MAX_LINES = 500

    def __init__(self, master, theme):
        super().__init__(master, bg=master["bg"])
        self.theme = theme
        self.text = tk.Text(self, bg=master["bg"], fg=MUTED, font=theme.body,
                            bd=0, highlightthickness=0, wrap="word", height=4,
                            width=10, state="disabled", cursor="arrow",
                            spacing1=theme.px(3), spacing3=theme.px(3),
                            selectbackground=ACCENT, selectforeground="#ffffff",
                            yscrollcommand=self._moved)
        self.bar = tk.Canvas(self, width=theme.px(6), bg=master["bg"],
                             highlightthickness=0, bd=0)
        self.bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        indent = theme.body.measure("00:00   ")
        self.text.config(tabs=(indent,))
        self.text.tag_config("line", lmargin2=indent)
        for name, color in (("info", MUTED), ("ok", GREEN), ("warn", AMBER),
                            ("error", ERROR), ("time", FAINT)):
            self.text.tag_config(name, foreground=color)
        self.bar.bind("<Button-1>", self._drag)
        self.bar.bind("<B1-Motion>", self._drag)
        self.text.bind("<Configure>", lambda e: self._follow and self.text.see("end"))
        for wheel in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.text.bind(wheel, lambda e: self.after_idle(self._scrolled))
        self._span = (0.0, 1.0)
        self._follow = True     # kullanici yukari kaydirinca durur

    def add(self, stamp, line, tag):
        self.text.config(state="normal")
        if self.text.index("end-1c") != "1.0":
            self.text.insert("end", "\n")
        self.text.insert("end", stamp + "\t", ("time", "line"))
        self.text.insert("end", line, (tag, "line"))
        extra = int(self.text.index("end-1c").split(".")[0]) - self.MAX_LINES
        if extra > 0:
            self.text.delete("1.0", "%d.0" % (extra + 1))
        self.text.config(state="disabled")
        if self._follow:
            self.text.see("end")

    def clear(self):
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.config(state="disabled")

    def content(self):
        return self.text.get("1.0", "end-1c")

    def _moved(self, first, last):
        self._span = (float(first), float(last))
        self.bar.delete("all")
        if self._span[1] - self._span[0] < 0.999:
            h, w = self.bar.winfo_height(), self.bar.winfo_width()
            top = round(h * self._span[0])
            size = max(self.theme.px(24), round(h * (self._span[1] - self._span[0])))
            self._thumb = self.theme.rounded(w, size, 3, RAISED_HI, self["bg"])
            self.bar.create_image(0, min(top, h - size), image=self._thumb, anchor="nw")

    def _scrolled(self):
        self._follow = self.text.yview()[1] > 0.999

    def _drag(self, event):
        size = self._span[1] - self._span[0]
        self.text.yview_moveto(event.y / max(1, self.bar.winfo_height()) - size / 2)
        self._scrolled()

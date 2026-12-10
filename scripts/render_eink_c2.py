#!/usr/bin/env python3
"""
Render the 800x480 3-color (Black/White/Red) personal assistant dashboard for the
7.5" BLOZI TLSR8359 e-paper display, and push it wirelessly over BLE via
`screen_play/host/epd_ble.py`.

Usage:
    ~/screen_play/.venv/bin/python scripts/render_eink_c2.py \
        --snapshot data/eink_snapshot.json --dry-run --out data/eink_latest.png
    ~/screen_play/.venv/bin/python scripts/render_eink_c2.py \
        --snapshot data/eink_snapshot.json --address A4:C1:38:XX:XX:XX --out data/eink_latest.png
"""

from __future__ import annotations

import argparse
import asyncio
import calendar
import datetime
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

from lunardate import LunarDate
from PIL import Image, ImageDraw, ImageFont

# The BLE driver runs this script in its own Python environment.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from your_assistant.weather_icons import ICON_DIR, display_condition, weather_icon  # noqa: E402

EPD_WIDTH = 800
EPD_HEIGHT = 480
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (210, 30, 30)

DEFAULT_DRIVER_DIR = os.path.expanduser("~/screen_play/host")
DEFAULT_ZPIX_PATH = str(
    Path(__file__).resolve().parents[1]
    / "src"
    / "your_assistant"
    / "static"
    / "fonts"
    / "zpix.woff2"
)
DEFAULT_BODY_FONT_PATH = str(
    Path(__file__).resolve().parents[1]
    / "src"
    / "your_assistant"
    / "static"
    / "fonts"
    / "ChillBitmap_16px.ttf"
)
HELVETICA_NEUE_PATH = "/System/Library/Fonts/HelveticaNeue.ttc"

LUNAR_MONTHS = ["", "正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "冬", "腊"]
LUNAR_DAYS = [
    "",
    "初一",
    "初二",
    "初三",
    "初四",
    "初五",
    "初六",
    "初七",
    "初八",
    "初九",
    "初十",
    "十一",
    "十二",
    "十三",
    "十四",
    "十五",
    "十六",
    "十七",
    "十八",
    "十九",
    "二十",
    "廿一",
    "廿二",
    "廿三",
    "廿四",
    "廿五",
    "廿六",
    "廿七",
    "廿八",
    "廿九",
    "三十",
]


def lunar_full_text(d: datetime.date) -> str:
    ld = LunarDate.from_solar_date(d.year, d.month, d.day)
    prefix = "闰" if ld.isLeapMonth else ""
    return f"农历{prefix}{LUNAR_MONTHS[ld.month]}月{LUNAR_DAYS[ld.day]}"


def _load_epd_driver(driver_dir: str):
    driver_path = os.path.abspath(os.path.expanduser(driver_dir))
    if not os.path.isdir(driver_path):
        raise FileNotFoundError(
            f"未找到 screen_play 驱动目录：{driver_path}"
            "（请通过 --driver-dir 或 ASSISTANT_EINK_DRIVER_DIR 指定）"
        )
    if driver_path not in sys.path:
        sys.path.insert(0, driver_path)
    import epd_ble  # type: ignore[import-not-found]

    return epd_ble


EN_MONTHS_SHORT = [
    "",
    "JAN",
    "FEB",
    "MAR",
    "APR",
    "MAY",
    "JUN",
    "JUL",
    "AUG",
    "SEP",
    "OCT",
    "NOV",
    "DEC",
]
EN_WEEKDAYS_SHORT = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

WEATHER_ZH_FALLBACK: dict[str, str] = {
    "mist": "薄雾",
    "fog": "雾",
    "clear": "晴",
    "sunny": "晴",
    "partly cloudy": "多云",
    "cloudy": "阴",
    "overcast": "阴",
    "light rain": "小雨",
    "moderate rain": "中雨",
    "heavy rain": "大雨",
    "patchy rain nearby": "零星小雨",
}

SOLAR_FESTIVALS: dict[tuple[int, int], str] = {
    (1, 1): "元旦",
    (2, 14): "情人",
    (3, 8): "妇女",
    (5, 1): "劳动",
    (5, 4): "青年",
    (6, 1): "儿童",
    (9, 10): "教师",
    (10, 1): "国庆",
    (12, 24): "平安",
    (12, 25): "圣诞",
}

LUNAR_FESTIVALS: dict[tuple[int, int], str] = {
    (1, 1): "春节",
    (1, 15): "元宵",
    (5, 5): "端午",
    (7, 7): "七夕",
    (8, 15): "中秋",
    (9, 9): "重阳",
    (12, 8): "腊八",
    (12, 23): "小年",
}

# 21st-century (2000-2099) C-constants for 24 solar terms
_SOLAR_TERMS_21C: list[tuple[int, str, float]] = [
    (1, "小寒", 5.4055),
    (1, "大寒", 20.12),
    (2, "立春", 3.87),
    (2, "雨水", 18.73),
    (3, "惊蛰", 5.63),
    (3, "春分", 20.646),
    (4, "清明", 4.81),
    (4, "谷雨", 20.1),
    (5, "立夏", 5.52),
    (5, "小满", 21.04),
    (6, "芒种", 5.678),
    (6, "夏至", 21.37),
    (7, "小暑", 7.108),
    (7, "大暑", 22.83),
    (8, "立秋", 7.5),
    (8, "处暑", 23.13),
    (9, "白露", 7.646),
    (9, "秋分", 23.042),
    (10, "寒露", 8.318),
    (10, "霜降", 23.438),
    (11, "立冬", 7.438),
    (11, "小雪", 22.36),
    (12, "大雪", 7.18),
    (12, "冬至", 21.94),
]

# Handcrafted 10x14 8-bit pixel numerals for Hero Date (50x70px at cell=5)
BLOCK_DIGITS: dict[str, list[str]] = {
    "0": [
        "..######..",
        ".########.",
        "##########",
        "###....###",
        "###....###",
        "###....###",
        "###....###",
        "###....###",
        "###....###",
        "###....###",
        "###....###",
        "##########",
        ".########.",
        "..######..",
    ],
    "1": [
        "...####...",
        "..#####...",
        ".######...",
        ".######...",
        "...####...",
        "...####...",
        "...####...",
        "...####...",
        "...####...",
        "...####...",
        "...####...",
        "##########",
        "##########",
        "##########",
    ],
    "2": [
        "..######..",
        ".########.",
        "##########",
        "###....###",
        "###....###",
        ".......###",
        ".....####.",
        "...#####..",
        "..#####...",
        ".#####....",
        "####......",
        "##########",
        "##########",
        "##########",
    ],
    "3": [
        "..######..",
        ".########.",
        "##########",
        "###....###",
        ".......###",
        ".......###",
        "...######.",
        "...######.",
        ".......###",
        ".......###",
        "###....###",
        "##########",
        ".########.",
        "..######..",
    ],
    "4": [
        ".....####.",
        "....#####.",
        "...######.",
        "..##..###.",
        ".##...###.",
        "###...###.",
        "###...###.",
        "###...###.",
        "##########",
        "##########",
        "......###.",
        "......###.",
        "......###.",
        "......###.",
    ],
    "5": [
        "##########",
        "##########",
        "###.......",
        "###.......",
        "###.......",
        "########..",
        "#########.",
        ".......###",
        ".......###",
        ".......###",
        "###....###",
        "##########",
        ".########.",
        "..######..",
    ],
    "6": [
        "...######.",
        "..########",
        ".#########",
        "###.......",
        "###.......",
        "###.......",
        "#########.",
        "##########",
        "###....###",
        "###....###",
        "###....###",
        "##########",
        ".########.",
        "..######..",
    ],
    "7": [
        "##########",
        "##########",
        "##.....###",
        "......###.",
        ".....###..",
        "....###...",
        "...###....",
        "...###....",
        "...###....",
        "...###....",
        "...###....",
        "...###....",
        "...###....",
        "...###....",
    ],
    "8": [
        "..######..",
        ".########.",
        "##########",
        "###....###",
        "###....###",
        "###....###",
        ".########.",
        ".########.",
        "###....###",
        "###....###",
        "###....###",
        "##########",
        ".########.",
        "..######..",
    ],
    "9": [
        "..######..",
        ".########.",
        "##########",
        "###....###",
        "###....###",
        "###....###",
        "##########",
        ".#########",
        ".......###",
        ".......###",
        ".......###",
        "#########.",
        "########..",
        ".######...",
    ],
}


class FontCache:
    def __init__(self, font_path: str):
        self.font_path = font_path
        self._resolved: str | None = None
        self._cache: dict[int, ImageFont.FreeTypeFont] = {}
        self._body_cache: dict[int, ImageFont.FreeTypeFont] = {}
        self._header_bold_cache: dict[int, ImageFont.FreeTypeFont] = {}

    def _resolve_path(self) -> str:
        if self._resolved is not None:
            return self._resolved
        candidates = [
            self.font_path,
            DEFAULT_ZPIX_PATH,
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/PingFang.ttc",
        ]
        for path in candidates:
            if path and os.path.exists(path):
                self._resolved = path
                return path
        self._resolved = ""
        return ""

    def get(self, size: int) -> ImageFont.FreeTypeFont:
        if size in self._cache:
            return self._cache[size]
        path = self._resolve_path()
        if path:
            try:
                fnt = ImageFont.truetype(path, size)
                self._cache[size] = fnt
                return fnt
            except Exception:
                pass
        return ImageFont.load_default()

    def body(self, size: int = 16) -> ImageFont.FreeTypeFont:
        """Native 16px pixel body font (ChillBitmap 16px) for crisp 1:1 schedule/task rows."""
        if size in self._body_cache:
            return self._body_cache[size]
        if os.path.exists(DEFAULT_BODY_FONT_PATH):
            try:
                fnt = ImageFont.truetype(DEFAULT_BODY_FONT_PATH, size)
                self._body_cache[size] = fnt
                return fnt
            except Exception:
                pass
        return self.get(size)

    def header_bold(self, size: int) -> ImageFont.FreeTypeFont:
        """Bold display font strictly for the DEC / WED month-weekday badges."""
        if size in self._header_bold_cache:
            return self._header_bold_cache[size]
        candidates = [
            (HELVETICA_NEUE_PATH, 1),  # Helvetica Neue Bold
            ("/System/Library/Fonts/Helvetica.ttc", 1),
            ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ]
        for path, idx in candidates:
            if os.path.exists(path):
                try:
                    fnt = ImageFont.truetype(path, size, index=idx)
                    self._header_bold_cache[size] = fnt
                    return fnt
                except Exception:
                    continue
        return self.get(size)


def text_size(draw: ImageDraw.ImageDraw, text: str, fnt) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=fnt)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def draw_text_vc(draw: ImageDraw.ImageDraw, x: float, cy: float, text: str, fnt, fill):
    bbox = draw.textbbox((0, 0), text, font=fnt)
    th = bbox[3] - bbox[1]
    draw.text((round(x - bbox[0]), round(cy - th / 2 - bbox[1])), text, fill=fill, font=fnt)


def draw_text_center(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, fnt, fill):
    bbox = draw.textbbox((0, 0), text, font=fnt)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(
        (round(cx - tw / 2 - bbox[0]), round(cy - th / 2 - bbox[1])), text, fill=fill, font=fnt
    )


def draw_bold_text_center(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, fnt, fill):
    """Crisp 1px faux-bold used exclusively for month calendar date numerals."""
    bbox = draw.textbbox((0, 0), text, font=fnt)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    px, py = round(cx - tw / 2 - bbox[0]), round(cy - th / 2 - bbox[1])
    draw.text((px, py), text, fill=fill, font=fnt)
    draw.text((px + 1, py), text, fill=fill, font=fnt)


def draw_text_right_vc(draw: ImageDraw.ImageDraw, right_x: float, cy: float, text: str, fnt, fill):
    bbox = draw.textbbox((0, 0), text, font=fnt)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(
        (round(right_x - tw - bbox[0]), round(cy - th / 2 - bbox[1])), text, fill=fill, font=fnt
    )


def truncate_text(draw: ImageDraw.ImageDraw, text: str, fnt, max_w: float) -> str:
    if max_w <= 0 or not text:
        return ""
    if text_size(draw, text, fnt)[0] <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_size(draw, text[:mid] + ell, fnt)[0] <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


def fill_dither(
    draw: ImageDraw.ImageDraw, x1: int, y1: int, x2: int, y2: int, step: int = 2, color=BLACK
):
    for y in range(y1, y2 + 1, step):
        offset = (y - y1) % 2 if step == 2 else 0
        for x in range(x1 + offset, x2 + 1, step):
            draw.point((x, y), fill=color)


def draw_diag_hatch(
    draw: ImageDraw.ImageDraw,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    color=RED,
    step: int = 6,
    width: int = 1,
    direction: int = 1,
) -> None:
    """Pixel-crisp 45-degree diagonal hatching clipped cleanly to [x1, y1, x2, y2]."""
    if x2 <= x1 or y2 <= y1:
        return
    for y in range(y1, y2 + 1):
        for x in range(x1, x2 + 1):
            phase = (x + y) % step if direction > 0 else (x - y) % step
            if phase < width:
                draw.point((x, y), fill=color)


def draw_dotted_hline(
    draw: ImageDraw.ImageDraw, x1: int, x2: int, y: int, *, color=RED, step: int = 4
) -> None:
    for x in range(x1, x2 + 1, step):
        draw.point((x, y), fill=color)


def draw_dotted_vline(
    draw: ImageDraw.ImageDraw, x: int, y1: int, y2: int, *, color=RED, step: int = 4
) -> None:
    for y in range(y1, y2 + 1, step):
        draw.point((x, y), fill=color)


def draw_anime_shadow(
    draw: ImageDraw.ImageDraw, x1: int, y1: int, x2: int, y2: int, dx: int = 5, dy: int = 5
):
    """Woodblock-style 45-deg diagonal hatched offset shadow with crisp 1px outer frame."""
    draw_diag_hatch(draw, x1 + dx, y2 + 1, x2 + dx, y2 + dy, color=BLACK, step=4, width=1)
    draw_diag_hatch(draw, x2 + 1, y1 + dy, x2 + dx, y2 + dy, color=BLACK, step=4, width=1)
    draw.line([(x1 + dx, y2 + dy), (x2 + dx, y2 + dy)], fill=BLACK, width=1)
    draw.line([(x2 + dx, y1 + dy), (x2 + dx, y2 + dy)], fill=BLACK, width=1)


def draw_pixel_sprite(
    draw: ImageDraw.ImageDraw,
    ox: int,
    oy: int,
    rects: list[tuple[int, int, int, int, tuple[int, int, int]]],
    scale: int = 1,
):
    for x, y, w, h, col in rects:
        draw.rectangle(
            [ox + x * scale, oy + y * scale, ox + (x + w) * scale - 1, oy + (y + h) * scale - 1],
            fill=col,
        )


_ORIENTAL_PEARL_PIXELS = [
    "........B........",
    "........B........",
    "........B........",
    "........B........",
    ".......BBB.......",
    "......BRRRB......",
    "......BRWRB......",
    "......BRRRB......",
    ".......BBB.......",
    ".......B.B.......",
    ".......B.B.......",
    ".......B.B.......",
    ".......B.B.......",
    "......BBBBB......",
    ".....BRRRRRB.....",
    ".....BRWRRRB.....",
    ".....BRRRRRB.....",
    ".....BRRRRRB.....",
    "......BBBBB......",
    ".....B..B..B.....",
    "....B...B...B....",
    "...B....B....B...",
    "..B.....B.....B..",
    ".BBBBBBBBBBBBBBB.",
]


def draw_oriental_pearl_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int):
    """Crisp pixel-art Oriental Pearl Tower: tall spire, 2 spaced pearls, wide tripod."""
    h = len(_ORIENTAL_PEARL_PIXELS)
    w = len(_ORIENTAL_PEARL_PIXELS[0])
    ox = cx - w // 2
    oy = cy - h // 2
    cmap = {"B": BLACK, "R": RED, "W": WHITE}
    for r, row in enumerate(_ORIENTAL_PEARL_PIXELS):
        for c, ch in enumerate(row):
            col = cmap.get(ch)
            if col is not None:
                draw.point((ox + c, oy + r), fill=col)


def sprite_tasks(accent=RED, fg=BLACK, bg=WHITE):
    return [
        (2, 2, 12, 12, bg),
        (2, 2, 12, 1, fg),
        (2, 13, 12, 1, fg),
        (2, 2, 1, 12, fg),
        (13, 2, 1, 12, fg),
        (4, 5, 2, 2, accent),
        (7, 5, 5, 1, fg),
        (4, 8, 2, 2, accent),
        (7, 8, 5, 1, fg),
        (4, 11, 2, 2, fg),
        (7, 11, 5, 1, fg),
    ]


WEATHER_ICON_SIZE = 26


def zh_weather_desc(desc: str) -> str:
    s = desc.strip()
    return WEATHER_ZH_FALLBACK.get(s.lower(), s)


def draw_light_battery(
    draw: ImageDraw.ImageDraw,
    fonts: FontCache,
    right_x: int,
    cy: int,
    bat_pct: int | None,
    bat_mv: int | None,
):
    is_low = bat_pct is not None and bat_pct <= 20
    bw, bh = 30, 14
    tip_w, tip_h = 3, 6
    bx2 = right_x - tip_w
    bx1 = bx2 - bw
    by1 = cy - bh // 2
    by2 = by1 + bh

    draw.rectangle([bx1, by1, bx2, by2], fill=WHITE, outline=RED, width=2)
    draw.rectangle([bx2 + 1, cy - tip_h // 2, right_x, cy + tip_h // 2], fill=RED)
    if bat_pct is not None:
        segs = max(1, min(4, round(bat_pct / 25))) if bat_pct > 0 else 0
        for i in range(segs):
            sx1 = bx1 + 4 + i * 6
            draw.rectangle([sx1, by1 + 4, sx1 + 4, by2 - 4], fill=RED)

    if bat_pct is not None and bat_mv is not None:
        lbl = f"{bat_pct}% {bat_mv / 1000:.2f}V"
    elif bat_pct is not None:
        lbl = f"{bat_pct}%"
    else:
        lbl = "--%"
    draw_text_right_vc(draw, bx1 - 8, cy, lbl, fonts.get(12), RED if is_low else BLACK)


def draw_solid_plaque_bar(
    draw: ImageDraw.ImageDraw,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    text: str,
    fnt,
    bar_fill=RED,
    sprite=None,
    right_meta: str = "",
    f_meta=None,
    striped: bool = True,
):
    """Title bar with light diagonal stripe texture and white black-framed plaques."""
    if striped:
        draw.rectangle([x1, y1, x2, y2], fill=WHITE)
        draw_diag_hatch(draw, x1, y1, x2, y2, color=bar_fill, step=5, width=1)
    else:
        draw.rectangle([x1, y1, x2, y2], fill=bar_fill)
    cy = (y1 + y2) // 2 + 1
    tw, _ = text_size(draw, text, fnt)
    icon_w = 20 if sprite else 0
    pad_x = 8
    pw = pad_x + icon_w + tw + pad_x
    px1 = x1 + 6
    py1, py2 = y1 + 2, y2 - 2

    draw.rectangle([px1 + 2, py1 + 2, px1 + pw + 2, py2 + 2], fill=BLACK)
    draw.rectangle([px1, py1, px1 + pw, py2], fill=WHITE, outline=BLACK, width=2)
    tx = px1 + pad_x
    if sprite:
        draw_pixel_sprite(draw, tx, cy - 8, sprite, scale=1)
        tx += 20
    draw_text_vc(draw, tx, cy, text, fnt, RED if bar_fill == RED else BLACK)

    if right_meta and f_meta:
        mw, _ = text_size(draw, right_meta, f_meta)
        mx2 = x2 - 6
        mx1 = mx2 - (mw + 14)
        draw.rectangle([mx1 + 2, py1 + 2, mx2 + 2, py2 + 2], fill=BLACK)
        draw.rectangle([mx1, py1, mx2, py2], fill=WHITE, outline=BLACK, width=2)
        draw_text_center(draw, (mx1 + mx2) / 2, cy, right_meta, f_meta, BLACK)


def draw_section_pill(
    draw: ImageDraw.ImageDraw, x: int, cy: int, text: str, fnt, filled: bool = True
) -> int:
    tw, _ = text_size(draw, text, fnt)
    w = tw + 14
    y1, y2 = cy - 10, cy + 10
    draw.rectangle([x + 2, y1 + 2, x + w + 2, y2 + 2], fill=BLACK)
    draw.rectangle([x, y1, x + w, y2], fill=RED if filled else WHITE, outline=BLACK, width=1)
    draw_text_center(draw, x + w / 2, cy, text, fnt, WHITE if filled else RED)
    return w


def _draw_vignette_plum(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """1. 红梅枝：水墨曲枝 + 5 朵红梅花。"""
    pts = [(x2 - 8, y2 - 12), (x2 - 42, y2 - 22), (x2 - 86, y2 - 28), (x2 - 122, y2 - 42)]
    draw.line(pts, fill=BLACK, width=2)
    draw.line([(x2 - 54, y2 - 24), (x2 - 70, y2 - 48)], fill=BLACK, width=1)
    draw.line([(x2 - 90, y2 - 30), (x2 - 102, y2 - 18)], fill=BLACK, width=1)
    for bx, by, r in [
        (x2 - 70, y2 - 49, 4),
        (x2 - 123, y2 - 43, 4),
        (x2 - 84, y2 - 29, 3),
        (x2 - 42, y2 - 23, 3),
        (x2 - 103, y2 - 17, 3),
    ]:
        draw.ellipse([bx - r, by - r, bx + r, by + r], fill=RED)
        draw.point((bx, by), fill=WHITE)


def _draw_vignette_bamboo(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """2. 青竹影：细竹节 + 红黑竹叶。"""
    for bx, top_y in [(x2 - 26, y2 - 54), (x2 - 46, y2 - 42)]:
        draw.line([(bx, y2 - 4), (bx, top_y)], fill=BLACK, width=2)
        for ny in range(top_y + 10, y2 - 8, 12):
            draw.line([(bx - 3, ny), (bx + 3, ny)], fill=BLACK, width=1)
    # Pointed minimalist bamboo leaves
    leaves = [
        ([(x2 - 26, y2 - 44), (x2 - 44, y2 - 52), (x2 - 38, y2 - 44)], RED),
        ([(x2 - 26, y2 - 34), (x2 - 10, y2 - 42), (x2 - 14, y2 - 33)], BLACK),
        ([(x2 - 46, y2 - 36), (x2 - 66, y2 - 44), (x2 - 58, y2 - 34)], BLACK),
        ([(x2 - 46, y2 - 24), (x2 - 68, y2 - 20), (x2 - 56, y2 - 16)], RED),
        ([(x2 - 26, y2 - 22), (x2 - 8, y2 - 18), (x2 - 16, y2 - 14)], RED),
    ]
    for poly, col in leaves:
        draw.polygon(poly, fill=col)


def _draw_vignette_tea(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """3. 热茶盏：白瓷杯 + 红茶汤 + 袅袅茶烟。"""
    cx, base_y = x2 - 44, y2 - 10
    # Wooden saucer
    draw.line([(cx - 22, base_y), (cx + 22, base_y)], fill=BLACK, width=2)
    draw.line([(cx - 16, base_y + 2), (cx + 16, base_y + 2)], fill=RED, width=1)
    # Teacup body (trapezoid)
    cup = [
        (cx - 14, base_y - 18),
        (cx + 14, base_y - 18),
        (cx + 10, base_y - 1),
        (cx - 10, base_y - 1),
    ]
    draw.polygon(cup, fill=WHITE, outline=BLACK)
    for i in range(len(cup)):
        draw.line([cup[i], cup[(i + 1) % len(cup)]], fill=BLACK, width=2)
    # Red tea band & small red seal dot on cup
    draw.line([(cx - 12, base_y - 14), (cx + 12, base_y - 14)], fill=RED, width=2)
    draw.ellipse([cx - 3, base_y - 10, cx + 3, base_y - 4], fill=RED)
    # Graceful wavy steam wisps rising above
    for sx, col, h_top in [(cx - 6, BLACK, 22), (cx + 1, RED, 28), (cx + 8, BLACK, 20)]:
        pts = []
        for dy in range(0, h_top, 3):
            dx = round(math.sin(dy * 0.35) * 2.5)
            pts.append((sx + dx, base_y - 22 - dy))
        draw.line(pts, fill=col, width=1)


def _draw_vignette_boat(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """4. 轻舟红灯：极简乌篷扁舟 + 船头小红灯 + 水波纹。"""
    bx, by = x2 - 58, y2 - 16
    # Boat hull
    hull = [(bx - 26, by - 4), (bx + 28, by - 4), (bx + 18, by + 4), (bx - 18, by + 4)]
    draw.polygon(hull, fill=BLACK)
    # Cabin canopy (white with black outline)
    draw.pieslice([bx - 12, by - 16, bx + 10, by + 4], 180, 360, fill=WHITE, outline=BLACK, width=2)
    # Tiny red lantern hanging from bow pole
    draw.line([(bx + 22, by - 4), (bx + 28, by - 16)], fill=BLACK, width=1)
    draw.ellipse([bx + 26, by - 14, bx + 32, by - 8], fill=RED)
    # Distant tiny moon/sun dot
    draw.ellipse([bx - 30, by - 36, bx - 20, by - 26], fill=RED)
    # Gentle water ripples underneath
    for wy, col, w_span in [(by + 7, RED, 44), (by + 11, BLACK, 32)]:
        pts = [
            (bx + dx, wy + round(math.sin(dx * 0.25) * 1.2)) for dx in range(-w_span, w_span + 1, 4)
        ]
        draw.line(pts, fill=col, width=1)


def _draw_vignette_pine(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """5. 悬崖孤松：苍松剪影 + 小红日。"""
    # Small red sun behind pine
    draw.ellipse([x2 - 84, y2 - 48, x2 - 66, y2 - 30], fill=RED)
    # Cliff rock corner
    draw.polygon(
        [(x2 - 4, y2 - 4), (x2 - 4, y2 - 22), (x2 - 26, y2 - 14), (x2 - 38, y2 - 4)], fill=BLACK
    )
    # Twisting pine trunk leaning left
    trunk = [(x2 - 18, y2 - 14), (x2 - 34, y2 - 28), (x2 - 54, y2 - 32), (x2 - 70, y2 - 26)]
    draw.line(trunk, fill=BLACK, width=2)
    # Crisp layered flat-bottom pine needle canopies
    for px, py, pw in [(x2 - 36, y2 - 32, 16), (x2 - 58, y2 - 36, 18), (x2 - 74, y2 - 28, 14)]:
        draw.pieslice([px - pw, py - 8, px + pw, py + 8], 180, 360, fill=BLACK)
        draw.line([(px - pw + 3, py - 2), (px + pw - 3, py - 2)], fill=WHITE, width=1)


def _draw_vignette_crane(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """6. 红白千纸鹤：折纸风飞鹤 + 红色飞行轨迹点。"""
    cx, cy = x2 - 46, y2 - 26
    # Trailing flight dots from bottom-left
    for dx, dy in [(-56, 14), (-46, 11), (-36, 7), (-26, 3)]:
        draw.rectangle([cx + dx, cy + dy, cx + dx + 2, cy + dy + 2], fill=RED)
    # Back wing (red)
    back_wing = [(cx - 4, cy + 2), (cx + 12, cy - 20), (cx + 10, cy + 2)]
    draw.polygon(back_wing, fill=RED, outline=BLACK)
    # Body + tail + neck (white with black fold lines)
    body = [
        (cx - 18, cy + 6),
        (cx + 16, cy + 4),
        (cx + 26, cy - 10),
        (cx + 32, cy - 8),
        (cx + 20, cy + 8),
        (cx - 12, cy + 12),
    ]
    draw.polygon(body, fill=WHITE, outline=BLACK)
    for i in range(len(body)):
        draw.line([body[i], body[(i + 1) % len(body)]], fill=BLACK, width=1)
    # Front wing (crisp white fold with red accent edge)
    front_wing = [(cx - 8, cy + 4), (cx - 2, cy - 18), (cx + 12, cy + 4)]
    draw.polygon(front_wing, fill=WHITE, outline=BLACK)
    draw.line([(cx - 8, cy + 4), (cx - 2, cy - 18), (cx + 12, cy + 4)], fill=BLACK, width=2)
    draw.line([(cx - 2, cy - 16), (cx + 2, cy + 3)], fill=RED, width=1)


def _draw_vignette_lantern(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """7. 檐下红灯笼：细枝垂红灯笼 + 穗子。"""
    # Top right eave twig
    draw.line([(x2 - 6, y2 - 50), (x2 - 66, y2 - 46)], fill=BLACK, width=2)
    lx, ly = x2 - 42, y2 - 28
    # Hanging string
    draw.line([(lx, y2 - 47), (lx, ly - 11)], fill=BLACK, width=1)
    # Lantern top/bottom caps
    draw.rectangle([lx - 6, ly - 11, lx + 6, ly - 8], fill=BLACK)
    draw.rectangle([lx - 6, ly + 8, lx + 6, ly + 11], fill=BLACK)
    # Red oval lantern body + curved white highlight rib
    draw.ellipse([lx - 13, ly - 9, lx + 13, ly + 9], fill=RED, outline=BLACK, width=2)
    draw.arc([lx - 7, ly - 8, lx + 7, ly + 8], 270, 90, fill=WHITE, width=1)
    draw.line([(lx, ly - 8), (lx, ly + 8)], fill=WHITE, width=1)
    # Swaying red/black tassel
    draw.line([(lx, ly + 11), (lx - 2, ly + 20)], fill=RED, width=2)
    draw.line([(lx + 2, ly + 11), (lx + 1, ly + 18)], fill=BLACK, width=1)


def _draw_vignette_torii(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """8. 朱红鸟居：经典鸟居剪影 + 飞鸟。"""
    cx, base_y = x2 - 44, y2 - 6
    # Curved top kasagi beam (red with black top cap)
    draw.line(
        [
            (cx - 26, base_y - 38),
            (cx - 18, base_y - 34),
            (cx + 18, base_y - 34),
            (cx + 26, base_y - 38),
        ],
        fill=BLACK,
        width=2,
    )
    draw.rectangle([cx - 22, base_y - 34, cx + 22, base_y - 30], fill=RED)
    # Second horizontal nuki beam
    draw.rectangle([cx - 19, base_y - 24, cx + 19, base_y - 21], fill=RED)
    # Center nameplate tablet
    draw.rectangle([cx - 3, base_y - 31, cx + 3, base_y - 22], fill=BLACK)
    # Twin vertical red pillars + black stone bases
    draw.rectangle([cx - 14, base_y - 30, cx - 10, base_y - 4], fill=RED)
    draw.rectangle([cx + 10, base_y - 30, cx + 14, base_y - 4], fill=RED)
    draw.rectangle([cx - 16, base_y - 5, cx - 8, base_y], fill=BLACK)
    draw.rectangle([cx + 8, base_y - 5, cx + 16, base_y], fill=BLACK)
    draw.line([(cx - 24, base_y), (cx + 24, base_y)], fill=BLACK, width=1)
    # Tiny distant bird
    draw_bird(draw, cx - 30, base_y - 44, s=4, color=BLACK)


def _draw_vignette_koi(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """9. 锦鲤游波：曲线红白锦鲤 + 水纹气泡。"""
    cx, cy = x2 - 52, y2 - 26
    # Water ripples around koi
    draw.arc([cx - 34, cy - 10, cx + 24, cy + 20], 10, 170, fill=BLACK, width=1)
    draw.arc([cx - 22, cy - 2, cx + 34, cy + 24], 20, 160, fill=RED, width=1)
    # Koi curved body (red oval + white dorsal patch + crisp black outline)
    body = [
        (cx - 20, cy + 2),
        (cx - 12, cy - 8),
        (cx + 4, cy - 10),
        (cx + 18, cy - 2),
        (cx + 4, cy + 6),
        (cx - 12, cy + 6),
    ]
    draw.polygon(body, fill=RED, outline=BLACK)
    for i in range(len(body)):
        draw.line([body[i], body[(i + 1) % len(body)]], fill=BLACK, width=1)
    # White koi spot + eye
    draw.ellipse([cx - 6, cy - 6, cx + 4, cy + 2], fill=WHITE)
    draw.point((cx + 11, cy - 3), fill=WHITE)
    draw.point((cx + 12, cy - 3), fill=BLACK)
    # Flowing split tail fin (red & black)
    tail = [(cx - 19, cy + 2), (cx - 34, cy - 8), (cx - 28, cy + 2), (cx - 33, cy + 12)]
    draw.polygon(tail, fill=WHITE, outline=BLACK)
    draw.line([(cx - 19, cy + 2), (cx - 30, cy - 4)], fill=RED, width=1)
    draw.line([(cx - 19, cy + 2), (cx - 29, cy + 8)], fill=RED, width=1)
    # Tiny bubbles ahead of koi
    draw.ellipse([cx + 22, cy - 12, cx + 26, cy - 8], outline=RED, width=1)
    draw.ellipse([cx + 28, cy - 18, cx + 31, cy - 15], outline=BLACK, width=1)


def _draw_vignette_lotus(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """10. 清荷出尘：红莲绽放 + 墨荷叶 + 水面。"""
    cx, base_y = x2 - 48, y2 - 12
    # Quiet water line
    draw.line([(cx - 36, base_y), (cx + 32, base_y)], fill=BLACK, width=1)
    draw.line([(cx - 24, base_y + 4), (cx + 18, base_y + 4)], fill=RED, width=1)
    # Lotus leaf rising on the left (black curved pad + stem)
    draw.line([(cx - 18, base_y), (cx - 22, base_y - 24)], fill=BLACK, width=2)
    draw.pieslice(
        [cx - 38, base_y - 32, cx - 6, base_y - 14], 180, 360, fill=WHITE, outline=BLACK, width=2
    )
    draw.line([(cx - 22, base_y - 24), (cx - 29, base_y - 28)], fill=BLACK, width=1)
    draw.line([(cx - 22, base_y - 24), (cx - 15, base_y - 28)], fill=BLACK, width=1)
    # Blooming lotus on right (stem + layered red/white petals)
    draw.line([(cx + 6, base_y), (cx + 6, base_y - 18)], fill=BLACK, width=2)
    # Side petals (white w/ red outline)
    draw.polygon(
        [(cx + 6, base_y - 16), (cx - 10, base_y - 26), (cx - 2, base_y - 14)],
        fill=WHITE,
        outline=RED,
    )
    draw.polygon(
        [(cx + 6, base_y - 16), (cx + 22, base_y - 26), (cx + 14, base_y - 14)],
        fill=WHITE,
        outline=RED,
    )
    # Center petals (crisp red with black outline)
    draw.polygon(
        [
            (cx + 6, base_y - 36),
            (cx - 3, base_y - 22),
            (cx + 6, base_y - 14),
            (cx + 15, base_y - 22),
        ],
        fill=RED,
        outline=BLACK,
    )
    draw.line([(cx + 6, base_y - 34), (cx + 6, base_y - 16)], fill=WHITE, width=1)


def _draw_vignette_crescent(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """11. 新月星河：朱红弯月 + 墨云 + 像素星芒。"""
    mx, my = x2 - 36, y2 - 32
    # Red crescent moon (red circle carved by offset white circle)
    draw.ellipse([mx - 15, my - 15, mx + 15, my + 15], fill=RED)
    draw.ellipse([mx - 7, my - 19, mx + 21, my + 9], fill=WHITE)
    # Crisp 4-point pixel stars
    for sx, sy, s, col in [
        (mx - 34, my - 8, 4, BLACK),
        (mx - 20, my + 12, 3, RED),
        (mx + 14, my - 14, 3, BLACK),
        (mx - 48, my + 6, 2, RED),
    ]:
        draw.line([(sx - s, sy), (sx + s, sy)], fill=col, width=1)
        draw.line([(sx, sy - s), (sx, sy + s)], fill=col, width=1)
    # Minimal cloud ribbon beneath moon
    draw.rounded_rectangle(
        [mx - 28, my + 14, mx + 10, my + 20], radius=3, fill=WHITE, outline=BLACK, width=1
    )
    draw.rounded_rectangle(
        [mx - 16, my + 10, mx + 4, my + 16], radius=3, fill=WHITE, outline=BLACK, width=1
    )
    draw.rectangle([mx - 25, my + 15, mx + 7, my + 19], fill=WHITE)


def _draw_vignette_fan(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """12. 红日折扇：墨骨和风折扇 + 红日纹 + 流苏。"""
    cx, pivot_y = x2 - 44, y2 - 12
    r_out, r_in = 34, 12
    # Fan arc body (210..330 deg = open upwards!)
    draw.pieslice(
        [cx - r_out, pivot_y - r_out, cx + r_out, pivot_y + r_out],
        210,
        330,
        fill=WHITE,
        outline=BLACK,
        width=2,
    )
    # Red sun motif inside the fan face
    draw.ellipse([cx - 8, pivot_y - 28, cx + 8, pivot_y - 12], fill=RED)
    # Clear inner pivot cutout & draw fan ribs
    draw.pieslice(
        [cx - r_in, pivot_y - r_in, cx + r_in, pivot_y + r_in],
        208,
        332,
        fill=WHITE,
        outline=BLACK,
        width=1,
    )
    for deg in (210, 234, 258, 282, 306, 330):
        rad = math.radians(deg)
        draw.line(
            [
                (cx, pivot_y),
                (round(cx + math.cos(rad) * r_out), round(pivot_y + math.sin(rad) * r_out)),
            ],
            fill=BLACK,
            width=1,
        )
    # Red pivot stud + short red tassel
    draw.ellipse([cx - 3, pivot_y - 3, cx + 3, pivot_y + 3], fill=RED, outline=BLACK, width=1)
    draw.line([(cx, pivot_y + 3), (cx + 4, pivot_y + 9)], fill=RED, width=2)


def _draw_vignette_cat(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """13. 窗台黑猫：静坐看红月的极简黑猫剪影。"""
    cx, base_y = x2 - 44, y2 - 8
    # Red full moon in upper-left
    draw.ellipse([cx - 42, base_y - 44, cx - 26, base_y - 28], fill=RED)
    # Windowsill line
    draw.line([(cx - 46, base_y), (cx + 28, base_y)], fill=BLACK, width=2)
    # Seated cat body (sleek black oval + triangle silhouette)
    draw.ellipse([cx - 10, base_y - 22, cx + 10, base_y + 2], fill=BLACK)
    draw.rectangle([cx - 10, base_y - 4, cx + 10, base_y], fill=BLACK)
    # Cat head + pointed ears
    draw.ellipse([cx - 8, base_y - 34, cx + 6, base_y - 20], fill=BLACK)
    draw.polygon([(cx - 8, base_y - 30), (cx - 9, base_y - 39), (cx - 2, base_y - 33)], fill=BLACK)
    draw.polygon([(cx + 6, base_y - 30), (cx + 7, base_y - 39), (cx, base_y - 33)], fill=BLACK)
    # Cute white eye dot looking toward the red moon + red collar!
    draw.point((cx - 4, base_y - 28), fill=WHITE)
    draw.line([(cx - 7, base_y - 21), (cx + 6, base_y - 21)], fill=RED, width=2)
    # Curled tail sweeping right
    draw.arc([cx + 4, base_y - 16, cx + 24, base_y], 290, 120, fill=BLACK, width=2)


def _draw_vignette_ginkgo(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """14. 银杏双叶：红白双片银杏叶与细枝。"""
    # Delicate branch sweeping from right edge
    draw.line([(x2 - 8, y2 - 14), (x2 - 74, y2 - 24)], fill=BLACK, width=2)
    # Leaf 1 (RED fan leaf on upper right)
    lx1, ly1 = x2 - 34, y2 - 20
    draw.line([(lx1, ly1), (lx1 - 4, ly1 - 10)], fill=BLACK, width=1)
    draw.pieslice(
        [lx1 - 20, ly1 - 30, lx1 + 12, ly1 + 2], 210, 330, fill=RED, outline=BLACK, width=1
    )
    # Center notch on ginkgo leaf
    draw.polygon([(lx1 - 4, ly1 - 30), (lx1 - 6, ly1 - 24), (lx1 - 2, ly1 - 24)], fill=WHITE)
    # Leaf 2 (WHITE with black outline & red veins on lower left)
    lx2, ly2 = x2 - 62, y2 - 23
    draw.line([(lx2, ly2), (lx2 - 8, ly2 - 6)], fill=BLACK, width=1)
    draw.pieslice(
        [lx2 - 26, ly2 - 26, lx2 + 6, ly2 + 6], 185, 305, fill=WHITE, outline=BLACK, width=2
    )
    for deg in (220, 245, 270):
        rad = math.radians(deg)
        draw.line(
            [
                (lx2 - 10, ly2 - 10),
                (round(lx2 - 10 + math.cos(rad) * 14), round(ly2 - 10 + math.sin(rad) * 14)),
            ],
            fill=RED,
            width=1,
        )


def _draw_vignette_pagoda(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """15. 远山古塔：三层墨色古塔 + 塔后红月。"""
    cx, base_y = x2 - 42, y2 - 6
    # Glowing red moon behind upper pagoda
    draw.ellipse([cx - 26, base_y - 46, cx - 4, base_y - 24], fill=RED)
    # Spire tip
    draw.line([(cx, base_y - 48), (cx, base_y - 40)], fill=BLACK, width=2)
    # 3 graceful upturned eaves tiers
    tiers = [
        (base_y - 36, 12, 7),
        (base_y - 24, 16, 10),
        (base_y - 12, 20, 13),
    ]
    for ty, roof_hw, body_hw in tiers:
        # Upturned eaves roof
        roof = [
            (cx - roof_hw, ty),
            (cx - body_hw + 2, ty - 5),
            (cx + body_hw - 2, ty - 5),
            (cx + roof_hw, ty),
        ]
        draw.polygon(roof, fill=BLACK)
        # Tier wall (white with black outline)
        draw.rectangle([cx - body_hw, ty, cx + body_hw, ty + 7], fill=WHITE, outline=BLACK, width=1)
        # Tiny red window accent in center of each floor
        draw.rectangle([cx - 2, ty + 2, cx + 2, ty + 5], fill=RED)
    draw.line([(cx - 28, base_y), (cx + 26, base_y)], fill=BLACK, width=2)


def _draw_vignette_windchime(draw: ImageDraw.ImageDraw, x2: int, y2: int):
    """16. 檐下风铃：细枝垂风铃 + 飘动短册。"""
    # Delicate branch at top
    draw.line([(x2 - 8, y2 - 50), (x2 - 72, y2 - 46)], fill=BLACK, width=2)
    fx, fy = x2 - 42, y2 - 34
    # String
    draw.line([(fx, y2 - 48), (fx, fy - 7)], fill=BLACK, width=1)
    # Bell dome (white with crisp black outline & red inner accent band)
    draw.pieslice([fx - 11, fy - 8, fx + 11, fy + 10], 180, 360, fill=RED, outline=BLACK, width=2)
    draw.line([(fx - 11, fy + 1), (fx + 11, fy + 1)], fill=BLACK, width=2)
    draw.arc([fx - 7, fy - 5, fx + 7, fy + 6], 200, 260, fill=WHITE, width=1)
    # Clapper + string down to swaying paper strip (短册)
    draw.ellipse([fx - 2, fy + 1, fx + 2, fy + 5], fill=BLACK)
    draw.line([(fx, fy + 5), (fx - 3, fy + 10)], fill=BLACK, width=1)
    # Slightly tilted white paper tag with red border + tiny red brush line
    tag = [(fx - 7, fy + 10), (fx + 1, fy + 10), (fx - 2, fy + 26), (fx - 10, fy + 26)]
    draw.polygon(tag, fill=WHITE, outline=RED)
    for i in range(len(tag)):
        draw.line([tag[i], tag[(i + 1) % len(tag)]], fill=RED, width=1)
    draw.line([(fx - 4, fy + 14), (fx - 6, fy + 22)], fill=BLACK, width=1)


DAILY_VIGNETTES: list[tuple[str, Any, str]] = [
    ("plum", _draw_vignette_plum, "今日清闲 · 宜专注"),
    ("bamboo", _draw_vignette_bamboo, "竹影清风 · 宜静思"),
    ("tea", _draw_vignette_tea, "茶烟轻扬 · 宜小憩"),
    ("boat", _draw_vignette_boat, "轻舟过水 · 宜沉淀"),
    ("pine", _draw_vignette_pine, "松风入怀 · 宜散步"),
    ("crane", _draw_vignette_crane, "纸鹤轻飞 · 宜读书"),
    ("lantern", _draw_vignette_lantern, "灯火可亲 · 宜写字"),
    ("torii", _draw_vignette_torii, "鸟居静立 · 宜慢行"),
    ("koi", _draw_vignette_koi, "锦鲤戏波 · 宜好运"),
    ("lotus", _draw_vignette_lotus, "荷风送香 · 宜清心"),
    ("crescent", _draw_vignette_crescent, "星月微明 · 宜复盘"),
    ("fan", _draw_vignette_fan, "清风徐来 · 宜思考"),
    ("cat", _draw_vignette_cat, "猫影慵懒 · 宜放空"),
    ("ginkgo", _draw_vignette_ginkgo, "一叶知时 · 宜记录"),
    ("pagoda", _draw_vignette_pagoda, "塔影浮云 · 宜远眺"),
    ("windchime", _draw_vignette_windchime, "风铃轻响 · 宜发呆"),
]


def draw_daily_vignette(draw: ImageDraw.ImageDraw, x2: int, y2: int, today: datetime.date) -> str:
    """Draw today's rotating minimalist corner illustration and return its whisper."""
    _, draw_fn, whisper = DAILY_VIGNETTES[today.toordinal() % len(DAILY_VIGNETTES)]
    draw_fn(draw, x2, y2)
    return whisper


def draw_outlined_block_digit(
    draw: ImageDraw.ImageDraw,
    ox: int,
    oy: int,
    digit: str,
    cell: int,
    fill_col: tuple[int, int, int],
    outline_px: int = 3,
    shadow_px: int = 3,
    inner_border: int | None = None,
):
    grid = BLOCK_DIGITS.get(digit, BLOCK_DIGITS["0"])
    rows, cols = len(grid), len(grid[0])

    if shadow_px > 0:
        for r in range(rows):
            for c in range(cols):
                if grid[r][c] == "#":
                    x1 = ox + c * cell - outline_px + shadow_px
                    y1 = oy + r * cell - outline_px + shadow_px
                    x2 = ox + (c + 1) * cell + outline_px - 1 + shadow_px
                    y2 = oy + (r + 1) * cell + outline_px - 1 + shadow_px
                    draw.rectangle([x1, y1, x2, y2], fill=BLACK)

    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == "#":
                x1 = ox + c * cell - outline_px
                y1 = oy + r * cell - outline_px
                x2 = ox + (c + 1) * cell + outline_px - 1
                y2 = oy + (r + 1) * cell + outline_px - 1
                draw.rectangle([x1, y1, x2, y2], fill=BLACK)

    if inner_border is not None:
        visited = [[False] * cols for _ in range(rows)]
        queue: list[tuple[int, int]] = []
        for r in range(rows):
            for c in range(cols):
                if (r in (0, rows - 1) or c in (0, cols - 1)) and grid[r][c] == ".":
                    visited[r][c] = True
                    queue.append((r, c))
        while queue:
            rr, cc = queue.pop()
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = rr + dr, cc + dc
                if (
                    0 <= nr < rows
                    and 0 <= nc < cols
                    and not visited[nr][nc]
                    and grid[nr][nc] == "."
                ):
                    visited[nr][nc] = True
                    queue.append((nr, nc))
        for r in range(rows):
            for c in range(cols):
                if grid[r][c] == "." and not visited[r][c]:
                    x1 = ox + c * cell
                    y1 = oy + r * cell
                    x2 = ox + (c + 1) * cell - 1
                    y2 = oy + (r + 1) * cell - 1
                    pad_l = inner_border if (c > 0 and grid[r][c - 1] == "#") else 0
                    pad_r = inner_border if (c + 1 < cols and grid[r][c + 1] == "#") else 0
                    pad_t = inner_border if (r > 0 and grid[r - 1][c] == "#") else 0
                    pad_b = inner_border if (r + 1 < rows and grid[r + 1][c] == "#") else 0
                    if x1 + pad_l <= x2 - pad_r and y1 + pad_t <= y2 - pad_b:
                        draw.rectangle([x1 + pad_l, y1 + pad_t, x2 - pad_r, y2 - pad_b], fill=WHITE)

    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == "#":
                x1 = ox + c * cell
                y1 = oy + r * cell
                x2 = ox + (c + 1) * cell - 1
                y2 = oy + (r + 1) * cell - 1
                draw.rectangle([x1, y1, x2, y2], fill=fill_col)


def draw_bird(draw: ImageDraw.ImageDraw, cx: int, cy: int, s: int = 4, color=BLACK):
    draw.line([(cx - s, cy + 1), (cx - s // 2, cy - 2), (cx, cy + 1)], fill=color, width=1)
    draw.line([(cx, cy + 1), (cx + s // 2, cy - 2), (cx + s, cy + 1)], fill=color, width=1)


def draw_ukiyoe_date_scene(
    draw: ImageDraw.ImageDraw,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    today: datetime.date,
    fonts: FontCache,
):
    lcx = (x1 + x2) / 2

    # 1. Pure clean round RED sun with 8 crisp short rays tucked cleanly in upper-right sky
    sun_cx, sun_cy, sun_r = x2 - 20, y1 + 20, 9
    draw.ellipse([sun_cx - sun_r, sun_cy - sun_r, sun_cx + sun_r, sun_cy + sun_r], fill=RED)
    for deg in range(0, 360, 45):
        rad = math.radians(deg)
        r1 = sun_r + 3
        r2 = sun_r + 7
        rx1 = round(sun_cx + math.cos(rad) * r1)
        ry1 = round(sun_cy + math.sin(rad) * r1)
        rx2 = round(sun_cx + math.cos(rad) * r2)
        ry2 = round(sun_cy + math.sin(rad) * r2)
        draw.line([(rx1, ry1), (rx2, ry2)], fill=RED, width=2)

    # Tiny distant ink birds in upper-left sky
    draw_bird(draw, x1 + 18, y1 + 15, s=5, color=BLACK)
    draw_bird(draw, x1 + 31, y1 + 22, s=4, color=BLACK)

    # 2. Far distant mountain range (delicate red ridge line)
    far_pts = [
        (x1, y2),
        (x1, y2 - 42),
        (x1 + 36, y2 - 66),
        (x1 + 74, y2 - 46),
        (x1 + 122, y2 - 70),
        (x1 + 168, y2 - 48),
        (x1 + 206, y2 - 64),
        (x2, y2 - 44),
        (x2, y2),
    ]
    draw.polygon(far_pts, fill=WHITE)
    draw.line(far_pts[1:-1], fill=RED, width=1)

    # 3. Near mountain peaks (crisp black outline + horizontal ink-hatch shaded slopes)
    near_left = [(x1, y2), (x1, y2 - 26), (x1 + 48, y2 - 54), (x1 + 104, y2 - 18), (x1 + 104, y2)]
    near_right = [(x1 + 118, y2), (x1 + 118, y2 - 22), (x1 + 180, y2 - 56), (x2, y2 - 28), (x2, y2)]
    draw.polygon(near_left, fill=WHITE)
    draw.polygon(near_right, fill=WHITE)
    for sy in range(y2 - 50, y2 - 6, 3):
        t = (sy - (y2 - 54)) / 36.0
        if 0 < t <= 1:
            lx = int(x1 + 48 + t * 50)
            rx = int(x1 + 48 + t * 14)
            draw.line([(rx, sy), (lx, sy)], fill=BLACK, width=1)
    for sy in range(y2 - 52, y2 - 6, 3):
        t = (sy - (y2 - 56)) / 28.0
        if 0 < t <= 1:
            lx = int(x1 + 180 + t * (x2 - (x1 + 180)))
            rx = int(x1 + 180 + t * 12)
            draw.line([(rx, sy), (lx, sy)], fill=BLACK, width=1)
    draw.line(near_left[1:-1], fill=BLACK, width=2)
    draw.line(near_right[1:-1], fill=BLACK, width=2)

    # 4. Gentle red & black water wave ripples along the bottom
    for wy, col in [(y2 - 10, RED), (y2 - 5, BLACK)]:
        pts = []
        for wx in range(x1 + 4, x2 - 4, 4):
            dy = round(math.sin((wx - x1) * 0.22) * 1.5)
            pts.append((wx, wy + dy))
        draw.line(pts, fill=col, width=1)

    # 5. Handcrafted 10x14 8-bit pixel numerals floating crisply in open sky
    cell = 5
    gap = 10
    digit_cols = len(BLOCK_DIGITS["0"][0])
    total_w = digit_cols * cell * 2 + gap
    start_x = round(lcx - total_w / 2) - 2
    start_y = y1 + 24
    day_str = f"{today.day:02d}"
    draw_outlined_block_digit(
        draw,
        start_x,
        start_y,
        day_str[0],
        cell,
        WHITE,
        outline_px=2,
        shadow_px=3,
        inner_border=2,
    )
    draw_outlined_block_digit(
        draw,
        start_x + digit_cols * cell + gap,
        start_y,
        day_str[1],
        cell,
        RED,
        outline_px=2,
        shadow_px=3,
        inner_border=2,
    )

    # 6. Centered framed Lunar date badge resting over the mountain base
    box_w, box_h = 132, 24
    bx1, by1 = round(lcx - box_w / 2), y2 - 36
    bx2, by2 = bx1 + box_w, by1 + box_h
    draw.rectangle([bx1 + 2, by1 + 2, bx2 + 2, by2 + 2], fill=BLACK)
    draw.rectangle([bx1, by1, bx2, by2], fill=WHITE, outline=RED, width=2)
    draw_text_center(draw, lcx, (by1 + by2) / 2, lunar_full_text(today), fonts.get(14), RED)


def solar_term_name(d: datetime.date) -> str:
    if not (2000 <= d.year <= 2099):
        return ""
    y = d.year % 100
    for month, name, c_val in _SOLAR_TERMS_21C:
        if month != d.month:
            continue
        leap_adj = (y - 1) // 4 if month <= 2 else y // 4
        term_day = int(y * 0.2422 + c_val) - leap_adj
        if d.day == term_day:
            return name
    return ""


def festival_label(d: datetime.date) -> str:
    if (d.month, d.day) in SOLAR_FESTIVALS:
        return SOLAR_FESTIVALS[(d.month, d.day)]
    ld = LunarDate.fromSolarDate(d.year, d.month, d.day)
    if not ld.isLeapMonth and (ld.month, ld.day) in LUNAR_FESTIVALS:
        return LUNAR_FESTIVALS[(ld.month, ld.day)]
    nxt = d + datetime.timedelta(days=1)
    ld_nxt = LunarDate.fromSolarDate(nxt.year, nxt.month, nxt.day)
    if not ld_nxt.isLeapMonth and (ld_nxt.month, ld_nxt.day) == (1, 1):
        return "除夕"
    return solar_term_name(d)


def draw_simple_month_calendar(
    draw: ImageDraw.ImageDraw,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    today: datetime.date,
    fonts: FontCache,
):
    """Editorial woodblock month calendar with striped header, dotted grid, and weekend hatch."""
    draw_anime_shadow(draw, x1, y1, x2, y2, dx=6, dy=6)
    draw.rectangle([x1, y1, x2, y2], fill=WHITE, outline=RED, width=2)

    gx1, gx2 = x1 + 6, x2 - 6
    col_w = (gx2 - gx1) / 7.0
    hdr_y1, hdr_y2 = y1 + 2, y1 + 28
    hdr_cy = (hdr_y1 + hdr_y2) // 2 + 1

    draw_diag_hatch(draw, x1 + 2, hdr_y1, x2 - 2, hdr_y2 - 1, color=RED, step=6, width=1)
    for c_idx, lbl in enumerate(["一", "二", "三", "四", "五", "六", "日"]):
        cx = gx1 + c_idx * col_w + col_w / 2.0
        draw.rectangle([round(cx - 8), hdr_cy - 8, round(cx + 8), hdr_cy + 8], fill=WHITE)
        draw_text_center(draw, cx, hdr_cy, lbl, fonts.get(12), RED if c_idx >= 5 else BLACK)
    draw.line([(x1 + 2, hdr_y2), (x2 - 2, hdr_y2)], fill=RED, width=1)

    cal = calendar.Calendar(firstweekday=0)
    weeks = cal.monthdatescalendar(today.year, today.month)
    gy1, gy2 = y1 + 31, y2 - 5
    row_h = (gy2 - gy1) / float(len(weeks))

    for r_idx in range(1, len(weeks)):
        ry = round(gy1 + r_idx * row_h)
        draw_dotted_hline(draw, gx1, gx2, ry, color=RED, step=4)
    for c_idx in range(1, 7):
        vx = round(gx1 + c_idx * col_w)
        draw_dotted_vline(draw, vx, gy1, gy2, color=RED if c_idx == 5 else BLACK, step=5)

    for r_idx, week in enumerate(weeks):
        cell_y1 = round(gy1 + r_idx * row_h)
        cell_y2 = round(gy1 + (r_idx + 1) * row_h)
        cy = (cell_y1 + cell_y2) / 2.0
        for c_idx, d in enumerate(week):
            cell_x1 = round(gx1 + c_idx * col_w)
            cell_x2 = round(gx1 + (c_idx + 1) * col_w)
            cx = (cell_x1 + cell_x2) / 2.0

            if d.month != today.month:
                draw_diag_hatch(
                    draw,
                    cell_x1 + 3,
                    cell_y1 + 3,
                    cell_x2 - 3,
                    cell_y2 - 3,
                    color=BLACK,
                    step=6,
                    width=1,
                    direction=-1,
                )
                continue

            fest = festival_label(d)
            if c_idx >= 5:
                draw_diag_hatch(
                    draw,
                    cell_x1 + 2,
                    cell_y1 + 2,
                    cell_x2 - 2,
                    cell_y2 - 2,
                    color=RED,
                    step=8,
                    width=1,
                )

            if d == today:
                bx1, by1 = round(cx - 14), round(cy - 12)
                bx2, by2 = round(cx + 14), round(cy + 12)
                draw.rectangle([bx1 + 2, by1 + 2, bx2 + 2, by2 + 2], fill=BLACK)
                draw.rectangle([bx1, by1, bx2, by2], fill=RED, outline=BLACK, width=1)
                if fest:
                    draw_bold_text_center(draw, cx, cy - 6, str(d.day), fonts.get(12), WHITE)
                    draw_text_center(draw, cx, cy + 7, fest, fonts.get(12), WHITE)
                else:
                    draw_bold_text_center(draw, cx, cy, str(d.day), fonts.get(16), WHITE)
                continue

            if c_idx >= 5:
                if fest:
                    draw.rectangle(
                        [round(cx - 12), round(cy - 12), round(cx + 12), round(cy + 12)],
                        fill=WHITE,
                    )
                else:
                    draw.rectangle(
                        [round(cx - 10), round(cy - 8), round(cx + 10), round(cy + 8)],
                        fill=WHITE,
                    )

            if fest:
                num_col = RED if c_idx >= 5 else BLACK
                draw_bold_text_center(draw, cx, cy - 6, str(d.day), fonts.get(14), num_col)
                draw_text_center(draw, cx, cy + 7, fest, fonts.get(12), RED)
            else:
                draw_bold_text_center(
                    draw, cx, cy, str(d.day), fonts.get(16), RED if c_idx >= 5 else BLACK
                )


def render_c2_image(
    snapshot: dict[str, Any],
    bat_pct: int | None,
    bat_mv: int | None,
    zpix_path: str = DEFAULT_ZPIX_PATH,
) -> Image.Image:
    fonts = FontCache(zpix_path)
    today = datetime.date.fromisoformat(snapshot.get("date") or datetime.date.today().isoformat())
    weather = snapshot.get("weather") or None
    events = snapshot.get("events") or []
    tasks = snapshot.get("tasks") or []

    img = Image.new("RGB", (EPD_WIDTH, EPD_HEIGHT), WHITE)
    draw = ImageDraw.Draw(img)

    # --- Top Bar: white bar, Oriental Pearl + 上海, centered weather, right battery ---
    x1, y1, x2, y2 = 12, 10, EPD_WIDTH - 18, 44
    draw_anime_shadow(draw, x1, y1, x2, y2, dx=4, dy=4)
    draw.rectangle([x1, y1, x2, y2], fill=WHITE, outline=RED, width=2)
    draw.line([(x1 + 4, y1 + 4), (x1 + 4, y2 - 4)], fill=RED, width=1)
    draw.line([(x2 - 4, y1 + 4), (x2 - 4, y2 - 4)], fill=RED, width=1)

    cy = (y1 + y2) // 2 + 1
    draw_oriental_pearl_icon(draw, x1 + 19, cy - 1)
    draw_text_vc(draw, x1 + 32, cy, "上海", fonts.get(14), BLACK)

    if weather and weather.get("temp") is not None:
        low = weather.get("low")
        high = weather.get("high")
        desc = zh_weather_desc(
            display_condition(str(weather.get("desc") or ""), weather.get("cloud"))
        )
        temp_str = f"{weather['temp']}°" + (f" {desc}" if desc else "")
        range_w = 0
        if low is not None or high is not None:
            lw = text_size(draw, f"{low}°", fonts.get(12))[0] if low is not None else 0
            hw = text_size(draw, f"{high}°", fonts.get(12))[0] if high is not None else 0
            range_w = max(lw, hw) + 8
        temp_w = text_size(draw, temp_str, fonts.get(14))[0]
        total_w = range_w + WEATHER_ICON_SIZE + 6 + temp_w
        wx = round((x1 + x2) / 2 - total_w / 2)

        draw.line([(wx - 34, cy), (wx - 12, cy)], fill=RED, width=1)
        draw.line([(wx + total_w + 12, cy), (wx + total_w + 34, cy)], fill=RED, width=1)

        if range_w > 0:
            if low is not None:
                draw_text_right_vc(draw, wx + range_w - 8, cy - 6, f"{low}°", fonts.get(12), BLACK)
            if high is not None:
                draw_text_right_vc(draw, wx + range_w - 8, cy + 7, f"{high}°", fonts.get(12), RED)
        icon_x = wx + range_w
        kind = weather_icon(desc, weather.get("icon", "unknown"), weather.get("night", False))
        with Image.open(ICON_DIR / f"{kind}.png") as icon:
            img.paste(icon, (icon_x, cy - WEATHER_ICON_SIZE // 2))
        draw_text_vc(draw, icon_x + WEATHER_ICON_SIZE + 6, cy, temp_str, fonts.get(14), BLACK)

    draw_light_battery(draw, fonts, x2 - 10, cy, bat_pct, bat_mv)

    # --- Left Top: Bigger & Bolder DEC / WED plaques + 8-bit '02' + Ukiyo-e landscape ---
    lx1, lx2, dy1, dy2 = 12, 246, 56, 260
    draw_anime_shadow(draw, lx1, dy1, lx2, dy2, dx=5, dy=5)
    draw.rectangle([lx1, dy1, lx2, dy2], fill=WHITE, outline=RED, width=2)
    f_hdr_bold = fonts.header_bold(15)
    draw_solid_plaque_bar(
        draw,
        lx1 + 2,
        dy1 + 2,
        lx2 - 2,
        dy1 + 31,
        EN_MONTHS_SHORT[today.month],
        f_hdr_bold,
        bar_fill=RED,
        right_meta=EN_WEEKDAYS_SHORT[today.weekday()],
        f_meta=f_hdr_bold,
    )
    draw.line([(lx1, dy1 + 32), (lx2, dy1 + 32)], fill=BLACK, width=1)
    draw_ukiyoe_date_scene(draw, lx1 + 2, dy1 + 33, lx2 - 2, dy2 - 2, today, fonts)

    # --- Left Bottom: Simple Month Calendar (larger & bolder dates + festivals) ---
    draw_simple_month_calendar(draw, lx1, 274, lx2, 466, today, fonts)

    # --- Right Full Height: Today Schedule & Tasks (timeline + tasks + corner vignette) ---
    rx1, rx2, ry1, ry2 = 260, EPD_WIDTH - 18, 56, 466
    done_cnt = sum(1 for t in tasks if t.get("done"))
    right_meta = f"日程 {len(events)} · 待办 {done_cnt}/{len(tasks)}"

    draw_anime_shadow(draw, rx1, ry1, rx2, ry2, dx=5, dy=5)
    draw.rectangle([rx1, ry1, rx2, ry2], fill=WHITE, outline=RED, width=2)
    draw_solid_plaque_bar(
        draw,
        rx1 + 2,
        ry1 + 2,
        rx2 - 2,
        ry1 + 31,
        "今日日程 · 待办",
        fonts.get(14),
        bar_fill=RED,
        sprite=sprite_tasks(accent=RED, fg=BLACK, bg=WHITE),
        right_meta=right_meta,
        f_meta=fonts.get(12),
    )
    draw.line([(rx1, ry1 + 32), (rx2, ry1 + 32)], fill=BLACK, width=1)

    tx1, ty1, tx2, ty2 = rx1 + 6, ry1 + 36, rx2 - 6, ry2 - 6

    y = ty1 + 18
    pw_s = draw_section_pill(draw, tx1 + 8, y, "日程", fonts.get(12), filled=True)
    for dx in range(tx1 + 8 + pw_s + 10, tx2 - 8, 5):
        draw.point((dx, y), fill=RED)
    y += 28

    max_events = min(len(events), 6 if len(tasks) <= 4 else 5)
    shown_events = events[:max_events]

    if shown_events:
        spine_x = tx1 + 16
        max_time_w = max(
            text_size(draw, str(ev.get("time") or "全天"), fonts.get(12))[0] for ev in shown_events
        )
        pw = max(54, min(92, max_time_w + 14))
        if len(shown_events) > 1:
            draw.line(
                [(spine_x, y), (spine_x, y + (len(shown_events) - 1) * 34)], fill=RED, width=2
            )
        for idx, ev in enumerate(shown_events):
            t_str = str(ev.get("time") or "全天")
            title = str(ev.get("title") or "")
            loc = str(ev.get("location") or "")
            is_next = bool(ev.get("highlight", idx == 0))

            if is_next:
                draw.rectangle(
                    [spine_x - 4, y - 4, spine_x + 4, y + 4], fill=RED, outline=BLACK, width=1
                )
            else:
                draw.rectangle(
                    [spine_x - 3, y - 3, spine_x + 3, y + 3], fill=WHITE, outline=RED, width=2
                )

            bx = spine_x + 14
            if is_next:
                draw.rectangle([bx + 2, y - 8, bx + pw + 2, y + 12], fill=BLACK)
            draw.rectangle(
                [bx, y - 10, bx + pw, y + 10],
                fill=RED if is_next else WHITE,
                outline=BLACK if is_next else RED,
                width=1 if is_next else 2,
            )
            draw_text_center(draw, bx + pw / 2, y, t_str, fonts.get(12), WHITE if is_next else RED)
            f_body = fonts.body(16)
            loc_w = (text_size(draw, loc, fonts.get(12))[0] + 14) if loc else 0
            max_w = (tx2 - 10 - loc_w) - (bx + pw + 12)
            draw.fontmode = "1"
            draw_text_vc(
                draw,
                bx + pw + 12,
                y,
                truncate_text(draw, title, f_body, max_w),
                f_body,
                BLACK,
            )
            if loc:
                draw_text_right_vc(draw, tx2 - 10, y, loc, fonts.get(12), RED if is_next else BLACK)
            draw.fontmode = "L"
            draw_dotted_hline(draw, tx1 + 30, tx2 - 10, y + 16, color=RED, step=6)
            y += 34
    else:
        draw.fontmode = "1"
        draw_text_vc(draw, tx1 + 14, y, "今日暂无日历日程  ·  自由支配时间", fonts.body(16), BLACK)
        draw.fontmode = "L"
        y += 34

    y += 10
    pw_t = draw_section_pill(draw, tx1 + 8, y, "待办", fonts.get(12), filled=False)
    for dx in range(tx1 + 8 + pw_t + 10, tx2 - 8, 5):
        draw.point((dx, y), fill=RED)
    y += 28

    if tasks:
        f_badge = fonts.get(12)
        task_badges: list[str] = []
        for t in tasks:
            if "badge" in t:
                task_badges.append(str(t.get("badge") or ""))
            else:
                mins = int(t.get("minutes") or 0)
                task_badges.append(f"{mins}m" if mins > 0 else "")
        non_empty_badges = [b for b in task_badges if b]
        max_badge_w = (
            max(text_size(draw, b, f_badge)[0] for b in non_empty_badges) if non_empty_badges else 0
        )
        shared_dur_w = max(46, min(96, max_badge_w + 14)) if non_empty_badges else 0

        for t, dur in zip(tasks, task_badges, strict=True):
            if y > ty2 - 18:
                break
            done = bool(t.get("done"))
            title = str(t.get("title") or "")
            urgent = bool(t.get("urgent"))

            cb_col = RED if (urgent or done) else BLACK
            x_cb = tx1 + 10
            draw.rectangle([x_cb, y - 7, x_cb + 15, y + 8], fill=WHITE, outline=cb_col, width=2)
            if done:
                draw.rectangle([x_cb + 2, y - 5, x_cb + 13, y + 6], fill=RED)
                draw.line(
                    [(x_cb + 3, y), (x_cb + 6, y + 4), (x_cb + 12, y - 3)], fill=WHITE, width=2
                )

            dur_w = shared_dur_w if dur else 0
            if dur:
                if done:
                    badge_fill, badge_border, badge_fg = BLACK, BLACK, WHITE
                elif urgent:
                    badge_fill, badge_border, badge_fg = WHITE, RED, RED
                else:
                    badge_fill, badge_border, badge_fg = WHITE, BLACK, BLACK
                draw.rectangle(
                    [tx2 - 10 - dur_w, y - 10, tx2 - 10, y + 10],
                    fill=badge_fill,
                    outline=badge_border,
                    width=1,
                )
                draw_text_center(draw, tx2 - 10 - dur_w / 2, y, dur, f_badge, badge_fg)

            f_body = fonts.body(16)
            max_w = (tx2 - 10 - (dur_w + 10 if dur else 0)) - (tx1 + 36)
            s = truncate_text(draw, title, f_body, max_w)
            draw.fontmode = "1"
            draw_text_vc(draw, tx1 + 36, y, s, f_body, BLACK)
            draw.fontmode = "L"
            if done and s:
                tw_a, _ = text_size(draw, s, f_body)
                draw.line([(tx1 + 36, y), (tx1 + 36 + tw_a, y)], fill=RED, width=1)
            for dx in range(tx1 + 36, tx2 - 10, 6):
                draw.point((dx, y + 14), fill=RED)
            y += 34
    else:
        draw.fontmode = "1"
        draw_text_vc(draw, tx1 + 14, y, "暂无今日待办", fonts.body(16), BLACK)
        draw.fontmode = "L"
        y += 34

    if y < ty2 - 64:
        whisper = draw_daily_vignette(draw, tx2, ty2, today)
        if whisper:
            wx1 = tx1 + 14
            max_ww = (tx2 - 135) - wx1
            f_wh = fonts.get(12)
            shown_wh = truncate_text(draw, whisper, f_wh, max_ww)
            ww, _ = text_size(draw, shown_wh, f_wh)
            text_cy = ty2 - 22
            line_y = ty2 - 11
            wx2 = wx1 + ww + 6
            draw_text_vc(draw, wx1, text_cy, shown_wh, f_wh, RED)
            draw.line([(wx1, line_y), (wx2, line_y)], fill=RED, width=1)
            draw_diag_hatch(
                draw, wx1 + 3, line_y + 1, wx2 + 3, line_y + 5, color=BLACK, step=4, width=1
            )

    return img


def quantize_to_preview(img: Image.Image, driver) -> tuple[bytes, bytes, Image.Image]:
    bw, red = driver.quantize_bwr(img, dither=False)
    prev = driver.planes_to_preview(bw, red)
    return bw, red, prev


def main():
    ap = argparse.ArgumentParser(
        description='Render & push Ukiyo-e Red+White dashboard to 7.5" EPD.'
    )
    ap.add_argument(
        "--snapshot", required=True, help="Path to snapshot JSON file (or '-' for stdin)"
    )
    ap.add_argument(
        "--driver-dir", default=DEFAULT_DRIVER_DIR, help="Path to screen_play/host directory"
    )
    ap.add_argument("--out", help="Optional path to save quantized 3-color PNG preview")
    ap.add_argument("--font", default=DEFAULT_ZPIX_PATH, help="Path to Zpix/TTF/WOFF2 font")
    ap.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0)
    ap.add_argument("--address", default="", help="Target BLE MAC / short-ID / name / OS UUID")
    ap.add_argument("--mode", type=int, default=0, help="EPD init mode (0=golden Test C)")
    ap.add_argument(
        "--fast", action="store_true", help="Write-without-response with sync every 8 packets"
    )
    ap.add_argument("--wait", action="store_true", help="Wait until panel refresh finishes")
    ap.add_argument(
        "--dry-run", action="store_true", help="Render PNG locally without pushing over BLE"
    )
    ap.add_argument("--battery-mv", type=int, help="Manual battery mV override for --dry-run")
    args = ap.parse_args()

    driver = _load_epd_driver(args.driver_dir)

    if args.snapshot == "-":
        snapshot = json.load(sys.stdin)
    else:
        with open(args.snapshot, encoding="utf-8") as f:
            snapshot = json.load(f)

    async def _run() -> None:
        bat_pct: int | None = None
        bat_mv: int | None = args.battery_mv
        resolved = None

        if bat_mv is not None:
            bat_pct = max(0, min(100, (bat_mv - 2200) // 9))
        elif not args.dry_run:
            print('[ble] Scanning for 7.5" EPD + live battery...')
            info, ble_dev = await driver.find_target_device(
                args.address or None,
                timeout=12.0,
                require_telemetry=True,
            )
            resolved = (info, ble_dev)
            bat_pct, bat_mv = info.battery_pct, info.battery_mv
            if bat_pct is None:
                bat_pct = await driver.read_gatt_battery_pct(ble_dev)
            if bat_pct is not None and bat_mv is not None:
                print(f"[ble] Live battery: {bat_pct}% ({bat_mv} mV)")
            elif bat_pct is not None:
                print(f"[ble] Live battery (GATT 0x2A19): {bat_pct}%")
            else:
                print("[ble] Telemetry unavailable, rendering with '--%'")

        img = render_c2_image(snapshot, bat_pct, bat_mv, zpix_path=args.font)
        if args.rotate:
            img = img.rotate(args.rotate, expand=False)

        bw, red, prev = quantize_to_preview(img, driver)
        if args.out:
            out_dir = os.path.dirname(os.path.abspath(args.out))
            if out_dir:
                os.makedirs(out_dir, exist_ok=True)
            prev.save(args.out)
            print(f"[render] Saved quantized 3-color preview: {args.out}")

        if args.dry_run:
            return

        await driver.push_planes(
            bw,
            red,
            args.address or None,
            args.mode,
            args.fast,
            args.wait,
            resolved=resolved,
        )

    asyncio.run(_run())


if __name__ == "__main__":
    main()

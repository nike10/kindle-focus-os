import io
import os
from typing import Any

from PIL import Image, ImageDraw, ImageFont

KINDLE_PRESETS: dict[str, tuple[int, int, str]] = {
    "basic": (600, 800, "Kindle 10th Gen / Basic 6\" (600x800)"),
    "pw": (758, 1024, "Kindle Paperwhite 1-2 / 2022 Basic (758x1024)"),
    "pw3": (1072, 1448, "Kindle Paperwhite 3-4 / Voyage / Oasis (1072x1448)"),
    "pw5": (1236, 1648, "Kindle Paperwhite 5 / 11th+ Gen (1236x1648)"),
}

# E-Ink Grayscale Palette ("L" mode: 0 = black, 255 = white)
WHITE = 255
BG_SUBTLE = 242
BG_CARD = 250
BORDER_LIGHT = 195
GRAY_MID = 115
GRAY_DARK = 65
BLACK = 0

_REGULAR_CANDIDATES = [
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
]

_BOLD_CANDIDATES = [
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
]

_MONO_CANDIDATES = [
    "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
]


def _find_font_path(candidates: list[str]) -> str | None:
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


_REGULAR_PATH = _find_font_path(_REGULAR_CANDIDATES)
_BOLD_PATH = _find_font_path(_BOLD_CANDIDATES) or _REGULAR_PATH
_MONO_PATH = _find_font_path(_MONO_CANDIDATES) or _REGULAR_PATH


def get_font(size: int, weight: str = "regular") -> ImageFont.FreeTypeFont:
    size = max(9, int(round(size)))
    path = _REGULAR_PATH
    if weight == "bold":
        path = _BOLD_PATH
    elif weight == "mono":
        path = _MONO_PATH
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> int:
    if not text:
        return 0
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0]


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_size: float,
    min_size: float = 11,
    weight: str = "bold",
) -> ImageFont.FreeTypeFont:
    sz = int(round(max_size))
    lo = int(round(min_size))
    while sz > lo:
        f = get_font(sz, weight)
        if text_width(draw, text, f) <= max_width:
            return f
        sz -= 1
    return get_font(lo, weight)


def truncate_text(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int
) -> str:
    if text_width(draw, text, font) <= max_width:
        return text
    ellipsis = "..."
    trimmed = text
    while trimmed and text_width(draw, trimmed + ellipsis, font) > max_width:
        trimmed = trimmed[:-1]
    return (trimmed.rstrip() + ellipsis) if trimmed else ellipsis


def wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int = 3,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if text_width(draw, candidate, font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break
    if len(lines) < max_lines:
        lines.append(current)
    elif len(lines) == max_lines and words:
        # Ensure last line fits cleanly
        lines[-1] = truncate_text(draw, lines[-1], font, max_width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = truncate_text(draw, lines[-1], font, max_width)
    return lines


def draw_rounded_box(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    radius: int = 8,
    fill: int = WHITE,
    outline: int = BLACK,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def draw_progress_bar(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    ratio: float,
    radius: int = 4,
) -> None:
    ratio = max(0.0, min(1.0, ratio))
    draw.rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=BG_SUBTLE, outline=BLACK, width=1)
    fill_w = int(round(w * ratio))
    if fill_w > 2:
        draw.rounded_rectangle((x, y, x + fill_w, y + h), radius=radius, fill=BLACK)


def draw_checkbox(
    draw: ImageDraw.ImageDraw, x: int, y: int, size: int, checked: bool
) -> None:
    if checked:
        draw.rounded_rectangle((x, y, x + size, y + size), radius=3, fill=BLACK, outline=BLACK, width=2)
        # Crisp checkmark in white
        p1 = (x + int(size * 0.22), y + int(size * 0.52))
        p2 = (x + int(size * 0.43), y + int(size * 0.74))
        p3 = (x + int(size * 0.80), y + int(size * 0.26))
        draw.line([p1, p2, p3], fill=WHITE, width=max(2, int(size * 0.14)))
    else:
        draw.rounded_rectangle((x, y, x + size, y + size), radius=3, fill=WHITE, outline=BLACK, width=2)


def _fmt_num(val: float | int) -> str:
    if isinstance(val, int) or float(val).is_integer():
        return f"{int(val):,}"
    return f"{float(val):.1f}"


def _draw_header(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    x: int,
    y: int,
    w: int,
    s: float,
) -> int:
    profile = metrics["profile"]
    title = str(profile.get("title", "KINDLE FOCUS OS")).upper()
    theme = str(profile.get("theme_line", "HEALTH • GOALS • VISION")).upper()

    f_title = get_font(24 * s, "bold")
    f_sub = get_font(12 * s, "bold")
    f_date = get_font(15 * s, "bold")
    f_sync = get_font(11 * s, "regular")

    draw.text((x, y), truncate_text(draw, title, f_title, int(w * 0.58)), font=f_title, fill=BLACK)
    draw.text((x, y + int(28 * s)), truncate_text(draw, theme, f_sub, int(w * 0.58)), font=f_sub, fill=GRAY_DARK)

    date_str = metrics["date_display"]
    dw = text_width(draw, date_str, f_date)
    draw.text((x + w - dw, y + int(2 * s)), date_str, font=f_date, fill=BLACK)

    sync_str = f"SYNCED: {metrics['sync_display']}"
    sw = text_width(draw, sync_str, f_sync)
    draw.text((x + w - sw, y + int(24 * s)), sync_str, font=f_sync, fill=GRAY_DARK)

    line_y = y + int(50 * s)
    draw.line([(x, line_y), (x + w, line_y)], fill=BLACK, width=max(2, int(3 * s)))
    return line_y + int(12 * s)


def _draw_running_card(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    x: int,
    y: int,
    w: int,
    h: int,
    s: float,
) -> None:
    draw_rounded_box(draw, (x, y, x + w, y + h), radius=int(8 * s), fill=WHITE, outline=BLACK, width=max(1, int(2 * s)))
    pad = int(14 * s)
    ix, iy, iw = x + pad, y + pad, w - 2 * pad

    f_label = get_font(12 * s, "bold")
    f_badge = get_font(10 * s, "bold")
    f_hero = get_font(34 * s, "bold")
    f_unit = get_font(15 * s, "bold")
    f_sub = get_font(12 * s, "regular")
    f_sub_b = get_font(12 * s, "bold")

    draw.text((ix, iy), "WEEKLY RUNNING", font=f_label, fill=BLACK)
    badge = "ZEPP + HEALTH"
    bw = text_width(draw, badge, f_badge) + int(10 * s)
    draw.rounded_rectangle(
        (ix + iw - bw, iy - int(2 * s), ix + iw, iy + int(16 * s)),
        radius=int(3 * s),
        fill=BG_SUBTLE,
        outline=BORDER_LIGHT,
        width=1,
    )
    draw.text((ix + iw - bw + int(5 * s), iy + int(1 * s)), badge, font=f_badge, fill=GRAY_DARK)

    run_wk = metrics["run_week_km"]
    run_goal = metrics["run_goal_weekly_km"]
    pct = int(round((run_wk / run_goal) * 100)) if run_goal > 0 else 0

    hero_str = f"{run_wk:.1f}"
    draw.text((ix, iy + int(24 * s)), hero_str, font=f_hero, fill=BLACK)
    hw = text_width(draw, hero_str, f_hero)
    draw.text((ix + hw + int(6 * s), iy + int(42 * s)), f"/ {run_goal:.0f} km", font=f_unit, fill=GRAY_DARK)

    pct_str = f"{pct}%"
    pw = text_width(draw, pct_str, f_unit)
    draw.text((ix + iw - pw, iy + int(42 * s)), pct_str, font=f_unit, fill=BLACK)

    bar_y = iy + int(72 * s)
    draw_progress_bar(draw, ix, bar_y, iw, int(12 * s), (run_wk / run_goal) if run_goal > 0 else 0.0, radius=int(4 * s))

    remaining = max(0.0, run_goal - run_wk)
    rem_str = "Weekly goal reached!" if remaining <= 0 else f"{remaining:.1f} km left to weekly target"
    draw.text((ix, bar_y + int(18 * s)), rem_str, font=f_sub, fill=GRAY_DARK)

    # Sub-metrics divider
    sub_y = y + h - int(48 * s)
    draw.line([(ix, sub_y - int(8 * s)), (ix + iw, sub_y - int(8 * s))], fill=BORDER_LIGHT, width=1)

    col_w = iw // 3
    stats = [
        ("MONTH", f"{metrics['run_month_km']:.1f} km"),
        ("WORKOUTS", f"{metrics['workouts_week']}/{metrics['workout_goal_weekly']} wk"),
        ("SLEEP", f"{metrics['sleep_hours']:.1f} hrs"),
    ]
    for idx, (lbl, val) in enumerate(stats):
        cx = ix + idx * col_w
        draw.text((cx, sub_y), lbl, font=f_badge, fill=GRAY_MID)
        draw.text((cx, sub_y + int(14 * s)), val, font=f_sub_b, fill=BLACK)


def _draw_steps_card(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    x: int,
    y: int,
    w: int,
    h: int,
    s: float,
) -> None:
    draw_rounded_box(draw, (x, y, x + w, y + h), radius=int(8 * s), fill=WHITE, outline=BLACK, width=max(1, int(2 * s)))
    pad = int(14 * s)
    ix, iy, iw = x + pad, y + pad, w - 2 * pad

    f_label = get_font(12 * s, "bold")
    f_badge = get_font(10 * s, "bold")
    f_hero = get_font(30 * s, "bold")
    f_unit = get_font(13 * s, "regular")
    f_pill = get_font(12 * s, "bold")
    f_day = get_font(10 * s, "bold")

    draw.text((ix, iy), "STEPS & 7-DAY TREND", font=f_label, fill=BLACK)
    goal_lbl = f"GOAL {metrics['step_goal_daily']:,}/d"
    gw = text_width(draw, goal_lbl, f_badge)
    draw.text((ix + iw - gw, iy + int(1 * s)), goal_lbl, font=f_badge, fill=GRAY_DARK)

    # Today hero + 2-day total pill
    today_str = f"{metrics['steps_today']:,}"
    draw.text((ix, iy + int(22 * s)), today_str, font=f_hero, fill=BLACK)
    tw = text_width(draw, today_str, f_hero)
    draw.text((ix + tw + int(5 * s), iy + int(37 * s)), "today", font=f_unit, fill=GRAY_DARK)

    two_day_text = f"2-DAY: {metrics['steps_2_days']:,}"
    pill_w = text_width(draw, two_day_text, f_pill) + int(14 * s)
    pill_x = ix + iw - pill_w
    pill_y = iy + int(28 * s)
    draw.rounded_rectangle(
        (pill_x, pill_y, pill_x + pill_w, pill_y + int(24 * s)),
        radius=int(4 * s),
        fill=BLACK,
    )
    draw.text((pill_x + int(7 * s), pill_y + int(4 * s)), two_day_text, font=f_pill, fill=WHITE)

    # 7-day bar chart
    chart_top = iy + int(68 * s)
    chart_bottom = y + h - int(26 * s)
    chart_h = max(int(36 * s), chart_bottom - chart_top)
    days = metrics["last_7_days"]
    goal = max(1, metrics["step_goal_daily"])
    max_val = max(goal * 1.15, max((d["steps"] for d in days), default=goal))

    # Goal reference line (dashed)
    goal_y = chart_bottom - int(round((goal / max_val) * chart_h))
    dash_x = ix
    while dash_x < ix + iw:
        draw.line([(dash_x, goal_y), (min(ix + iw, dash_x + int(5 * s)), goal_y)], fill=GRAY_MID, width=1)
        dash_x += int(9 * s)

    slot_w = iw / 7.0
    bar_w = max(int(12 * s), int(slot_w * 0.58))
    for idx, d_item in enumerate(days):
        bx = int(ix + idx * slot_w + (slot_w - bar_w) / 2)
        val = d_item["steps"]
        bh = max(int(3 * s), int(round((val / max_val) * chart_h))) if val > 0 else int(2 * s)
        by = chart_bottom - bh
        if d_item["is_today"]:
            draw.rectangle((bx, by, bx + bar_w, chart_bottom), fill=BLACK, outline=BLACK, width=1)
        elif val >= goal:
            draw.rectangle((bx, by, bx + bar_w, chart_bottom), fill=GRAY_DARK, outline=BLACK, width=1)
        else:
            draw.rectangle((bx, by, bx + bar_w, chart_bottom), fill=BORDER_LIGHT, outline=GRAY_DARK, width=1)

        lbl = d_item["label"]
        lw = text_width(draw, lbl, f_day)
        draw.text(
            (bx + (bar_w - lw) // 2, chart_bottom + int(4 * s)),
            lbl,
            font=f_day,
            fill=BLACK if d_item["is_today"] else GRAY_DARK,
        )


def _draw_priorities_card(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    x: int,
    y: int,
    w: int,
    h: int,
    s: float,
) -> None:
    draw_rounded_box(draw, (x, y, x + w, y + h), radius=int(8 * s), fill=WHITE, outline=BLACK, width=max(1, int(2 * s)))
    pad = int(14 * s)
    ix, iy, iw = x + pad, y + pad, w - 2 * pad

    f_label = get_font(12 * s, "bold")
    f_badge = get_font(10 * s, "bold")
    f_item = get_font(13 * s, "regular")
    f_item_b = get_font(13 * s, "bold")

    priorities = metrics.get("priorities", [])
    done_cnt = sum(1 for p in priorities if p.get("done"))
    draw.text((ix, iy), "TODAY'S FOCUS", font=f_label, fill=BLACK)
    cnt_lbl = f"{done_cnt}/{len(priorities)} DONE"
    cw = text_width(draw, cnt_lbl, f_badge)
    draw.text((ix + iw - cw, iy + int(1 * s)), cnt_lbl, font=f_badge, fill=GRAY_DARK)

    draw.line([(ix, iy + int(20 * s)), (ix + iw, iy + int(20 * s))], fill=BORDER_LIGHT, width=1)

    cur_y = iy + int(30 * s)
    box_sz = int(15 * s)
    row_step = int(42 * s)
    max_rows = max(1, (h - int(44 * s)) // row_step)

    if not priorities:
        draw.text((ix, cur_y), "Add priorities in /manage on your iPhone.", font=f_item, fill=GRAY_MID)
        return

    for p in priorities[:max_rows]:
        is_done = bool(p.get("done"))
        draw_checkbox(draw, ix, cur_y + int(2 * s), box_sz, is_done)
        tx = ix + box_sz + int(10 * s)
        max_tw = iw - box_sz - int(10 * s)
        font_use = f_item if is_done else f_item_b
        lines = wrap_text(draw, str(p.get("text", "")), font_use, max_tw, max_lines=2)
        for li, line in enumerate(lines):
            ly = cur_y + li * int(16 * s)
            draw.text((tx, ly), line, font=font_use, fill=GRAY_MID if is_done else BLACK)
            if is_done:
                bbox = draw.textbbox((tx, ly), line, font=font_use)
                strike_y = (bbox[1] + bbox[3]) // 2 + 1
                draw.line([(bbox[0], strike_y), (bbox[2], strike_y)], fill=GRAY_MID, width=1)
        cur_y += row_step


def _draw_habits_card(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    x: int,
    y: int,
    w: int,
    h: int,
    s: float,
) -> None:
    draw_rounded_box(draw, (x, y, x + w, y + h), radius=int(8 * s), fill=WHITE, outline=BLACK, width=max(1, int(2 * s)))
    pad = int(14 * s)
    ix, iy, iw = x + pad, y + pad, w - 2 * pad

    f_label = get_font(12 * s, "bold")
    f_badge = get_font(10 * s, "bold")
    f_item = get_font(13 * s, "bold")
    f_streak = get_font(11 * s, "bold")

    habits = metrics.get("habits", [])
    done_cnt = sum(1 for hb in habits if hb.get("done_today"))
    draw.text((ix, iy), "DAILY HABITS", font=f_label, fill=BLACK)
    cnt_lbl = f"{done_cnt}/{len(habits)} TODAY"
    cw = text_width(draw, cnt_lbl, f_badge)
    draw.text((ix + iw - cw, iy + int(1 * s)), cnt_lbl, font=f_badge, fill=GRAY_DARK)

    draw.line([(ix, iy + int(20 * s)), (ix + iw, iy + int(20 * s))], fill=BORDER_LIGHT, width=1)

    cur_y = iy + int(30 * s)
    box_sz = int(15 * s)
    row_step = int(34 * s)
    max_rows = max(1, (h - int(44 * s)) // row_step)

    for hb in habits[:max_rows]:
        is_done = bool(hb.get("done_today"))
        draw_checkbox(draw, ix, cur_y + int(1 * s), box_sz, is_done)

        streak_txt = f"{hb.get('streak', 0)}d"
        sw = text_width(draw, streak_txt, f_streak) + int(12 * s)
        sx = ix + iw - sw
        draw.rounded_rectangle(
            (sx, cur_y, sx + sw, cur_y + int(18 * s)),
            radius=int(3 * s),
            fill=BLACK if hb.get("streak", 0) > 0 else BG_SUBTLE,
            outline=BLACK if hb.get("streak", 0) > 0 else BORDER_LIGHT,
            width=1,
        )
        draw.text(
            (sx + int(6 * s), cur_y + int(2 * s)),
            streak_txt,
            font=f_streak,
            fill=WHITE if hb.get("streak", 0) > 0 else GRAY_DARK,
        )

        tx = ix + box_sz + int(10 * s)
        max_tw = sx - tx - int(8 * s)
        name = truncate_text(draw, str(hb.get("name", "")), f_item, max_tw)
        draw.text((tx, cur_y + int(1 * s)), name, font=f_item, fill=BLACK)
        cur_y += row_step


def _draw_goals_band(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    x: int,
    y: int,
    w: int,
    h: int,
    s: float,
) -> None:
    f_sec = get_font(12 * s, "bold")
    draw.text((x, y), "GOAL BOARD", font=f_sec, fill=BLACK)

    goals = metrics.get("goals", [])[:4]
    top_y = y + int(20 * s)
    avail_h = h - int(20 * s)
    gap = int(10 * s)

    cols = 2
    rows = 2 if len(goals) > 2 else 1
    card_w = (w - gap) // cols
    card_h = (avail_h - gap * (rows - 1)) // rows

    f_title = get_font(13 * s, "bold")
    f_val = get_font(12 * s, "regular")
    f_pct = get_font(13 * s, "bold")

    for idx, g in enumerate(goals):
        r = idx // cols
        c = idx % cols
        gx = x + c * (card_w + gap)
        gy = top_y + r * (card_h + gap)
        draw_rounded_box(draw, (gx, gy, gx + card_w, gy + card_h), radius=int(7 * s), fill=WHITE, outline=BLACK, width=max(1, int(2 * s)))

        pad = int(12 * s)
        ix, iy, iw = gx + pad, gy + int(10 * s), card_w - 2 * pad
        pct_str = f"{g['pct']}%"
        pw = text_width(draw, pct_str, f_pct)
        title = truncate_text(draw, str(g["title"]), f_title, iw - pw - int(6 * s))
        draw.text((ix, iy), title, font=f_title, fill=BLACK)
        draw.text((ix + iw - pw, iy), pct_str, font=f_pct, fill=BLACK)

        val_str = f"{_fmt_num(g['current'])} / {_fmt_num(g['target'])} {g['unit']}".strip()
        draw.text((ix, iy + int(20 * s)), truncate_text(draw, val_str, f_val, iw), font=f_val, fill=GRAY_DARK)

        bar_y = gy + card_h - int(20 * s)
        draw_progress_bar(draw, ix, bar_y, iw, int(9 * s), g["pct"] / 100.0, radius=int(3 * s))


def _draw_vision_band(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    x: int,
    y: int,
    w: int,
    h: int,
    s: float,
) -> None:
    vision = metrics.get("vision", {})
    pillars = vision.get("pillars", [])[:3]
    quote = vision.get("quote", {})

    f_sec = get_font(12 * s, "bold")
    draw.text((x, y), "VISION BOARD", font=f_sec, fill=BLACK)

    top_y = y + int(20 * s)
    quote_h = int(42 * s)
    cards_h = max(int(60 * s), h - int(20 * s) - quote_h - int(10 * s))
    gap = int(10 * s)

    if pillars:
        n = len(pillars)
        card_w = (w - gap * (n - 1)) // n
        f_cat = get_font(10 * s, "bold")
        f_stmt = get_font(12 * s, "regular")
        for idx, pil in enumerate(pillars):
            px = x + idx * (card_w + gap)
            draw_rounded_box(
                draw,
                (px, top_y, px + card_w, top_y + cards_h),
                radius=int(7 * s),
                fill=BG_CARD,
                outline=BLACK,
                width=1,
            )
            pad = int(10 * s)
            cat = str(pil.get("category", "VISION")).upper()
            cw = text_width(draw, cat, f_cat) + int(10 * s)
            draw.rounded_rectangle(
                (px + pad, top_y + pad, px + pad + cw, top_y + pad + int(16 * s)),
                radius=int(3 * s),
                fill=BLACK,
            )
            draw.text((px + pad + int(5 * s), top_y + pad + int(2 * s)), cat, font=f_cat, fill=WHITE)

            stmt_lines = wrap_text(draw, str(pil.get("statement", "")), f_stmt, card_w - 2 * pad, max_lines=3)
            for li, line in enumerate(stmt_lines):
                draw.text((px + pad, top_y + pad + int(23 * s) + li * int(15 * s)), line, font=f_stmt, fill=BLACK)

    # Bottom Quote Strip
    qy = y + h - quote_h
    draw_rounded_box(draw, (x, qy, x + w, qy + quote_h), radius=int(6 * s), fill=BG_SUBTLE, outline=BORDER_LIGHT, width=1)
    q_text = str(quote.get("text", "")).strip()
    q_author = str(quote.get("author", "")).strip()
    full_q = f'"{q_text}"' + (f"  — {q_author}" if q_author else "")
    f_quote = get_font(12 * s, "bold")
    q_lines = wrap_text(draw, full_q, f_quote, w - int(24 * s), max_lines=2)
    for li, line in enumerate(q_lines):
        draw.text((x + int(12 * s), qy + int(7 * s) + li * int(15 * s)), line, font=f_quote, fill=BLACK)


def _render_glance_landscape(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    w: int,
    h: int,
) -> None:
    """Pure white/black E-Ink dashboard: Steps (Today+Week), Weather/Battery, 4 Activity Tiles (Today big + Week), Month Summary + Goals."""
    s = h / 600.0
    pad = int(10 * s)
    gap = int(9 * s)
    cw = w - 2 * pad
    box_w = max(2, int(3 * s))

    # ==========================================================
    # ROW 1: LEFT = STEPS (TODAY & WEEK) | RIGHT = DATE, WEATHER & BATTERY
    # ==========================================================
    r1_h = int(164 * s)
    r1_lw = int(cw * 0.585)
    r1_rw = cw - r1_lw - gap
    r1_rx = pad + r1_lw + gap

    # Top-Left: Steps Today & Week
    draw_rounded_box(draw, (pad, pad, pad + r1_lw, pad + r1_h), radius=int(12 * s), fill=WHITE, outline=BLACK, width=box_w)
    f_sec = get_font(16 * s, "bold")
    f_sync = get_font(13 * s, "bold")
    draw.text((pad + int(14 * s), pad + int(10 * s)), "STEPS", font=f_sec, fill=BLACK)
    s_sync = f"SYNC {metrics['sync_short']}"
    draw.text((pad + r1_lw - int(14 * s) - text_width(draw, s_sync, f_sync), pad + int(11 * s)), s_sync, font=f_sync, fill=BLACK)

    steps = metrics["steps_today"]
    goal = max(1, metrics["step_goal_daily"])
    pct = int(round((steps / goal) * 100))

    st_s = f"{steps:,}"
    left_col_w = int(r1_lw * 0.50)
    f_st = _fit_font(draw, st_s, left_col_w - int(16 * s), 60 * s, 32 * s, "bold")
    draw.text((pad + int(14 * s), pad + int(30 * s)), st_s, font=f_st, fill=BLACK)
    today_sub = f"TODAY · {pct}% of {goal:,}"
    f_tsub = _fit_font(draw, today_sub, left_col_w - int(10 * s), 15 * s, 11 * s, "bold")
    draw.text((pad + int(14 * s), pad + int(94 * s)), today_sub, font=f_tsub, fill=BLACK)

    vx_s = pad + int(r1_lw * 0.54)
    draw.line([(vx_s, pad + int(34 * s)), (vx_s, pad + int(110 * s))], fill=BLACK, width=max(1, int(2 * s)))
    draw.text((vx_s + int(14 * s), pad + int(32 * s)), "THIS WEEK", font=get_font(14 * s, "bold"), fill=BLACK)
    wk_st = f"{metrics['steps_week']:,}"
    f_wkst = _fit_font(draw, wk_st, pad + r1_lw - vx_s - int(28 * s), 44 * s, 24 * s, "bold")
    draw.text((vx_s + int(14 * s), pad + int(52 * s)), wk_st, font=f_wkst, fill=BLACK)

    draw_progress_bar(draw, pad + int(14 * s), pad + r1_h - int(29 * s), r1_lw - int(28 * s), int(16 * s), steps / goal, radius=int(4 * s))

    # Top-Right: White Weather + Date + Battery Card
    draw_rounded_box(draw, (r1_rx, pad, r1_rx + r1_rw, pad + r1_h), radius=int(12 * s), fill=WHITE, outline=BLACK, width=box_w)
    intel = metrics.get("intel") or {}
    temp_c = intel.get("temp_c")
    t_str = f"{temp_c}°C" if temp_c is not None else "--°C"
    w_desc = str(intel.get("weather_desc") or "Clear").strip()
    city_lbl = str(metrics["profile"].get("weather_city") or "").strip()

    rx_in = r1_rx + int(14 * s)
    rx_end = r1_rx + r1_rw - int(14 * s)
    c_in = rx_end - rx_in

    f_date = _fit_font(draw, metrics["date_short"], int(c_in * 0.58), 25 * s, 16 * s, "bold")
    f_temp = _fit_font(draw, t_str, int(c_in * 0.40), 46 * s, 26 * s, "bold")
    draw.text((rx_in, pad + int(11 * s)), metrics["date_short"], font=f_date, fill=BLACK)
    draw.text((rx_end - text_width(draw, t_str, f_temp), pad + int(6 * s)), t_str, font=f_temp, fill=BLACK)

    upd_s = f"UPD {metrics['time_display']}"
    nxt_s = f"NEXT {metrics.get('next_refresh_display', '')}"
    f_tm = _fit_font(draw, nxt_s, int(c_in * 0.52), 16 * s, 11 * s, "bold")
    draw.text((rx_in, pad + int(48 * s)), upd_s, font=f_tm, fill=BLACK)
    draw.text((rx_in, pad + int(71 * s)), nxt_s, font=f_tm, fill=BLACK)

    f_wd = _fit_font(draw, w_desc, int(c_in * 0.44), 16 * s, 11 * s, "bold")
    draw.text((rx_end - text_width(draw, w_desc, f_wd), pad + int(54 * s)), w_desc, font=f_wd, fill=BLACK)
    if city_lbl:
        f_city = _fit_font(draw, city_lbl, int(c_in * 0.46), 13 * s, 10 * s, "bold")
        c_trim = truncate_text(draw, city_lbl, f_city, int(c_in * 0.46))
        draw.text((rx_end - text_width(draw, c_trim, f_city), pad + int(75 * s)), c_trim, font=f_city, fill=BLACK)

    div_r1 = pad + int(102 * s)
    draw.line([(rx_in, div_r1), (rx_end, div_r1)], fill=BLACK, width=max(1, int(2 * s)))

    # Battery row (pure black on white, bold border when <= 15%)
    bat = metrics.get("kindle_battery") or {}
    bat_pct = bat.get("pct")
    bat_lbl = str(bat.get("label") or "BAT --")
    bat_y = div_r1 + int(8 * s)
    draw.text((rx_in, bat_y), "KINDLE BAT", font=get_font(13 * s, "bold"), fill=BLACK)

    f_bat = _fit_font(draw, bat_lbl, int(c_in * 0.50), 14 * s, 11 * s, "bold")
    bw_txt = text_width(draw, bat_lbl, f_bat)
    icon_w, icon_h = int(19 * s), int(11 * s)
    tip_w = max(2, int(2 * s))
    b_x = rx_end - (icon_w + tip_w + int(6 * s) + bw_txt)
    b_y = bat_y + int(2 * s)
    draw.rounded_rectangle((b_x, b_y, b_x + icon_w, b_y + icon_h), radius=max(1, int(2 * s)), outline=BLACK, width=max(1, int(2 * s)))
    draw.rectangle((b_x + icon_w, b_y + int(3 * s), b_x + icon_w + tip_w, b_y + icon_h - int(3 * s)), fill=BLACK)
    if bat_pct is not None and bat_pct > 0:
        fw = max(2, int(round((icon_w - int(4 * s)) * (bat_pct / 100.0))))
        draw.rectangle((b_x + int(2 * s), b_y + int(2 * s), b_x + int(2 * s) + fw, b_y + icon_h - int(2 * s)), fill=BLACK)
    draw.text((b_x + icon_w + tip_w + int(6 * s), bat_y - int(1 * s)), bat_lbl, font=f_bat, fill=BLACK)

    sync_line = f"HEALTH SYNC: {metrics['sync_display']}"
    f_sl = _fit_font(draw, sync_line, c_in, 13 * s, 10 * s, "bold")
    draw.text((rx_in, div_r1 + int(32 * s)), truncate_text(draw, sync_line, f_sl, c_in), font=f_sl, fill=BLACK)

    # ==========================================================
    # ROW 2: 4 MAIN ACTIVITY TILES (TODAY BIG ON TOP, THIS WEEK BELOW)
    # ==========================================================
    r2_y = pad + r1_h + gap
    r2_h = int(192 * s)
    tile_w = (cw - 3 * gap) // 4
    tiles = [
        ("WALKING", f"{metrics['walk_today_km']:.1f}", "km today", f"{metrics['walk_week_km']:.1f} km"),
        ("RUNNING", f"{metrics['run_today_km']:.1f}", "km today", f"{metrics['run_week_km']:.1f} km"),
        ("CYCLING", f"{metrics['cycle_today_km']:.1f}", "km today", f"{metrics['cycle_week_km']:.1f} km"),
        ("WORKOUTS", f"{metrics['workouts_today']}", "today", f"{metrics['workouts_week']}"),
    ]
    for idx, (tlbl, tod_big, tod_sub, wk_val) in enumerate(tiles):
        tx = pad + idx * (tile_w + gap)
        draw_rounded_box(draw, (tx, r2_y, tx + tile_w, r2_y + r2_h), radius=int(12 * s), fill=WHITE, outline=BLACK, width=box_w)
        draw.text((tx + int(14 * s), r2_y + int(10 * s)), tlbl, font=f_sec, fill=BLACK)
        draw.line([(tx + int(14 * s), r2_y + int(32 * s)), (tx + tile_w - int(14 * s), r2_y + int(32 * s))], fill=BLACK, width=max(1, int(2 * s)))

        fb = _fit_font(draw, tod_big, tile_w - int(28 * s), 56 * s, 34 * s, "bold")
        draw.text((tx + int(14 * s), r2_y + int(38 * s)), tod_big, font=fb, fill=BLACK)
        draw.text((tx + int(14 * s), r2_y + int(98 * s)), tod_sub, font=get_font(15 * s, "bold"), fill=BLACK)

        div_t = r2_y + int(126 * s)
        draw.line([(tx + int(14 * s), div_t), (tx + tile_w - int(14 * s), div_t)], fill=BLACK, width=1)
        draw.text((tx + int(14 * s), div_t + int(8 * s)), "THIS WEEK", font=get_font(13 * s, "bold"), fill=BLACK)
        f_wv = _fit_font(draw, wk_val, tile_w - int(28 * s), 23 * s, 15 * s, "bold")
        draw.text((tx + int(14 * s), div_t + int(27 * s)), wk_val, font=f_wv, fill=BLACK)

    # ==========================================================
    # ROW 3: UNIFIED BOX -> THIS MONTH SUMMARY + GOALS
    # ==========================================================
    r3_y = r2_y + r2_h + gap
    r3_h = h - r3_y - pad
    draw_rounded_box(draw, (pad, r3_y, pad + cw, r3_y + r3_h), radius=int(12 * s), fill=WHITE, outline=BLACK, width=box_w)

    mid_x = pad + int(cw * 0.455)
    draw.line([(mid_x, r3_y + int(14 * s)), (mid_x, r3_y + r3_h - int(14 * s))], fill=BLACK, width=max(1, int(2 * s)))

    mx = pad + int(16 * s)
    mw = mid_x - mx - int(16 * s)
    draw.text((mx, r3_y + int(11 * s)), "THIS MONTH SUMMARY", font=f_sec, fill=BLACK)
    draw.line([(mx, r3_y + int(33 * s)), (mx + mw, r3_y + int(33 * s))], fill=BLACK, width=max(1, int(2 * s)))

    mo_rows = [
        ("Steps", f"{metrics['steps_month']:,}"),
        ("Walking", f"{metrics['walk_month_km']:.1f} km"),
        ("Running", f"{metrics['run_month_km']:.1f} km"),
        ("Cycling", f"{metrics['cycle_month_km']:.1f} km"),
        ("Workouts", f"{metrics['workouts_month']}"),
    ]
    ry0 = r3_y + int(42 * s)
    rstep = int((r3_h - int(50 * s)) / 5)
    f_ml = get_font(18 * s, "bold")
    for idx, (ml, mv) in enumerate(mo_rows):
        ry = ry0 + idx * rstep
        draw.text((mx, ry + int(2 * s)), ml, font=f_ml, fill=BLACK)
        fm = _fit_font(draw, mv, mw - int(120 * s), 21 * s, 14 * s, "bold")
        draw.text((mx + mw - text_width(draw, mv, fm), ry), mv, font=fm, fill=BLACK)
        if idx < 4:
            draw.line([(mx, ry + rstep - int(4 * s)), (mx + mw, ry + rstep - int(4 * s))], fill=GRAY_MID, width=1)

    gx = mid_x + int(18 * s)
    gw = pad + cw - gx - int(16 * s)
    draw.text((gx, r3_y + int(11 * s)), "GOALS", font=f_sec, fill=BLACK)
    draw.line([(gx, r3_y + int(33 * s)), (gx + gw, r3_y + int(33 * s))], fill=BLACK, width=max(1, int(2 * s)))

    gy = r3_y + int(44 * s)
    gstep = int((r3_h - int(52 * s)) / 3)
    for g in metrics.get("goals", [])[:3]:
        vl = f"{_fmt_num(g['current'])}/{_fmt_num(g['target'])} {g['unit']} ({g['pct']}%)".strip()
        fv = _fit_font(draw, vl, int(gw * 0.56), 15 * s, 11 * s, "bold")
        vw = text_width(draw, vl, fv)
        ft = _fit_font(draw, str(g["title"]), gw - vw - int(8 * s), 16 * s, 12 * s, "bold")
        draw.text((gx, gy), truncate_text(draw, str(g["title"]), ft, gw - vw - int(8 * s)), font=ft, fill=BLACK)
        draw.text((gx + gw - vw, gy + int(1 * s)), vl, font=fv, fill=BLACK)
        draw_progress_bar(draw, gx, gy + int(22 * s), gw, int(14 * s), g["pct"] / 100.0, radius=int(4 * s))
        gy += gstep


def _render_glance_portrait(
    draw: ImageDraw.ImageDraw,
    metrics: dict[str, Any],
    w: int,
    h: int,
) -> None:
    """High-contrast, large-font portrait table view."""
    s = w / 600.0
    margin = int(18 * s)
    cw = w - 2 * margin
    gap = int(12 * s)

    f_hdr = get_font(20 * s, "bold")
    f_sync = get_font(13 * s, "bold")
    draw.text((margin, int(14 * s)), metrics["date_short"], font=f_hdr, fill=BLACK)
    sync_txt = f"SYNCED {metrics['sync_short']}"
    sw = text_width(draw, sync_txt, f_sync)
    draw.text((margin + cw - sw, int(19 * s)), sync_txt, font=f_sync, fill=GRAY_DARK)
    rule_y = int(46 * s)
    draw.line([(margin, rule_y), (margin + cw, rule_y)], fill=BLACK, width=max(2, int(3 * s)))

    cur_y = rule_y + int(12 * s)
    rem_h = h - cur_y - int(16 * s)
    hero_h = int(rem_h * 0.28)
    focus_h = int(rem_h * 0.36)
    vis_h = rem_h - hero_h - focus_h - 2 * gap
    half_w = (cw - gap) // 2
    pad = int(14 * s)

    # Top row: Run + 2-Day Steps
    f_sec = get_font(14 * s, "bold")
    f_hero = get_font(44 * s, "bold")
    f_sub = get_font(14 * s, "bold")

    draw_rounded_box(draw, (margin, cur_y, margin + half_w, cur_y + hero_h), radius=int(10 * s), fill=WHITE, outline=BLACK, width=2)
    ix, iy, iw = margin + pad, cur_y + int(12 * s), half_w - 2 * pad
    run_wk = metrics["run_week_km"]
    run_goal = metrics["run_goal_weekly_km"]
    draw.text((ix, iy), "WEEKLY RUN", font=f_sec, fill=BLACK)
    draw.text((ix, iy + int(28 * s)), f"{run_wk:.1f} km", font=f_hero, fill=BLACK)
    draw_progress_bar(draw, ix, iy + int(86 * s), iw, int(16 * s), (run_wk / run_goal) if run_goal > 0 else 0.0)
    draw.text((ix, cur_y + hero_h - int(30 * s)), f"Goal: {run_goal:.0f} km • Month {metrics['run_month_km']:.1f}", font=f_sub, fill=GRAY_DARK)

    rx = margin + half_w + gap
    rw = cw - half_w - gap
    draw_rounded_box(draw, (rx, cur_y, rx + rw, cur_y + hero_h), radius=int(10 * s), fill=WHITE, outline=BLACK, width=2)
    sx, sw_in = rx + pad, rw - 2 * pad
    draw.text((sx, iy), "2-DAY STEPS", font=f_sec, fill=BLACK)
    draw.text((sx, iy + int(28 * s)), f"{metrics['steps_2_days']:,}", font=f_hero, fill=BLACK)
    draw_progress_bar(draw, sx, iy + int(86 * s), sw_in, int(16 * s), metrics["steps_today"] / max(1, metrics["step_goal_daily"]))
    draw.text((sx, cur_y + hero_h - int(30 * s)), f"Today: {metrics['steps_today']:,} • Goal {metrics['step_goal_daily']:,}/d", font=f_sub, fill=GRAY_DARK)

    # Middle: Today's Focus
    cur_y += hero_h + gap
    draw_rounded_box(draw, (margin, cur_y, margin + cw, cur_y + focus_h), radius=int(10 * s), fill=WHITE, outline=BLACK, width=2)
    fx, fy, fw = margin + pad, cur_y + int(12 * s), cw - 2 * pad
    draw.text((fx, fy), "TODAY'S FOCUS", font=f_sec, fill=BLACK)
    f_task = get_font(18 * s, "bold")
    ty = fy + int(34 * s)
    for p in metrics.get("priorities", [])[:4]:
        done = bool(p.get("done"))
        draw_checkbox(draw, fx, ty + int(2 * s), int(20 * s), done)
        line = truncate_text(draw, str(p.get("text", "")), f_task, fw - int(32 * s))
        draw.text((fx + int(32 * s), ty), line, font=f_task, fill=GRAY_MID if done else BLACK)
        ty += int(42 * s)

    # Bottom: Vision + Top Goal
    cur_y += focus_h + gap
    draw_rounded_box(draw, (margin, cur_y, margin + cw, cur_y + vis_h), radius=int(10 * s), fill=WHITE, outline=BLACK, width=2)
    vx, vy, vw = margin + pad, cur_y + int(12 * s), cw - 2 * pad
    draw.text((vx, vy), "NORTH STAR & GOALS", font=f_sec, fill=BLACK)
    pillars = metrics.get("vision", {}).get("pillars", [])
    stmt = pillars[0].get("statement", "") if pillars else ""
    f_vis = get_font(17 * s, "bold")
    for li, line in enumerate(wrap_text(draw, stmt, f_vis, vw, max_lines=2)):
        draw.text((vx, vy + int(28 * s) + li * int(22 * s)), line, font=f_vis, fill=BLACK)
    goals = metrics.get("goals", [])
    if goals:
        g = goals[-1]
        gy = cur_y + vis_h - int(48 * s)
        draw.text((vx, gy), f"{g['title']}: {_fmt_num(g['current'])}/{_fmt_num(g['target'])} {g['unit']} ({g['pct']}%)", font=f_sub, fill=BLACK)
        draw_progress_bar(draw, vx, gy + int(22 * s), vw, int(12 * s), g["pct"] / 100.0)


def render_dashboard_png(
    metrics: dict[str, Any],
    preset: str = "basic",
    landscape: bool = True,
    density: str = "glance",
    rotate: int = 0,
) -> bytes:
    """Render an E-Ink optimized 8-bit grayscale PNG for the target Kindle screen."""
    w, h, _ = KINDLE_PRESETS.get(preset, KINDLE_PRESETS["basic"])
    if landscape:
        w, h = h, w

    img = Image.new("L", (w, h), WHITE)
    draw = ImageDraw.Draw(img)

    if density == "glance":
        if landscape:
            _render_glance_landscape(draw, metrics, w, h)
        else:
            _render_glance_portrait(draw, metrics, w, h)
    elif not landscape:
        s = w / 758.0
        margin = int(20 * s)
        cw = w - 2 * margin
        gap = int(12 * s)

        cur_y = _draw_header(draw, metrics, margin, int(16 * s), cw, s)
        rem_h = h - cur_y - int(16 * s)

        health_h = int(rem_h * 0.27)
        exec_h = int(rem_h * 0.28)
        goals_h = int(rem_h * 0.22)
        vision_h = rem_h - health_h - exec_h - goals_h - 3 * gap

        half_w = (cw - gap) // 2
        _draw_running_card(draw, metrics, margin, cur_y, half_w, health_h, s)
        _draw_steps_card(draw, metrics, margin + half_w + gap, cur_y, cw - half_w - gap, health_h, s)
        cur_y += health_h + gap

        _draw_priorities_card(draw, metrics, margin, cur_y, half_w, exec_h, s)
        _draw_habits_card(draw, metrics, margin + half_w + gap, cur_y, cw - half_w - gap, exec_h, s)
        cur_y += exec_h + gap

        _draw_goals_band(draw, metrics, margin, cur_y, cw, goals_h, s)
        cur_y += goals_h + gap

        _draw_vision_band(draw, metrics, margin, cur_y, cw, vision_h, s)
    else:
        s = h / 758.0
        margin = int(18 * s)
        cw = w - 2 * margin
        gap = int(12 * s)

        cur_y = _draw_header(draw, metrics, margin, int(14 * s), cw, s)
        rem_h = h - cur_y - int(14 * s)

        left_w = int(cw * 0.48)
        right_w = cw - left_w - gap
        rx = margin + left_w + gap

        # Left column: Running + Steps + Goals
        run_h = int(rem_h * 0.31)
        steps_h = int(rem_h * 0.33)
        goals_h = rem_h - run_h - steps_h - 2 * gap
        _draw_running_card(draw, metrics, margin, cur_y, left_w, run_h, s)
        _draw_steps_card(draw, metrics, margin, cur_y + run_h + gap, left_w, steps_h, s)
        _draw_goals_band(draw, metrics, margin, cur_y + run_h + gap + steps_h + gap, left_w, goals_h, s)

        # Right column: Priorities + Habits + Vision
        prio_h = int(rem_h * 0.31)
        hab_h = int(rem_h * 0.31)
        vis_h = rem_h - prio_h - hab_h - 2 * gap
        _draw_priorities_card(draw, metrics, rx, cur_y, right_w, prio_h, s)
        _draw_habits_card(draw, metrics, rx, cur_y + prio_h + gap, right_w, hab_h, s)
        _draw_vision_band(draw, metrics, rx, cur_y + prio_h + gap + hab_h + gap, right_w, vis_h, s)

    if rotate in (90, 180, 270):
        img = img.rotate(rotate, expand=True)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()

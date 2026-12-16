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
    """High-contrast 3 main blocks + 1 small Temperature/Date/Time block (800x600)."""
    s = h / 600.0
    margin = int(14 * s)
    cw = w - 2 * margin
    ch = h - 2 * margin
    gap = int(12 * s)

    left_w = int(cw * 0.46)
    right_w = cw - left_w - gap
    rx = margin + left_w + gap

    # Left column: Today's Activity (46%) + Goal & Vision (54%)
    l_top_h = int(ch * 0.46)
    l_bot_h = ch - l_top_h - gap
    l_bot_y = margin + l_top_h + gap

    # Right column: Week & Month Activity (63%) + Small Temp/Date/Time block (37%)
    r_top_h = int(ch * 0.63)
    r_bot_h = ch - r_top_h - gap
    r_bot_y = margin + r_top_h + gap

    pad = int(14 * s)

    f_sec = get_font(16 * s, "bold")
    f_badge = get_font(13 * s, "bold")

    # ==========================================================
    # BLOCK 1 (TOP-LEFT): TODAY'S ACTIVITY
    # ==========================================================
    draw_rounded_box(draw, (margin, margin, margin + left_w, margin + l_top_h), radius=int(10 * s), fill=WHITE, outline=BLACK, width=max(2, int(2 * s)))
    lx, ly, lw_in = margin + pad, margin + int(11 * s), left_w - 2 * pad

    draw.text((lx, ly), "TODAY'S ACTIVITY", font=f_sec, fill=BLACK)
    sync_lbl = f"SYNC {metrics['sync_short']}"
    sw = text_width(draw, sync_lbl, f_badge)
    draw.text((lx + lw_in - sw, ly + int(2 * s)), sync_lbl, font=f_badge, fill=GRAY_DARK)

    f_hero = get_font(58 * s, "bold")
    f_unit = get_font(19 * s, "bold")
    steps_today = metrics["steps_today"]
    step_goal = max(1, metrics["step_goal_daily"])
    step_pct = int(round((steps_today / step_goal) * 100))

    st_str = f"{steps_today:,}"
    st_y = ly + int(26 * s)
    draw.text((lx, st_y), st_str, font=f_hero, fill=BLACK)
    stw = text_width(draw, st_str, f_hero)
    draw.text((lx + stw + int(6 * s), st_y + int(28 * s)), f"steps ({step_pct}%)", font=f_unit, fill=GRAY_DARK)

    bar_y = st_y + int(70 * s)
    draw_progress_bar(draw, lx, bar_y, lw_in, int(17 * s), steps_today / step_goal, radius=int(5 * s))

    # Divider + 4 clean today metrics (Walk, Run, Cycle, Workout — no Sleep)
    div_y1 = margin + l_top_h - int(66 * s)
    draw.line([(lx, div_y1), (lx + lw_in, div_y1)], fill=BORDER_LIGHT, width=1)

    f_lbl_sm = get_font(12 * s, "bold")
    today_cols = [
        ("WALK", f"{metrics['walk_today_km']:.1f}km"),
        ("RUN", f"{metrics['run_today_km']:.1f}km"),
        ("CYCLE", f"{metrics['cycle_today_km']:.1f}km"),
        ("WORKOUT", f"{metrics['workouts_today']}"),
    ]
    cw_4 = lw_in // 4
    stat_y = div_y1 + int(9 * s)
    for idx, (lbl, val) in enumerate(today_cols):
        cx = lx + idx * cw_4
        draw.text((cx, stat_y), lbl, font=f_lbl_sm, fill=GRAY_MID)
        f_val_col = _fit_font(draw, val, cw_4 - int(4 * s), 19 * s, 12 * s, "bold")
        draw.text((cx, stat_y + int(17 * s)), val, font=f_val_col, fill=BLACK)

    # ==========================================================
    # BLOCK 2 (TOP-RIGHT): THIS WEEK / MONTH ACTIVITY (5 ROWS)
    # ==========================================================
    draw_rounded_box(draw, (rx, margin, rx + right_w, margin + r_top_h), radius=int(10 * s), fill=WHITE, outline=BLACK, width=max(2, int(2 * s)))
    wx, wy, rw_in = rx + pad, margin + int(11 * s), right_w - 2 * pad

    draw.text((wx, wy), "WEEK & MONTH ACTIVITY", font=f_sec, fill=BLACK)

    col_wk_x = wx + int(rw_in * 0.38)
    col_mo_x = wx + int(rw_in * 0.69)
    col_wk_w = col_mo_x - col_wk_x - int(8 * s)
    col_mo_w = wx + rw_in - col_mo_x

    hdr_y = wy + int(27 * s)
    draw.text((wx, hdr_y), "METRIC", font=f_lbl_sm, fill=GRAY_MID)
    draw.text((col_wk_x, hdr_y), "THIS WEEK", font=f_lbl_sm, fill=BLACK)
    draw.text((col_mo_x, hdr_y), "THIS MONTH", font=f_lbl_sm, fill=BLACK)
    draw.line([(wx, hdr_y + int(17 * s)), (wx + rw_in, hdr_y + int(17 * s))], fill=BLACK, width=2)

    f_row_lbl = get_font(18 * s, "bold")
    activity_rows = [
        ("Steps", f"{metrics['steps_week']:,}", f"{metrics['steps_month']:,}"),
        ("Walking", f"{metrics['walk_week_km']:.1f} km", f"{metrics['walk_month_km']:.1f} km"),
        ("Running", f"{metrics['run_week_km']:.1f} km", f"{metrics['run_month_km']:.1f} km"),
        ("Cycling", f"{metrics['cycle_week_km']:.1f} km", f"{metrics['cycle_month_km']:.1f} km"),
        ("Workouts", f"{metrics['workouts_week']}", f"{metrics['workouts_month']}"),
    ]
    row_top = hdr_y + int(23 * s)
    row_step = int((margin + r_top_h - row_top - int(8 * s)) / 5)
    for idx, (m_lbl, wk_val, mo_val) in enumerate(activity_rows):
        ry = row_top + idx * row_step
        draw.text((wx, ry + int(5 * s)), m_lbl, font=f_row_lbl, fill=GRAY_DARK)
        f_wk = _fit_font(draw, wk_val, col_wk_w, 23 * s, 14 * s, "bold")
        f_mo = _fit_font(draw, mo_val, col_mo_w, 23 * s, 14 * s, "bold")
        draw.text((col_wk_x, ry), wk_val, font=f_wk, fill=BLACK)
        draw.text((col_mo_x, ry), mo_val, font=f_mo, fill=BLACK)
        if idx < 4:
            sep_y = ry + row_step - int(6 * s)
            draw.line([(wx, sep_y), (wx + rw_in, sep_y)], fill=BORDER_LIGHT, width=1)

    # ==========================================================
    # BLOCK 3 (BOTTOM-LEFT): GOAL & VISION
    # ==========================================================
    draw_rounded_box(draw, (margin, l_bot_y, margin + left_w, l_bot_y + l_bot_h), radius=int(10 * s), fill=WHITE, outline=BLACK, width=max(2, int(2 * s)))
    vx, vy = margin + pad, l_bot_y + int(11 * s)

    vision = metrics.get("vision", {})
    pillars = vision.get("pillars", [])
    lead = pillars[0] if pillars else {"category": "VISION", "statement": "Stay consistent every day."}
    cat = str(lead.get("category", "VISION")).upper()

    draw.text((vx, vy), "GOAL & VISION", font=f_sec, fill=BLACK)
    f_pill = get_font(12 * s, "bold")
    cw_p = text_width(draw, cat, f_pill) + int(12 * s)
    draw.rounded_rectangle((vx + lw_in - cw_p, vy - int(2 * s), vx + lw_in, vy + int(18 * s)), radius=int(4 * s), fill=BLACK)
    draw.text((vx + lw_in - cw_p + int(6 * s), vy + int(1 * s)), cat, font=f_pill, fill=WHITE)

    f_vis = get_font(17 * s, "bold")
    v_lines = wrap_text(draw, str(lead.get("statement", "")), f_vis, lw_in, max_lines=2)
    vy_text = vy + int(24 * s)
    for li, line in enumerate(v_lines):
        draw.text((vx, vy_text + li * int(21 * s)), line, font=f_vis, fill=BLACK)

    div_y2 = vy_text + int(47 * s)
    draw.line([(vx, div_y2), (vx + lw_in, div_y2)], fill=BORDER_LIGHT, width=1)

    f_gtitle = get_font(15 * s, "bold")
    gy = div_y2 + int(9 * s)
    for g in metrics.get("goals", [])[:3]:
        val_lbl = f"{_fmt_num(g['current'])}/{_fmt_num(g['target'])} {g['unit']} ({g['pct']}%)".strip()
        f_gval_fit = _fit_font(draw, val_lbl, int(lw_in * 0.56), 14 * s, 11 * s, "bold")
        vw = text_width(draw, val_lbl, f_gval_fit)
        f_gt_fit = _fit_font(draw, str(g["title"]), lw_in - vw - int(10 * s), 15 * s, 12 * s, "bold")
        gt = truncate_text(draw, str(g["title"]), f_gt_fit, lw_in - vw - int(10 * s))
        draw.text((vx, gy), gt, font=f_gt_fit, fill=BLACK)
        draw.text((vx + lw_in - vw, gy + int(1 * s)), val_lbl, font=f_gval_fit, fill=GRAY_DARK)
        draw_progress_bar(draw, vx, gy + int(22 * s), lw_in, int(12 * s), g["pct"] / 100.0, radius=int(4 * s))
        gy += int(49 * s)

    # ==========================================================
    # BLOCK 4 (BOTTOM-RIGHT SMALL BLOCK): TEMPERATURE, DATE & TIME
    # ==========================================================
    draw_rounded_box(draw, (rx, r_bot_y, rx + right_w, r_bot_y + r_bot_h), radius=int(10 * s), fill=BLACK, outline=BLACK, width=max(2, int(2 * s)))

    intel = metrics.get("intel") or {}
    temp_c = intel.get("temp_c")
    w_desc = str(intel.get("weather_desc") or "Clear").strip()
    city_lbl = str(metrics["profile"].get("weather_city") or "").strip()
    temp_str = f"{temp_c}°C" if temp_c is not None else "--°C"

    bx = rx + int(16 * s)
    tx_r = rx + right_w - int(16 * s)
    inner_bw = tx_r - bx
    left_col_max = int(inner_bw * 0.53)
    right_col_max = int(inner_bw * 0.42)

    f_date_big = _fit_font(draw, metrics["date_short"], int(inner_bw * 0.58), 27 * s, 18 * s, "bold")
    f_temp_big = _fit_font(draw, temp_str, int(inner_bw * 0.36), 46 * s, 28 * s, "bold")

    # Left side of small block: Date + Refresh window
    by = r_bot_y + int(16 * s)
    draw.text((bx, by), metrics["date_short"], font=f_date_big, fill=WHITE)
    upd_txt = f"UPDATED {metrics['time_display']}"
    nxt_txt = f"NEXT REFRESH {metrics.get('next_refresh_display', '')}"
    f_upd = _fit_font(draw, upd_txt, left_col_max, 15 * s, 11 * s, "bold")
    f_nxt = _fit_font(draw, nxt_txt, left_col_max, 15 * s, 11 * s, "bold")
    draw.text((bx, by + int(42 * s)), upd_txt, font=f_upd, fill=BORDER_LIGHT)
    draw.text((bx, by + int(66 * s)), nxt_txt, font=f_nxt, fill=BORDER_LIGHT)

    # Right side of small block: Giant Temperature + Condition + City
    tw_t = text_width(draw, temp_str, f_temp_big)
    draw.text((tx_r - tw_t, r_bot_y + int(10 * s)), temp_str, font=f_temp_big, fill=WHITE)

    f_wdesc = _fit_font(draw, w_desc, right_col_max, 15 * s, 11 * s, "bold")
    cw_r = text_width(draw, w_desc, f_wdesc)
    draw.text((tx_r - cw_r, r_bot_y + int(66 * s)), w_desc, font=f_wdesc, fill=BORDER_LIGHT)
    if city_lbl:
        f_city = _fit_font(draw, city_lbl, right_col_max, 12 * s, 9 * s, "bold")
        city_trim = truncate_text(draw, city_lbl, f_city, right_col_max)
        cl_w = text_width(draw, city_trim, f_city)
        draw.text((tx_r - cl_w, r_bot_y + int(88 * s)), city_trim, font=f_city, fill=BORDER_LIGHT)

    # Subtle bottom divider + synced source (left) + Kindle Battery reminder (right)
    foot_y = r_bot_y + r_bot_h - int(31 * s)
    draw.line([(bx, foot_y - int(8 * s)), (tx_r, foot_y - int(8 * s))], fill=GRAY_DARK, width=1)

    bat = metrics.get("kindle_battery") or {}
    bat_pct = bat.get("pct")
    bat_lbl = str(bat.get("label") or "BAT --")

    sync_src = f"SYNC: {metrics['sync_display']}"
    f_tiny = _fit_font(draw, sync_src, int(inner_bw * 0.56), 12 * s, 9 * s, "bold")
    draw.text((bx, foot_y), truncate_text(draw, sync_src, f_tiny, int(inner_bw * 0.56)), font=f_tiny, fill=BORDER_LIGHT)

    # Battery icon + remaining days on right of footer
    f_bat = _fit_font(draw, bat_lbl, int(inner_bw * 0.34), 13 * s, 10 * s, "bold")
    bw_txt = text_width(draw, bat_lbl, f_bat)
    icon_w, icon_h = int(18 * s), int(10 * s)
    tip_w = max(2, int(2 * s))
    total_bat_w = icon_w + tip_w + int(6 * s) + bw_txt
    b_icon_x = tx_r - total_bat_w
    b_icon_y = foot_y + int(2 * s)
    if bat_pct is not None and bat_pct <= 15:
        draw.rounded_rectangle(
            (b_icon_x - int(6 * s), foot_y - int(2 * s), tx_r + int(4 * s), foot_y + int(16 * s)),
            radius=int(4 * s),
            fill=WHITE,
        )
        fg_bat = BLACK
    else:
        fg_bat = WHITE
    draw.rounded_rectangle((b_icon_x, b_icon_y, b_icon_x + icon_w, b_icon_y + icon_h), radius=max(1, int(2 * s)), outline=fg_bat, width=max(1, int(1.5 * s)))
    draw.rectangle((b_icon_x + icon_w, b_icon_y + int(3 * s), b_icon_x + icon_w + tip_w, b_icon_y + icon_h - int(3 * s)), fill=fg_bat)
    if bat_pct is not None and bat_pct > 0:
        fill_inner = max(2, int(round((icon_w - int(4 * s)) * (bat_pct / 100.0))))
        draw.rectangle((b_icon_x + int(2 * s), b_icon_y + int(2 * s), b_icon_x + int(2 * s) + fill_inner, b_icon_y + icon_h - int(2 * s)), fill=fg_bat)
    draw.text((b_icon_x + icon_w + tip_w + int(6 * s), foot_y - int(1 * s)), bat_lbl, font=f_bat, fill=fg_bat)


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

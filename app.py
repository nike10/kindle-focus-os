import functools
import hmac
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

from intel import DEFAULT_NEWS_FEEDS, geocode_city, refresh_intel_if_needed
from intervals import sync_intervals_if_needed
from renderer import KINDLE_PRESETS, render_dashboard_png
from storage import Storage, compute_metrics, get_local_now, new_id
from strava import build_authorize_url, exchange_code, sync_strava_if_needed

app = Flask(__name__)
storage = Storage()

API_KEY = os.environ.get("API_KEY", "").strip()
KINDLE_TOKEN = os.environ.get("KINDLE_TOKEN", "").strip()
EFFECTIVE_API_KEY = API_KEY or "dev-kindle-key"


def _num(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_dt_prefix(raw_dt: str, today_d, now_dt) -> tuple[str, str] | None:
    s = raw_dt.strip().replace("\u202f", " ").replace("\xa0", " ")
    if not s:
        return None
    # ISO 8601 (e.g. 2026-12-16T15:49:00+05:30 or 2026-12-16 15:49)
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?", s)
    if m_iso:
        return m_iso.group(1), m_iso.group(2) or "00:00"
    # Relative Apple dates ("Today at 3:49 PM", "Yesterday at 6:15 AM")
    low = s.lower()
    if low.startswith("today") or low.startswith("yesterday"):
        d_val = today_d if low.startswith("today") else (today_d - timedelta(days=1))
        m_t = re.search(r"(\d{1,2}):(\d{2})(?:\s*(am|pm))?", low)
        if m_t:
            hh, mm, ap = int(m_t.group(1)), int(m_t.group(2)), m_t.group(3)
            if ap == "pm" and hh < 12:
                hh += 12
            elif ap == "am" and hh == 12:
                hh = 0
            return d_val.isoformat(), f"{hh:02d}:{mm:02d}"
        return d_val.isoformat(), now_dt.strftime("%H:%M")

    clean = re.sub(r"\s+at\s+", " ", s, flags=re.IGNORECASE).replace(",", " ")
    clean = re.sub(r"\s+", " ", clean).strip()
    for fmt in (
        "%d %b %Y %I:%M %p",
        "%d %B %Y %I:%M %p",
        "%b %d %Y %I:%M %p",
        "%B %d %Y %I:%M %p",
        "%d %b %Y %H:%M",
        "%b %d %Y %H:%M",
        "%d/%m/%Y %I:%M %p",
        "%m/%d/%Y %I:%M %p",
        "%d/%m/%Y %H:%M",
        "%d %b %Y",
        "%b %d %Y",
    ):
        try:
            dt = datetime.strptime(clean, fmt)
            return dt.date().isoformat(), dt.strftime("%H:%M")
        except ValueError:
            continue
    return None


def _parse_workout_items(raw_val: Any, today_d, now_dt) -> list[dict[str, Any]]:
    lines = raw_val if isinstance(raw_val, list) else str(raw_val).splitlines()
    items: list[dict[str, Any]] = []
    for item in lines:
        line = str(item).strip()
        if not line or line.startswith(("{", "[")):
            continue
        parts = [p.strip() for p in line.split("|")]
        d_str = today_d.isoformat()
        t_str = now_dt.strftime("%H:%M")
        parsed_dt = _parse_dt_prefix(parts[0], today_d, now_dt) if len(parts) >= 2 else None
        if parsed_dt:
            d_str, t_str = parsed_dt
            title = parts[1] if len(parts) >= 2 and parts[1] else "Workout"
            dist_part = " ".join(parts[2:]) if len(parts) >= 3 else ""
        else:
            title = parts[0] or "Workout"
            dist_part = " ".join(parts[1:]) if len(parts) >= 2 else line

        low_t = title.lower()
        low_d = dist_part.lower()
        m = re.search(r"([0-9]+(?:\.[0-9]+)?)", dist_part.replace(",", ""))
        dist_km = 0.0
        if m:
            dist_km = max(0.0, float(m.group(1)))
            if re.search(r"\d\s*m(?:eters?)?\b", low_d) and "km" not in low_d:
                dist_km = dist_km / 1000.0

        if any(k in low_t for k in ("run", "jog", "treadmill")):
            cat = "run"
        elif any(k in low_t for k in ("cycl", "ride", "bike")):
            cat = "cycle"
        elif any(k in low_t for k in ("walk", "hik")):
            cat = "walk"
        else:
            cat = "workout"

        items.append(
            {
                "date": d_str,
                "time": t_str,
                "category": cat,
                "title": title[:60] or cat.title(),
                "distance_km": round(dist_km, 2),
                "has_explicit_date": bool(parsed_dt),
            }
        )
    return items


def _hhmm_to_mins(t_str: str) -> int:
    try:
        h, m = t_str.split(":", 1)
        return int(h) * 60 + int(m)
    except Exception:
        return -1


def _dedupe_workout_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse cross-app duplicate workouts (same date, category, ~same start time & distance)."""
    kept: list[dict[str, Any]] = []
    for it in items:
        matched_idx = None
        m1 = _hhmm_to_mins(it["time"])
        d1 = float(it.get("distance_km", 0.0) or 0.0)
        for idx, prev in enumerate(kept):
            if prev["date"] != it["date"] or prev["category"] != it["category"]:
                continue
            d2 = float(prev.get("distance_km", 0.0) or 0.0)
            dist_tol = max(0.2, 0.15 * max(d1, d2))
            if abs(d1 - d2) > dist_tol:
                continue
            same_time = (
                it.get("has_explicit_date")
                and prev.get("has_explicit_date")
                and m1 >= 0
                and _hhmm_to_mins(prev["time"]) >= 0
                and abs(m1 - _hhmm_to_mins(prev["time"])) <= 15
            )
            exact_anon = (
                not it.get("has_explicit_date")
                and not prev.get("has_explicit_date")
                and it["title"].strip().lower() == prev["title"].strip().lower()
                and d1 == d2
            )
            if same_time or exact_anon:
                if (d1 == 0.0 and d2 == 0.0) and it["title"].strip().lower() != prev["title"].strip().lower():
                    continue
                matched_idx = idx
                break
        if matched_idx is not None:
            prev = kept[matched_idx]
            if d1 > float(prev.get("distance_km", 0.0) or 0.0) or (
                d1 == float(prev.get("distance_km", 0.0) or 0.0) and len(it["title"]) > len(prev["title"])
            ):
                kept[matched_idx] = it
        else:
            kept.append(it)
    return kept


def _parse_dated_metric_lines(raw_val: Any, today_d, now_dt) -> dict[str, float]:
    """Parse `[Start Date]|[Value]` lines (e.g. from Shortcuts Group-by-Day) into {YYYY-MM-DD: float}."""
    lines = raw_val if isinstance(raw_val, list) else str(raw_val).splitlines()
    per_day: dict[str, float] = {}
    for item in lines:
        line = str(item).strip()
        if not line or "|" not in line:
            continue
        date_part, val_part = [p.strip() for p in line.split("|", 1)]
        parsed_dt = _parse_dt_prefix(date_part, today_d, now_dt)
        if not parsed_dt:
            continue
        d_str = parsed_dt[0]
        m = re.search(r"([0-9]+(?:\.[0-9]+)?)", val_part.replace(",", ""))
        if not m:
            continue
        val = max(0.0, float(m.group(1)))
        if re.search(r"\d\s*m(?:eters?)?\b", val_part.lower()) and "km" not in val_part.lower():
            val = val / 1000.0
        per_day[d_str] = per_day.get(d_str, 0.0) + val
    return per_day


def _parse_workout_lines(raw_val: Any) -> dict[str, Any]:
    now_utc = datetime.utcnow()
    items = _parse_workout_items(raw_val, now_utc.date(), now_utc)
    return {
        "run_km": round(sum(x["distance_km"] for x in items if x["category"] == "run"), 2),
        "cycle_km": round(sum(x["distance_km"] for x in items if x["category"] == "cycle"), 2),
        "explicit_walk_km": round(sum(x["distance_km"] for x in items if x["category"] == "walk"), 2),
        "workouts": len(items),
    }


def _extract_api_key() -> str:
    header_key = request.headers.get("X-API-Key", "").strip()
    if header_key:
        return header_key
    auth = request.headers.get("Authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.args.get("key", "").strip()


def require_api_key(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        provided = _extract_api_key()
        if not provided or not hmac.compare_digest(provided, EFFECTIVE_API_KEY):
            return jsonify({"error": "Unauthorized. Provide valid X-API-Key or Bearer token."}), 401
        return fn(*args, **kwargs)

    return wrapper


def _check_kindle_token() -> bool:
    if not KINDLE_TOKEN:
        return True
    tok = request.args.get("token", "").strip()
    if tok and hmac.compare_digest(tok, KINDLE_TOKEN):
        return True
    api_k = _extract_api_key()
    return bool(api_k and hmac.compare_digest(api_k, EFFECTIVE_API_KEY))


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "storage": "postgres" if storage.use_postgres else "sqlite"})


@app.get("/")
def kindle_view():
    if not _check_kindle_token():
        return Response("Forbidden: append ?token=YOUR_KINDLE_TOKEN", status=403, mimetype="text/plain")
    state = storage.load_state()
    profile = state.get("profile", {})
    preset = request.args.get("preset", profile.get("kindle_preset", "basic"))
    if preset not in KINDLE_PRESETS:
        preset = "basic"
    landscape_arg = request.args.get("landscape")
    landscape = (
        landscape_arg in ("1", "true", "yes")
        if landscape_arg is not None
        else bool(profile.get("landscape", True))
    )
    density = request.args.get("density", profile.get("density", "glance"))
    if density not in ("glance", "detailed"):
        density = "glance"
    refresh_seconds = int(request.args.get("refresh", profile.get("refresh_seconds", 600)))
    token_q = request.args.get("token", "").strip()
    img_params = f"preset={preset}&landscape={1 if landscape else 0}&density={density}&t={int(time.time())}"
    if token_q:
        img_params += f"&token={token_q}"
    lite_url = "/lite" + (f"?token={token_q}" if token_q else "")
    return render_template(
        "kindle.html",
        title=profile.get("title", "Kindle Focus OS"),
        refresh_seconds=max(60, refresh_seconds),
        img_url=f"/board.png?{img_params}",
        lite_url=lite_url,
    )


def _record_kindle_battery(state: dict[str, Any], pct: int) -> bool:
    pct = max(0, min(100, int(pct)))
    now_ts = int(time.time())
    health = state.setdefault("health", {})
    bat = health.setdefault("kindle_battery", {"pct": pct, "samples": []})
    samples = bat.setdefault("samples", [])
    # Reset drain baseline if device was charged by >= 5%
    if samples and pct >= int(samples[-1].get("pct", pct)) + 5:
        samples = []
    if not samples or (now_ts - int(samples[-1].get("ts", 0))) >= 1200 or pct != int(samples[-1].get("pct", pct)):
        samples.append({"ts": now_ts, "pct": pct})
    bat["pct"] = pct
    bat["updated_ts"] = now_ts
    bat["samples"] = samples[-48:]
    return True


@app.get("/board.png")
def board_png():
    if not _check_kindle_token():
        return Response("Forbidden", status=403, mimetype="text/plain")
    state = storage.load_state()
    prev_iv_err = (state.get("intervals") or {}).get("last_error")
    _, intel_updated = refresh_intel_if_needed(state)
    iv_updated, _ = sync_intervals_if_needed(state)
    strava_updated, _ = sync_strava_if_needed(state)
    iv_err_changed = (state.get("intervals") or {}).get("last_error") != prev_iv_err
    bat_updated = False
    if (bat_v := _num(request.args.get("bat"))) is not None and 0 <= bat_v <= 100:
        bat_updated = _record_kindle_battery(state, int(bat_v))
    if intel_updated or iv_updated or strava_updated or iv_err_changed or bat_updated:
        storage.save_state(state)
    metrics = compute_metrics(state)
    profile = state.get("profile", {})

    preset = request.args.get("preset", profile.get("kindle_preset", "basic"))
    if preset not in KINDLE_PRESETS:
        preset = "basic"
    landscape_arg = request.args.get("landscape")
    landscape = (
        landscape_arg in ("1", "true", "yes")
        if landscape_arg is not None
        else bool(profile.get("landscape", True))
    )
    density = request.args.get("density", profile.get("density", "glance"))
    if density not in ("glance", "detailed"):
        density = "glance"
    try:
        rotate = int(request.args.get("rotate", 0))
    except ValueError:
        rotate = 0

    png_bytes = render_dashboard_png(metrics, preset=preset, landscape=landscape, density=density, rotate=rotate)
    resp = Response(png_bytes, mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.get("/lite")
def kindle_lite():
    if not _check_kindle_token():
        return Response("Forbidden: append ?token=YOUR_KINDLE_TOKEN", status=403, mimetype="text/plain")
    state = storage.load_state()
    prev_iv_err = (state.get("intervals") or {}).get("last_error")
    _, intel_updated = refresh_intel_if_needed(state)
    iv_updated, _ = sync_intervals_if_needed(state)
    strava_updated, _ = sync_strava_if_needed(state)
    iv_err_changed = (state.get("intervals") or {}).get("last_error") != prev_iv_err
    if intel_updated or iv_updated or strava_updated or iv_err_changed:
        storage.save_state(state)
    metrics = compute_metrics(state)
    profile = state.get("profile", {})
    try:
        refresh_seconds = int(request.args.get("refresh", profile.get("refresh_seconds", 600)))
    except ValueError:
        refresh_seconds = 600
    token_q = request.args.get("token", "").strip()
    png_page_url = "/" + (f"?token={token_q}" if token_q else "")
    return render_template(
        "kindle_lite.html",
        m=metrics,
        refresh_seconds=max(60, refresh_seconds),
        png_page_url=png_page_url,
    )


@app.get("/manage")
def manage_page():
    return render_template(
        "manage.html",
        presets=KINDLE_PRESETS,
        news_feeds=DEFAULT_NEWS_FEEDS,
        is_default_key=(not bool(API_KEY)),
        has_kindle_token=bool(KINDLE_TOKEN),
    )


@app.get("/activities")
def activities_page():
    return render_template(
        "activities.html",
        is_default_key=(not bool(API_KEY)),
        has_kindle_token=bool(KINDLE_TOKEN),
    )


@app.get("/api/state")
@require_api_key
def api_get_state():
    state = storage.load_state()
    prev_iv_err = (state.get("intervals") or {}).get("last_error")
    _, intel_updated = refresh_intel_if_needed(state)
    iv_updated, _ = sync_intervals_if_needed(state)
    iv_err_changed = (state.get("intervals") or {}).get("last_error") != prev_iv_err
    if intel_updated or iv_updated or iv_err_changed:
        storage.save_state(state)
    metrics = compute_metrics(state)
    metrics_json = {k: v for k, v in metrics.items() if k != "now"}
    # Redact sensitive Strava secrets from JSON responses
    safe_state = dict(state)
    raw_strava = state.get("strava") or {}
    safe_state["strava"] = {
        "client_id": raw_strava.get("client_id", ""),
        "connected": bool(raw_strava.get("refresh_token")),
        "athlete_name": raw_strava.get("athlete_name", ""),
        "last_sync_at": raw_strava.get("last_sync_at"),
        "last_error": raw_strava.get("last_error"),
    }
    raw_iv = state.get("intervals") or {}
    safe_state["intervals"] = {
        "connected": bool(raw_iv.get("api_key")),
        "last_sync_at": raw_iv.get("last_sync_at"),
        "last_error": raw_iv.get("last_error"),
    }
    return jsonify({"state": safe_state, "metrics": metrics_json})


@app.post("/api/intervals/config")
@require_api_key
def api_intervals_config():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    iv = state.setdefault("intervals", {})
    iv["api_key"] = str(data.get("api_key", "")).strip()
    if iv["api_key"]:
        ok, msg = sync_intervals_if_needed(state, force=True)
    else:
        iv["last_sync_at"] = None
        iv["last_error"] = None
        ok, msg = True, "Disconnected"
    storage.save_state(state)
    return jsonify({"ok": ok, "message": msg})


@app.post("/api/intervals/sync")
@require_api_key
def api_intervals_sync():
    state = storage.load_state()
    ok, msg = sync_intervals_if_needed(state, force=True)
    storage.save_state(state)
    return jsonify({"ok": ok, "message": msg})


@app.post("/api/sync-all")
@require_api_key
def api_sync_all():
    state = storage.load_state()
    iv_key = str((state.get("intervals") or {}).get("api_key", "")).strip()
    iv_ok, iv_msg = sync_intervals_if_needed(state, force=True) if iv_key else (False, "Intervals.icu not connected")
    intel, intel_updated = refresh_intel_if_needed(state, force=True)
    storage.save_state(state)
    metrics = compute_metrics(state)
    metrics_json = {k: v for k, v in metrics.items() if k != "now"}
    return jsonify(
        {
            "ok": True,
            "intervals_connected": bool(iv_key),
            "intervals_ok": iv_ok,
            "intervals_message": iv_msg,
            "intel_updated": intel_updated,
            "temp_c": intel.get("temp_c"),
            "metrics": metrics_json,
        }
    )


@app.post("/api/strava/config")
@require_api_key
def api_strava_config():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    strava = state.setdefault("strava", {})
    if data.get("client_id") is not None:
        strava["client_id"] = str(data["client_id"]).strip()
    if data.get("client_secret") and str(data["client_secret"]).strip():
        strava["client_secret"] = str(data["client_secret"]).strip()
    storage.save_state(state)
    return jsonify({"ok": True})




@app.get("/strava/connect")
@require_api_key
def strava_connect():
    from flask import redirect

    state = storage.load_state()
    if not (state.get("strava") or {}).get("client_id") or not (state.get("strava") or {}).get("client_secret"):
        return Response("Set Strava Client ID and Client Secret first in /manage.", status=400, mimetype="text/plain")
    base = request.url_root.rstrip("/")
    # Ensure HTTPS when behind PythonAnywhere/Render reverse proxy
    if request.headers.get("X-Forwarded-Proto") == "https" and base.startswith("http://"):
        base = "https://" + base[7:]
    redirect_uri = f"{base}/strava/callback"
    auth_url = build_authorize_url(state, redirect_uri)
    storage.save_state(state)
    return redirect(auth_url)


@app.get("/strava/callback")
def strava_callback():
    from flask import redirect

    err = request.args.get("error")
    if err:
        return redirect(f"/manage?strava_error={err}")
    code = request.args.get("code", "").strip()
    incoming_state = request.args.get("state", "").strip()
    state = storage.load_state()
    expected_state = (state.get("strava") or {}).get("oauth_state", "")
    if not code or not expected_state or not hmac.compare_digest(incoming_state, expected_state):
        return Response("Invalid Strava OAuth state. Try connecting again from /manage.", status=400, mimetype="text/plain")
    try:
        exchange_code(state, code)
        sync_strava_if_needed(state, force=True)
        storage.save_state(state)
        return redirect("/manage?strava=connected")
    except Exception as exc:
        return Response(f"Strava connection failed: {exc}", status=500, mimetype="text/plain")


@app.post("/api/strava/sync")
@require_api_key
def api_strava_sync():
    state = storage.load_state()
    ok, msg = sync_strava_if_needed(state, force=True)
    storage.save_state(state)
    return jsonify({"ok": ok, "message": msg})


@app.post("/api/strava/disconnect")
@require_api_key
def api_strava_disconnect():
    state = storage.load_state()
    strava = state.setdefault("strava", {})
    for k in ("access_token", "refresh_token", "expires_at", "athlete_name", "last_sync_at", "last_error"):
        strava[k] = "" if k in ("access_token", "refresh_token", "athlete_name") else (0 if k == "expires_at" else None)
    storage.save_state(state)
    return jsonify({"ok": True})




@app.post("/api/intel/refresh")
@require_api_key
def api_refresh_intel():
    state = storage.load_state()
    cache, _ = refresh_intel_if_needed(state, force=True)
    storage.save_state(state)
    return jsonify({"ok": True, "intel": cache})


def _choose_best_steps(
    z_steps: float | None,
    i_steps: float | None,
    all_steps: float | None,
    dist_km: float = 0.0,
    run_km: float = 0.0,
) -> int | None:
    """Pick the freshest non-double-counted daily step count across Watch (Zepp) and iPhone."""
    if z_steps is None and i_steps is None and all_steps is None:
        return None
    if z_steps is None and i_steps is None:
        return max(0, int(all_steps))  # type: ignore[arg-type]
    if z_steps is None and i_steps is not None:
        return max(0, int(i_steps))

    z = max(0, int(z_steps))  # type: ignore[arg-type]
    other: int | None = None
    if i_steps is not None:
        other = max(0, int(i_steps))
    elif all_steps is not None:
        # Shortcuts "no source filter" sums raw samples across Zepp + iPhone.
        other = max(0, int(all_steps) - z)

    if other is None:
        return z
    return max(z, other)


def _expected_steps_for_distance(dist_km: float, run_km: float) -> float:
    run_part = max(0.0, min(dist_km, run_km))
    walk_part = max(0.0, dist_km - run_part)
    return walk_part * 1500.0 + run_part * 1150.0


def _choose_best_distance(
    wr_zepp: float | None,
    wr_iphone: float | None,
    wr_all: float | None,
    steps: int = 0,
    run_km: float = 0.0,
    walk_wo_km: float = 0.0,
) -> float | None:
    """Pick the freshest non-double-counted walking+running km across Zepp, iPhone, and workout overlaps."""
    if wr_zepp is not None or wr_iphone is not None:
        if wr_zepp is not None and wr_iphone is not None:
            z_km, i_km = max(0.0, wr_zepp), max(0.0, wr_iphone)
        elif wr_zepp is not None and wr_all is not None:
            z_km = max(0.0, wr_zepp)
            i_km = max(0.0, wr_all - z_km)
        else:
            return max(0.0, wr_iphone if wr_iphone is not None else wr_zepp)  # type: ignore[arg-type]

        max_single = max(z_km, i_km)
        combined = z_km + i_km
        if z_km > 0.05 and i_km > 0.05 and steps > 0:
            exp_single = _expected_steps_for_distance(max_single, run_km)
            exp_comb = _expected_steps_for_distance(combined, run_km)
            if max_single < run_km - 0.05:
                return round(combined, 2)
            if (
                steps > exp_single * 1.22
                and abs(steps - exp_comb) < abs(steps - exp_single)
                and steps >= combined * 1050.0
            ):
                return round(combined, 2)
        return round(max_single, 2)

    if wr_all is None:
        return None

    wr_raw = max(0.0, float(wr_all))
    if steps <= 0:
        return round(wr_raw, 2)

    exp_raw = _expected_steps_for_distance(wr_raw, run_km)
    err_raw = abs(exp_raw - steps)
    # Only strip duplicates when raw distance clearly over-predicts actual steps (>15%).
    if exp_raw <= steps * 1.15:
        return round(wr_raw, 2)

    # Unfiltered Apple Health "Walking + Running Distance" can add Zepp workouts OR duplicate passive Zepp + iPhone km.
    candidates: list[float] = [wr_raw]
    for sub in (walk_wo_km, run_km, walk_wo_km + run_km):
        if sub > 0.05:
            cand = round(wr_raw - sub, 2)
            if cand >= max(0.0, run_km - 0.02) and cand not in candidates:
                candidates.append(cand)

    if wr_raw >= 1.5 and exp_raw > steps * 1.45:
        for h_cand in (round((wr_raw - run_km) / 2.0 + run_km, 2), round(wr_raw / 2.0, 2)):
            if h_cand >= max(0.0, run_km - 0.02) and h_cand not in candidates:
                candidates.append(h_cand)

    if len(candidates) <= 1:
        return round(wr_raw, 2)

    best_cand = wr_raw
    best_err = err_raw
    for cand in candidates[1:]:
        if cand > 0.5 and steps > cand * 2150.0:
            continue
        err_c = abs(_expected_steps_for_distance(cand, run_km) - steps)
        if err_c < err_raw * 0.6 and err_c < best_err:
            best_cand = cand
            best_err = err_c
    return round(best_cand, 2)


@app.post("/api/health")
@require_api_key
def api_sync_health():
    """
    Ingests health telemetry from iPhone Apple Shortcuts (Zepp -> Apple Health) or manual entry.
    Supports flexible payload keys so Apple Shortcuts are effortless to wire up:
      - steps_today (int)
      - steps_yesterday (int)
      - run_today_km (float)
      - run_yesterday_km (float)
      - run_week_km (float)
      - active_cal (int)
      - sleep_hours (float)
      - workouts_today (int)
      - workouts_week (int)
      - source (str)
      - days: [{"date": "YYYY-MM-DD", "steps": 8000, "run_km": 4.0, ...}, ...]
    """
    data: dict[str, Any] = request.get_json(silent=True) or {}
    state = storage.load_state()
    now = get_local_now(state)
    today = now.date()
    yesterday = today - timedelta(days=1)
    iso_cal = today.isocalendar()
    current_iso_week = f"{iso_cal.year}-W{iso_cal.week:02d}"

    health = state["health"]
    logs = health.setdefault("daily_logs", {})

    def ensure_day(date_str: str) -> dict[str, Any]:
        return logs.setdefault(
            date_str,
            {"steps": 0, "walk_km": 0.0, "distance_km": 0.0, "run_km": 0.0, "cycle_km": 0.0, "active_cal": 0, "workouts": 0},
        )

    # Optional multi-day array
    if isinstance(data.get("days"), list):
        for item in data["days"]:
            if not isinstance(item, dict) or not item.get("date"):
                continue
            d_str = str(item["date"])[:10]
            entry = ensure_day(d_str)
            if (v := _num(item.get("steps"))) is not None:
                entry["steps"] = max(0, int(v))
            if (v := _num(item.get("walk_km"))) is not None:
                entry["walk_km"] = max(0.0, round(v, 2))
            if (v := _num(item.get("distance_km"))) is not None:
                entry["distance_km"] = max(0.0, round(v, 2))
            if (v := _num(item.get("run_km"))) is not None:
                entry["run_km"] = max(0.0, round(v, 2))
            if (v := _num(item.get("cycle_km"))) is not None:
                entry["cycle_km"] = max(0.0, round(v, 2))
            if (v := _num(item.get("active_cal"))) is not None:
                entry["active_cal"] = max(0, int(v))
            if (v := _num(item.get("workouts"))) is not None:
                entry["workouts"] = max(0, int(v))

    today_entry = ensure_day(today.isoformat())
    yest_entry = ensure_day(yesterday.isoformat())

    z_steps = _num(data.get("steps_zepp"))
    i_steps = _num(data.get("steps_iphone"))
    all_steps = _num(data.get("steps_today"))

    if (v := _num(data.get("steps_yesterday"))) is not None:
        yest_entry["steps"] = max(0, int(v))
    if (v := _num(data.get("walk_today_km"))) is not None:
        today_entry["walk_km"] = max(0.0, round(v, 2))
    if (v := _num(data.get("distance_today_km"))) is not None:
        today_entry["distance_km"] = max(0.0, round(v, 2))
    if (v := _num(data.get("run_today_km"))) is not None:
        today_entry["run_km"] = max(0.0, round(v, 2))
    if (v := _num(data.get("run_yesterday_km"))) is not None:
        yest_entry["run_km"] = max(0.0, round(v, 2))
    if (v := _num(data.get("cycle_today_km"))) is not None:
        today_entry["cycle_km"] = max(0.0, round(v, 2))
    if (v := _num(data.get("active_cal"))) is not None:
        today_entry["active_cal"] = max(0, int(v))
    if (v := _num(data.get("workouts_today"))) is not None:
        today_entry["workouts"] = max(0, int(v))

    today_str = today.isoformat()
    walk_wo_by_date: dict[str, float] = {}
    cycle_wo_by_date: dict[str, float] = {}
    for ev in health.get("activity_events") or []:
        if not isinstance(ev, dict) or ev.get("source") != "Apple Health":
            continue
        ev_d = ev.get("date")
        if not ev_d:
            continue
        if ev.get("category") == "walk":
            walk_wo_by_date[ev_d] = round(walk_wo_by_date.get(ev_d, 0.0) + float(ev.get("distance_km", 0.0) or 0.0), 2)
        elif ev.get("category") == "cycle":
            cycle_wo_by_date[ev_d] = round(cycle_wo_by_date.get(ev_d, 0.0) + float(ev.get("distance_km", 0.0) or 0.0), 2)

    if data.get("workout_lines") not in (None, "", []):
        raw_items = _parse_workout_items(data["workout_lines"], today, now)
        raw_counts_by_date: dict[str, int] = {}
        for it in raw_items:
            raw_counts_by_date[it["date"]] = raw_counts_by_date.get(it["date"], 0) + 1
        w_items = _dedupe_workout_items(raw_items)
        by_date: dict[str, list[dict[str, Any]]] = {}
        for it in w_items:
            by_date.setdefault(it["date"], []).append(it)
        if any(it["has_explicit_date"] for it in w_items) and today_str not in by_date:
            # Explicit dated history had zero workouts for today
            by_date[today_str] = []

        touched_dates = set(by_date.keys())
        for td in touched_dates:
            walk_wo_by_date.pop(td, None)
            cycle_wo_by_date.pop(td, None)

        cur_events = [
            ev for ev in (health.get("activity_events") or [])
            if isinstance(ev, dict) and not (ev.get("source") == "Apple Health" and ev.get("date") in touched_dates)
        ]
        has_any_wr_today = any(
            _num(data.get(k)) is not None
            for k in ("walk_today_km", "walk_run_today_km", "walk_run_zepp_km", "walk_run_iphone_km")
        )
        for d_s, d_items in by_date.items():
            d_entry = ensure_day(d_s)
            d_run = round(sum(x["distance_km"] for x in d_items if x["category"] == "run"), 2)
            d_cycle = round(sum(x["distance_km"] for x in d_items if x["category"] == "cycle"), 2)
            d_walk = round(sum(x["distance_km"] for x in d_items if x["category"] == "walk"), 2)
            walk_wo_by_date[d_s] = d_walk
            cycle_wo_by_date[d_s] = d_cycle
            if d_s != today_str or _num(data.get("run_today_km")) is None:
                d_entry["run_km"] = d_run
            if d_cycle > 0 and (d_s != today_str or _num(data.get("cycle_today_km")) is None):
                d_entry["cycle_km"] = d_cycle
            deduped_removed = len(d_items) < raw_counts_by_date.get(d_s, len(d_items))
            if d_s != today_str or _num(data.get("workouts_today")) is None or deduped_removed:
                d_entry["workouts"] = len(d_items)
            if d_walk > 0 and (d_s != today_str or not has_any_wr_today):
                cur_non_run = max(0.0, round(float(d_entry.get("distance_km", 0.0) or 0.0) - d_run, 2))
                d_entry["walk_km"] = max(d_walk, cur_non_run) if cur_non_run > 0 else d_walk
            for idx, it in enumerate(d_items):
                cur_events.append(
                    {
                        "id": f"ah_{d_s}_{idx}",
                        "date": d_s,
                        "time": it["time"],
                        "category": it["category"],
                        "title": it["title"],
                        "distance_km": it["distance_km"],
                        "duration_mins": 0,
                        "steps": 0,
                        "source": "Apple Health",
                    }
                )
        health["activity_events"] = cur_events[-300:]

    c_zepp = _num(data.get("cycle_zepp_km"))
    c_iphone = _num(data.get("cycle_iphone_km"))
    if c_zepp is not None or c_iphone is not None:
        today_entry["cycle_km"] = max(0.0, round(max(c_zepp or 0.0, c_iphone or 0.0), 2))
    elif (c_all := _num(data.get("cycle_today_km"))) is not None:
        c_wo = cycle_wo_by_date.get(today_str, 0.0)
        if c_wo > 0.2 and 1.85 <= (c_all / c_wo) <= 2.15:
            today_entry["cycle_km"] = round(c_wo, 2)

    sl_zepp = _parse_dated_metric_lines(data["step_lines_zepp"], today, now) if data.get("step_lines_zepp") not in (None, "", []) else {}
    sl_iphone = _parse_dated_metric_lines(data["step_lines_iphone"], today, now) if data.get("step_lines_iphone") not in (None, "", []) else {}
    sl_all = _parse_dated_metric_lines(data["step_lines"], today, now) if data.get("step_lines") not in (None, "", []) else {}
    step_line_dates = set(sl_zepp) | set(sl_iphone) | set(sl_all)
    for d_s in step_line_dates:
        d_entry = ensure_day(d_s)
        chosen_s = _choose_best_steps(
            sl_zepp.get(d_s),
            sl_iphone.get(d_s),
            sl_all.get(d_s),
            float(d_entry.get("distance_km", 0.0) or 0.0),
            float(d_entry.get("run_km", 0.0) or 0.0),
        )
        if chosen_s is not None:
            d_entry["steps"] = chosen_s

    if data.get("cycle_lines") not in (None, "", []):
        for d_s, val in _parse_dated_metric_lines(data["cycle_lines"], today, now).items():
            c_wo = cycle_wo_by_date.get(d_s, 0.0)
            c_clean = max(0.0, round(val, 2))
            if c_wo > 0.2 and 1.85 <= (c_clean / c_wo) <= 2.15:
                c_clean = round(c_wo, 2)
            ensure_day(d_s)["cycle_km"] = c_clean

    wrl_zepp = _parse_dated_metric_lines(data["walk_run_lines_zepp"], today, now) if data.get("walk_run_lines_zepp") not in (None, "", []) else {}
    wrl_iphone = _parse_dated_metric_lines(data["walk_run_lines_iphone"], today, now) if data.get("walk_run_lines_iphone") not in (None, "", []) else {}
    wrl_all = _parse_dated_metric_lines(data["walk_run_lines"], today, now) if data.get("walk_run_lines") not in (None, "", []) else {}
    for d_s in set(wrl_zepp) | set(wrl_iphone) | set(wrl_all):
        d_entry = ensure_day(d_s)
        d_run_v = float(d_entry.get("run_km", 0.0) or 0.0)
        wr_d = _choose_best_distance(
            wrl_zepp.get(d_s),
            wrl_iphone.get(d_s),
            wrl_all.get(d_s),
            steps=int(d_entry.get("steps", 0) or 0),
            run_km=d_run_v,
            walk_wo_km=walk_wo_by_date.get(d_s, 0.0),
        )
        if wr_d is not None:
            wr_clean = max(0.0, round(wr_d, 2))
            d_entry["distance_km"] = wr_clean
            d_entry["walk_km"] = max(0.0, round(wr_clean - d_run_v, 2))
            if d_s in step_line_dates:
                refined_s = _choose_best_steps(sl_zepp.get(d_s), sl_iphone.get(d_s), sl_all.get(d_s), wr_clean, d_run_v)
                if refined_s is not None:
                    d_entry["steps"] = refined_s

    wr_zepp = _num(data.get("walk_run_zepp_km"))
    wr_iphone = _num(data.get("walk_run_iphone_km"))
    wr_all = _num(data.get("walk_run_today_km"))
    today_run_val = float(today_entry.get("run_km", 0.0) or 0.0)
    steps_prov = _choose_best_steps(
        z_steps,
        i_steps,
        all_steps,
        float(wr_all if wr_all is not None else (today_entry.get("distance_km", 0.0) or 0.0)),
        today_run_val,
    )
    steps_for_dist = steps_prov if steps_prov is not None else int(today_entry.get("steps", 0) or 0)
    wr_eff = _choose_best_distance(
        wr_zepp,
        wr_iphone,
        wr_all,
        steps=steps_for_dist,
        run_km=today_run_val,
        walk_wo_km=walk_wo_by_date.get(today_str, 0.0),
    )

    if wr_eff is not None:
        wr_clean = max(0.0, round(wr_eff, 2))
        today_entry["distance_km"] = wr_clean
        if _num(data.get("walk_today_km")) is None:
            today_entry["walk_km"] = max(0.0, round(wr_clean - today_run_val, 2))
    elif _num(data.get("distance_today_km")) is None and (
        _num(data.get("walk_today_km")) is not None or _num(data.get("run_today_km")) is not None
    ):
        today_entry["distance_km"] = round(float(today_entry.get("walk_km", 0.0) or 0.0) + today_run_val, 2)

    today_entry["updated_time"] = now.strftime("%H:%M")

    current_ym = today.strftime("%Y-%m")
    today_walk_eff = today_entry["walk_km"] if (today_entry["walk_km"] > 0 or today_entry["distance_km"] <= 0) else today_entry["distance_km"]
    today_dist_eff = today_entry["distance_km"] if today_entry["distance_km"] > 0 else round(today_walk_eff + today_entry["run_km"], 2)

    best_steps = _choose_best_steps(z_steps, i_steps, all_steps, today_dist_eff, today_run_val)
    if best_steps is not None:
        today_entry["steps"] = best_steps

    override_specs = [
        ("steps_week", "weekly_steps_override", "iso_week", current_iso_week, "steps", True, today_entry["steps"]),
        ("steps_month", "monthly_steps_override", "ym", current_ym, "steps", True, today_entry["steps"]),
        ("walk_week_km", "weekly_walk_override", "iso_week", current_iso_week, "km", False, today_walk_eff),
        ("walk_month_km", "monthly_walk_override", "ym", current_ym, "km", False, today_walk_eff),
        ("distance_week_km", "weekly_distance_override", "iso_week", current_iso_week, "km", False, today_dist_eff),
        ("distance_month_km", "monthly_distance_override", "ym", current_ym, "km", False, today_dist_eff),
        ("run_week_km", "weekly_run_override", "iso_week", current_iso_week, "km", False, today_entry["run_km"]),
        ("run_month_km", "monthly_run_override", "ym", current_ym, "km", False, today_entry["run_km"]),
        ("cycle_week_km", "weekly_cycle_override", "iso_week", current_iso_week, "km", False, today_entry["cycle_km"]),
        ("cycle_month_km", "monthly_cycle_override", "ym", current_ym, "km", False, today_entry["cycle_km"]),
        ("workouts_week", "workouts_week_override", "iso_week", current_iso_week, "count", True, today_entry["workouts"]),
        ("workouts_month", "workouts_month_override", "ym", current_ym, "count", True, today_entry["workouts"]),
    ]
    for field_in, ov_key, p_key, p_val, val_key, is_int, anchor_today in override_specs:
        if (v := _num(data.get(field_in))) is not None:
            clean_val = max(0, int(v)) if is_int else max(0.0, round(v, 2))
            health[ov_key] = {
                p_key: p_val,
                val_key: clean_val,
                "anchor_date": today_str,
                "anchor_today": anchor_today,
            }

    # Prune logs older than 60 days to keep state compact
    cutoff = (today - timedelta(days=60)).isoformat()
    health["daily_logs"] = {k: v for k, v in logs.items() if k >= cutoff}

    health["last_sync_at"] = now.isoformat(timespec="seconds")
    health["last_sync_source"] = str(data.get("source") or "iPhone Shortcut (Zepp / Apple Health)")[:80]
    health["last_sync_debug"] = {
        "steps_zepp": z_steps,
        "steps_iphone": i_steps,
        "steps_today_raw": all_steps,
        "wr_zepp": wr_zepp,
        "wr_iphone": wr_iphone,
        "wr_all": wr_all,
        "walk_wo_today": walk_wo_by_date.get(today_str, 0.0),
        "chosen_steps": today_entry["steps"],
        "chosen_dist_km": today_entry["distance_km"],
    }

    storage.save_state(state)
    metrics = compute_metrics(state)
    metrics_json = {k: v for k, v in metrics.items() if k != "now"}
    return jsonify({"ok": True, "metrics": metrics_json})


@app.post("/api/health/clear")
@require_api_key
def api_clear_health_logs():
    state = storage.load_state()
    health = state["health"]
    health["daily_logs"] = {}
    health["activity_events"] = []
    for k in (
        "weekly_steps_override",
        "monthly_steps_override",
        "weekly_walk_override",
        "monthly_walk_override",
        "weekly_distance_override",
        "monthly_distance_override",
        "weekly_run_override",
        "monthly_run_override",
        "weekly_cycle_override",
        "monthly_cycle_override",
        "workouts_week_override",
        "workouts_month_override",
    ):
        health.pop(k, None)
    health["last_sync_at"] = get_local_now(state).isoformat(timespec="seconds")
    health["last_sync_source"] = "Cleared Sample Data"
    storage.save_state(state)
    return jsonify({"ok": True})




@app.post("/api/health/targets")
@require_api_key
def api_update_health_targets():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    health = state["health"]
    if (v := _num(data.get("step_goal_daily"))) is not None:
        health["step_goal_daily"] = max(500, int(v))
    if (v := _num(data.get("run_goal_weekly_km"))) is not None:
        health["run_goal_weekly_km"] = max(0.5, round(v, 1))
    if (v := _num(data.get("run_goal_monthly_km"))) is not None:
        health["run_goal_monthly_km"] = max(1.0, round(v, 1))
    if (v := _num(data.get("workout_goal_weekly"))) is not None:
        health["workout_goal_weekly"] = max(1, int(v))
    if (v := _num(data.get("sleep_goal_hours"))) is not None:
        health["sleep_goal_hours"] = max(4.0, round(v, 1))
    storage.save_state(state)
    return jsonify({"ok": True})


@app.get("/api/activities")
@require_api_key
def api_get_activities():
    state = storage.load_state()
    now = get_local_now(state)
    today = now.date()

    period = request.args.get("period", "month").strip().lower()
    cat_filter = request.args.get("category", "all").strip().lower()
    start_q = request.args.get("start", "").strip()[:10]
    end_q = request.args.get("end", "").strip()[:10]

    if start_q and end_q:
        start_str, end_str = start_q, end_q
    elif period == "today":
        start_str = end_str = today.isoformat()
    elif period == "week":
        start_str = (today - timedelta(days=today.weekday())).isoformat()
        end_str = today.isoformat()
    elif period == "month":
        start_str = today.replace(day=1).isoformat()
        end_str = today.isoformat()
    else:
        start_str = (today - timedelta(days=90)).isoformat()
        end_str = today.isoformat()

    health = state.get("health", {})
    raw_events = health.get("activity_events") or []
    logs = health.get("daily_logs") or {}

    events_by_day: dict[str, list[dict[str, Any]]] = {}
    filtered_events: list[dict[str, Any]] = []
    for ev in raw_events:
        if not isinstance(ev, dict):
            continue
        d_str = str(ev.get("date", ""))[:10]
        if not (start_str <= d_str <= end_str):
            continue
        ev_cat = str(ev.get("category", "workout")).lower()
        events_by_day.setdefault(d_str, []).append(ev)
        if cat_filter != "all" and ev_cat != cat_filter:
            continue
        try:
            d_lbl = datetime.strptime(d_str, "%Y-%m-%d").strftime("%a, %b %d").replace(" 0", " ")
        except ValueError:
            d_lbl = d_str
        filtered_events.append(
            {
                "id": str(ev.get("id", "")),
                "date": d_str,
                "day_label": d_lbl,
                "time": str(ev.get("time") or "00:00")[:5],
                "category": ev_cat,
                "title": str(ev.get("title") or ev_cat.title()),
                "distance_km": round(float(ev.get("distance_km", 0.0) or 0.0), 2),
                "duration_mins": int(ev.get("duration_mins", 0) or 0),
                "steps": int(ev.get("steps", 0) or 0),
                "source": str(ev.get("source") or "Manual"),
            }
        )

    filtered_events.sort(key=lambda x: (x["date"], x["time"]), reverse=True)

    all_dates = sorted(
        {d for d in set(logs.keys()) | set(events_by_day.keys()) if start_str <= d <= end_str},
        reverse=True,
    )
    daily_rows: list[dict[str, Any]] = []
    totals = {"days": 0, "steps": 0, "walk_km": 0.0, "run_km": 0.0, "cycle_km": 0.0, "total_km": 0.0, "workouts": 0, "duration_mins": 0}
    today_iso = today.isoformat()
    for d_str in all_dates:
        raw = logs.get(d_str) or {}
        st = int(raw.get("steps", 0) or 0)
        w_km = round(float(raw.get("walk_km", 0.0) or 0.0), 2)
        d_km = round(float(raw.get("distance_km", 0.0) or 0.0), 2)
        r_km = round(float(raw.get("run_km", 0.0) or 0.0), 2)
        if w_km <= 0 and r_km <= 0 and d_km > 0:
            w_km = d_km
        c_km = round(float(raw.get("cycle_km", 0.0) or 0.0), 2)
        w_cnt = int(raw.get("workouts", 0) or 0)
        day_evs = events_by_day.get(d_str, [])
        dur = sum(int(e.get("duration_mins", 0) or 0) for e in day_evs)
        times = sorted([str(e.get("time") or "")[:5] for e in day_evs if e.get("time")])
        last_time = times[-1] if times else str(raw.get("updated_time") or "")
        row_total_km = round(w_km + r_km + c_km, 2)

        if cat_filter == "run" and r_km <= 0:
            continue
        if cat_filter == "cycle" and c_km <= 0:
            continue
        if cat_filter == "walk" and w_km <= 0:
            continue

        try:
            d_lbl = datetime.strptime(d_str, "%Y-%m-%d").strftime("%a, %b %d").replace(" 0", " ")
        except ValueError:
            d_lbl = d_str
        daily_rows.append(
            {
                "date": d_str,
                "day_label": d_lbl,
                "is_today": d_str == today_iso,
                "last_time": last_time or "--",
                "steps": st,
                "walk_km": w_km,
                "run_km": r_km,
                "cycle_km": c_km,
                "total_km": row_total_km,
                "workouts": w_cnt,
                "duration_mins": dur,
            }
        )
        totals["days"] += 1
        totals["steps"] += st
        totals["walk_km"] = round(totals["walk_km"] + w_km, 2)
        totals["run_km"] = round(totals["run_km"] + r_km, 2)
        totals["cycle_km"] = round(totals["cycle_km"] + c_km, 2)
        totals["total_km"] = round(totals["total_km"] + row_total_km, 2)
        totals["workouts"] += w_cnt
        totals["duration_mins"] += dur

    metrics = compute_metrics(state)
    metrics_json = {k: v for k, v in metrics.items() if k != "now"}
    return jsonify(
        {
            "period": period,
            "start": start_str,
            "end": end_str,
            "daily_rows": daily_rows,
            "events": filtered_events,
            "summary": totals,
            "metrics": metrics_json,
        }
    )


@app.post("/api/activities")
@require_api_key
def api_save_activity():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    now = get_local_now(state)
    health = state["health"]
    logs = health.setdefault("daily_logs", {})
    events = health.setdefault("activity_events", [])
    action = data.get("action", "add")

    def ensure_day(d_s: str) -> dict[str, Any]:
        return logs.setdefault(
            d_s,
            {"steps": 0, "walk_km": 0.0, "distance_km": 0.0, "run_km": 0.0, "cycle_km": 0.0, "active_cal": 0, "workouts": 0},
        )

    if action == "add":
        d_str = str(data.get("date") or now.date().isoformat()).strip()[:10]
        try:
            datetime.strptime(d_str, "%Y-%m-%d")
        except ValueError:
            return jsonify({"error": "Invalid date (use YYYY-MM-DD)"}), 400
        t_raw = str(data.get("time") or now.strftime("%H:%M")).strip()[:5]
        t_str = t_raw if re.match(r"^\d{2}:\d{2}$", t_raw) else now.strftime("%H:%M")
        cat = str(data.get("category") or "run").strip().lower()
        if cat not in ("run", "cycle", "walk", "workout"):
            cat = "workout"
        dist_v = max(0.0, round(_num(data.get("distance_km")) or 0.0, 2))
        dur_v = max(0, int(_num(data.get("duration_mins")) or 0))
        steps_v = max(0, int(_num(data.get("steps")) or 0))
        title = str(data.get("title") or "").strip()[:60] or {
            "run": "Running",
            "cycle": "Cycling",
            "walk": "Walking",
            "workout": "Workout",
        }[cat]

        ev = {
            "id": new_id("act"),
            "date": d_str,
            "time": t_str,
            "category": cat,
            "title": title,
            "distance_km": dist_v,
            "duration_mins": dur_v,
            "steps": steps_v,
            "source": "Manual Log",
        }
        events.append(ev)
        health["activity_events"] = events[-300:]

        entry = ensure_day(d_str)
        if cat == "run":
            entry["run_km"] = round(float(entry.get("run_km", 0.0) or 0.0) + dist_v, 2)
        elif cat == "cycle":
            entry["cycle_km"] = round(float(entry.get("cycle_km", 0.0) or 0.0) + dist_v, 2)
        elif cat == "walk":
            entry["walk_km"] = round(float(entry.get("walk_km", 0.0) or 0.0) + dist_v, 2)
        entry["workouts"] = int(entry.get("workouts", 0) or 0) + 1
        if steps_v > 0:
            entry["steps"] = int(entry.get("steps", 0) or 0) + steps_v
        entry["updated_time"] = t_str
        health["last_sync_at"] = now.isoformat(timespec="seconds")
        health["last_sync_source"] = f"Manual Log ({title})"[:80]
    elif action == "delete":
        ev_id = data.get("id")
        target_ev = None
        remaining = []
        for ev in events:
            if isinstance(ev, dict) and ev.get("id") == ev_id and target_ev is None:
                target_ev = ev
            else:
                remaining.append(ev)
        if target_ev is None:
            return jsonify({"error": "Activity not found"}), 404
        health["activity_events"] = remaining
        d_str = str(target_ev.get("date", ""))[:10]
        if d_str in logs:
            entry = logs[d_str]
            dist_v = float(target_ev.get("distance_km", 0.0) or 0.0)
            cat = str(target_ev.get("category", "")).lower()
            if cat == "run":
                entry["run_km"] = max(0.0, round(float(entry.get("run_km", 0.0) or 0.0) - dist_v, 2))
            elif cat == "cycle":
                entry["cycle_km"] = max(0.0, round(float(entry.get("cycle_km", 0.0) or 0.0) - dist_v, 2))
            elif cat == "walk":
                entry["walk_km"] = max(0.0, round(float(entry.get("walk_km", 0.0) or 0.0) - dist_v, 2))
            entry["workouts"] = max(0, int(entry.get("workouts", 0) or 0) - 1)
            st_v = int(target_ev.get("steps", 0) or 0)
            if st_v > 0:
                entry["steps"] = max(0, int(entry.get("steps", 0) or 0) - st_v)
    else:
        return jsonify({"error": "Invalid action"}), 400

    storage.save_state(state)
    return jsonify({"ok": True})


@app.post("/api/priorities")
@require_api_key
def api_save_priorities():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    action = data.get("action")

    if action == "add":
        text = str(data.get("text", "")).strip()
        if not text:
            return jsonify({"error": "Priority text is required"}), 400
        state["priorities"].append({"id": new_id("p"), "text": text[:120], "done": False})
    elif action == "toggle":
        pid = data.get("id")
        for p in state["priorities"]:
            if p.get("id") == pid:
                p["done"] = not bool(p.get("done"))
                break
    elif action == "delete":
        pid = data.get("id")
        state["priorities"] = [p for p in state["priorities"] if p.get("id") != pid]
    elif isinstance(data.get("priorities"), list):
        cleaned = []
        for p in data["priorities"]:
            if isinstance(p, dict) and str(p.get("text", "")).strip():
                cleaned.append(
                    {
                        "id": str(p.get("id") or new_id("p")),
                        "text": str(p["text"]).strip()[:120],
                        "done": bool(p.get("done", False)),
                    }
                )
        state["priorities"] = cleaned
    else:
        return jsonify({"error": "Invalid priorities payload"}), 400

    storage.save_state(state)
    return jsonify({"ok": True, "priorities": state["priorities"]})


@app.post("/api/habits")
@require_api_key
def api_save_habits():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    today_str = get_local_now(state).date().isoformat()
    action = data.get("action")

    if action == "toggle":
        hid = data.get("id")
        for h in state["habits"]:
            if h.get("id") == hid:
                dates = set(h.get("done_dates", []))
                if today_str in dates:
                    dates.remove(today_str)
                else:
                    dates.add(today_str)
                h["done_dates"] = sorted(dates)[-90:]
                break
    elif action == "add":
        name = str(data.get("name", "")).strip()
        if not name:
            return jsonify({"error": "Habit name is required"}), 400
        state["habits"].append({"id": new_id("h"), "name": name[:60], "done_dates": []})
    elif action == "delete":
        hid = data.get("id")
        state["habits"] = [h for h in state["habits"] if h.get("id") != hid]
    else:
        return jsonify({"error": "Invalid habits action"}), 400

    storage.save_state(state)
    metrics = compute_metrics(state)
    return jsonify({"ok": True, "habits": metrics["habits"]})


@app.post("/api/goals")
@require_api_key
def api_save_goals():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    action = data.get("action")

    if action == "add":
        title = str(data.get("title", "")).strip()
        if not title:
            return jsonify({"error": "Goal title is required"}), 400
        auto_src = data.get("auto_source") or None
        if auto_src == "manual":
            auto_src = None
        cur_v = _num(data.get("current"))
        tgt_v = _num(data.get("target"))
        state["goals"].append(
            {
                "id": new_id("g"),
                "title": title[:60],
                "current": round(cur_v, 2) if cur_v is not None else 0.0,
                "target": max(0.1, round(tgt_v, 2)) if tgt_v is not None else 10.0,
                "unit": str(data.get("unit", ""))[:20],
                "auto_source": auto_src,
            }
        )
    elif action == "update":
        gid = data.get("id")
        for g in state["goals"]:
            if g.get("id") == gid:
                if data.get("title") is not None:
                    g["title"] = str(data["title"]).strip()[:60]
                if (cur_v := _num(data.get("current"))) is not None:
                    g["current"] = round(cur_v, 2)
                if (tgt_v := _num(data.get("target"))) is not None:
                    g["target"] = max(0.1, round(tgt_v, 2))
                if data.get("unit") is not None:
                    g["unit"] = str(data["unit"]).strip()[:20]
                if "auto_source" in data:
                    src = data["auto_source"]
                    g["auto_source"] = None if src in (None, "", "manual") else str(src)
                break
    elif action == "delete":
        gid = data.get("id")
        state["goals"] = [g for g in state["goals"] if g.get("id") != gid]
    else:
        return jsonify({"error": "Invalid goals action"}), 400

    storage.save_state(state)
    metrics = compute_metrics(state)
    return jsonify({"ok": True, "goals": metrics["goals"]})


@app.post("/api/vision")
@require_api_key
def api_save_vision():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    vision = state["vision"]

    if isinstance(data.get("pillars"), list):
        pillars = []
        for idx, p in enumerate(data["pillars"][:3]):
            if not isinstance(p, dict):
                continue
            stmt = str(p.get("statement", "")).strip()
            if not stmt:
                continue
            pillars.append(
                {
                    "id": str(p.get("id") or f"v{idx + 1}"),
                    "category": str(p.get("category") or "VISION").strip().upper()[:16],
                    "statement": stmt[:160],
                }
            )
        if pillars:
            vision["pillars"] = pillars

    if isinstance(data.get("quote"), dict):
        q = data["quote"]
        vision["quote"] = {
            "text": str(q.get("text", "")).strip()[:200],
            "author": str(q.get("author", "")).strip()[:60],
        }

    storage.save_state(state)
    return jsonify({"ok": True, "vision": vision})


@app.post("/api/profile")
@require_api_key
def api_save_profile():
    data = request.get_json(silent=True) or {}
    state = storage.load_state()
    profile = state["profile"]

    if data.get("title") is not None:
        profile["title"] = str(data["title"]).strip()[:40] or "KINDLE FOCUS OS"
    if data.get("theme_line") is not None:
        profile["theme_line"] = str(data["theme_line"]).strip()[:60]
    if data.get("kindle_preset") in KINDLE_PRESETS:
        profile["kindle_preset"] = data["kindle_preset"]
    if "landscape" in data:
        profile["landscape"] = bool(data["landscape"])
    if data.get("density") in ("glance", "detailed"):
        profile["density"] = data["density"]
    if (v := _num(data.get("refresh_seconds"))) is not None:
        profile["refresh_seconds"] = max(60, min(86400, int(v)))
    if (v := _num(data.get("timezone_offset_minutes"))) is not None:
        profile["timezone_offset_minutes"] = max(-720, min(840, int(v)))

    intel_changed = False
    if data.get("weather_city") is not None:
        city_q = str(data["weather_city"]).strip()[:60]
        if city_q and city_q.lower() != str(profile.get("weather_city", "")).lower():
            geo = geocode_city(city_q)
            if geo:
                profile["weather_lat"], profile["weather_lon"], profile["weather_city"] = geo
                intel_changed = True
            else:
                profile["weather_city"] = city_q
    if data.get("news_rss_url") is not None:
        new_rss = str(data["news_rss_url"]).strip()[:300]
        if new_rss and new_rss != profile.get("news_rss_url"):
            profile["news_rss_url"] = new_rss
            intel_changed = True
    if (v := _num(data.get("intel_refresh_minutes"))) is not None:
        profile["intel_refresh_minutes"] = max(15, min(1440, int(v)))
    if (v := _num(data.get("kindle_cycle_minutes"))) is not None:
        profile["kindle_cycle_minutes"] = max(15, min(1440, int(v)))

    if intel_changed:
        refresh_intel_if_needed(state, force=True)

    storage.save_state(state)
    return jsonify({"ok": True, "profile": profile})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)

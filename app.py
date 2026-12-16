import functools
import hmac
import os
import time
from datetime import datetime, timedelta
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

from intel import DEFAULT_NEWS_FEEDS, geocode_city, refresh_intel_if_needed
from renderer import KINDLE_PRESETS, render_dashboard_png
from storage import Storage, compute_metrics, get_local_now, new_id

app = Flask(__name__)
storage = Storage()

API_KEY = os.environ.get("API_KEY", "").strip()
KINDLE_TOKEN = os.environ.get("KINDLE_TOKEN", "").strip()
EFFECTIVE_API_KEY = API_KEY or "dev-kindle-key"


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


@app.get("/board.png")
def board_png():
    if not _check_kindle_token():
        return Response("Forbidden", status=403, mimetype="text/plain")
    state = storage.load_state()
    _, intel_updated = refresh_intel_if_needed(state)
    if intel_updated:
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
    metrics = compute_metrics(state)
    profile = state.get("profile", {})
    refresh_seconds = int(request.args.get("refresh", profile.get("refresh_seconds", 600)))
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


@app.get("/api/state")
@require_api_key
def api_get_state():
    state = storage.load_state()
    _, intel_updated = refresh_intel_if_needed(state)
    if intel_updated:
        storage.save_state(state)
    metrics = compute_metrics(state)
    metrics_json = {k: v for k, v in metrics.items() if k != "now"}
    return jsonify({"state": state, "metrics": metrics_json})


@app.post("/api/intel/refresh")
@require_api_key
def api_refresh_intel():
    state = storage.load_state()
    cache, _ = refresh_intel_if_needed(state, force=True)
    storage.save_state(state)
    return jsonify({"ok": True, "intel": cache})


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

    if (v := _num(data.get("steps_today"))) is not None:
        today_entry["steps"] = max(0, int(v))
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

    current_ym = today.strftime("%Y-%m")
    if (v := _num(data.get("steps_week"))) is not None:
        health["weekly_steps_override"] = {"iso_week": current_iso_week, "steps": max(0, int(v))}
    if (v := _num(data.get("steps_month"))) is not None:
        health["monthly_steps_override"] = {"ym": current_ym, "steps": max(0, int(v))}
    if (v := _num(data.get("walk_week_km"))) is not None:
        health["weekly_walk_override"] = {"iso_week": current_iso_week, "km": max(0.0, round(v, 2))}
    if (v := _num(data.get("walk_month_km"))) is not None:
        health["monthly_walk_override"] = {"ym": current_ym, "km": max(0.0, round(v, 2))}
    if (v := _num(data.get("distance_week_km"))) is not None:
        health["weekly_distance_override"] = {"iso_week": current_iso_week, "km": max(0.0, round(v, 2))}
    if (v := _num(data.get("distance_month_km"))) is not None:
        health["monthly_distance_override"] = {"ym": current_ym, "km": max(0.0, round(v, 2))}
    if (v := _num(data.get("run_week_km"))) is not None:
        health["weekly_run_override"] = {
            "iso_week": current_iso_week,
            "km": max(0.0, round(v, 2)),
        }
    if (v := _num(data.get("run_month_km"))) is not None:
        health["monthly_run_override"] = {"ym": current_ym, "km": max(0.0, round(v, 2))}
    if (v := _num(data.get("cycle_week_km"))) is not None:
        health["weekly_cycle_override"] = {"iso_week": current_iso_week, "km": max(0.0, round(v, 2))}
    if (v := _num(data.get("cycle_month_km"))) is not None:
        health["monthly_cycle_override"] = {"ym": current_ym, "km": max(0.0, round(v, 2))}
    if (v := _num(data.get("workouts_week"))) is not None:
        health["workouts_week_override"] = {
            "iso_week": current_iso_week,
            "count": max(0, int(v)),
        }
    if (v := _num(data.get("workouts_month"))) is not None:
        health["workouts_month_override"] = {"ym": current_ym, "count": max(0, int(v))}

    # Prune logs older than 60 days to keep state compact
    cutoff = (today - timedelta(days=60)).isoformat()
    health["daily_logs"] = {k: v for k, v in logs.items() if k >= cutoff}

    health["last_sync_at"] = now.isoformat(timespec="seconds")
    health["last_sync_source"] = str(data.get("source") or "iPhone Shortcut (Zepp / Apple Health)")[:80]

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
    if data.get("step_goal_daily") is not None:
        health["step_goal_daily"] = max(500, int(float(data["step_goal_daily"])))
    if data.get("run_goal_weekly_km") is not None:
        health["run_goal_weekly_km"] = max(0.5, round(float(data["run_goal_weekly_km"]), 1))
    if data.get("run_goal_monthly_km") is not None:
        health["run_goal_monthly_km"] = max(1.0, round(float(data["run_goal_monthly_km"]), 1))
    if data.get("workout_goal_weekly") is not None:
        health["workout_goal_weekly"] = max(1, int(float(data["workout_goal_weekly"])))
    if data.get("sleep_goal_hours") is not None:
        health["sleep_goal_hours"] = max(4.0, round(float(data["sleep_goal_hours"]), 1))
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
        state["goals"].append(
            {
                "id": new_id("g"),
                "title": title[:60],
                "current": float(data.get("current", 0) or 0),
                "target": max(0.1, float(data.get("target", 10) or 10)),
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
                if data.get("current") is not None:
                    g["current"] = float(data["current"])
                if data.get("target") is not None:
                    g["target"] = max(0.1, float(data["target"]))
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
    if data.get("refresh_seconds") is not None:
        profile["refresh_seconds"] = max(60, min(86400, int(data["refresh_seconds"])))
    if data.get("timezone_offset_minutes") is not None:
        profile["timezone_offset_minutes"] = max(-720, min(840, int(data["timezone_offset_minutes"])))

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
    if data.get("intel_refresh_minutes") is not None:
        profile["intel_refresh_minutes"] = max(15, min(1440, int(data["intel_refresh_minutes"])))

    if intel_changed:
        refresh_intel_if_needed(state, force=True)

    storage.save_state(state)
    return jsonify({"ok": True, "profile": profile})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)

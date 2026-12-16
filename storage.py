import copy
import json
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "data"))
SQLITE_PATH = DATA_DIR / "dashboard.db"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_local_now(state: dict[str, Any] | None = None) -> datetime:
    offset_mins = 330  # Default IST (+05:30); configurable in settings
    if state:
        offset_mins = int(state.get("profile", {}).get("timezone_offset_minutes", 330))
    return _utc_now() + timedelta(minutes=offset_mins)


def default_state() -> dict[str, Any]:
    now = _utc_now() + timedelta(minutes=330)
    today = now.date()
    d = lambda delta: (today - timedelta(days=delta)).isoformat()

    return {
        "profile": {
            "title": "KINDLE FOCUS OS",
            "theme_line": "HEALTH  •  GOALS  •  VISION",
            "timezone_offset_minutes": 330,
            "refresh_seconds": 600,
            "kindle_preset": "basic",
            "landscape": True,
            "density": "glance",
            "weather_city": "Bimbisar Nagar, Mumbai",
            "weather_lat": 19.1636,
            "weather_lon": 72.8669,
            "news_rss_url": "https://feeds.bbci.co.uk/news/world/rss.xml",
            "intel_refresh_minutes": 110,
            "kindle_cycle_minutes": 30,
        },
        "intel_cache": {
            "fetched_at": None,
            "temp_c": None,
            "weather_desc": "Clear",
            "headlines": [],
        },
        "intervals": {
            "api_key": "",
            "last_sync_at": None,
            "last_error": None,
        },
        "strava": {
            "client_id": "",
            "client_secret": "",
            "access_token": "",
            "refresh_token": "",
            "expires_at": 0,
            "athlete_name": "",
            "last_sync_at": None,
            "last_error": None,
        },
        "health": {
            "step_goal_daily": 8000,
            "run_goal_weekly_km": 15.0,
            "run_goal_monthly_km": 50.0,
            "workout_goal_weekly": 4,
            "sleep_goal_hours": 7.5,
            "last_sync_at": now.isoformat(timespec="seconds"),
            "last_sync_source": "Sample Data (Ready for Zepp/iPhone Sync)",
            "activity_events": [],
            "daily_logs": {
                d(6): {"steps": 7420, "walk_km": 5.3, "run_km": 0.0, "cycle_km": 0.0, "active_cal": 310, "sleep_hours": 7.1, "workouts": 0},
                d(5): {"steps": 9150, "walk_km": 6.4, "run_km": 3.2, "cycle_km": 12.4, "active_cal": 490, "sleep_hours": 7.5, "workouts": 2},
                d(4): {"steps": 6300, "walk_km": 4.4, "run_km": 0.0, "cycle_km": 0.0, "active_cal": 260, "sleep_hours": 6.8, "workouts": 0},
                d(3): {"steps": 10240, "walk_km": 7.2, "run_km": 4.5, "cycle_km": 0.0, "active_cal": 560, "sleep_hours": 7.8, "workouts": 1},
                d(2): {"steps": 8110, "walk_km": 5.8, "run_km": 0.0, "cycle_km": 15.0, "active_cal": 330, "sleep_hours": 7.2, "workouts": 1},
                d(1): {"steps": 4200, "walk_km": 3.0, "run_km": 4.0, "cycle_km": 0.0, "active_cal": 470, "sleep_hours": 7.4, "workouts": 1},
                d(0): {"steps": 3800, "walk_km": 2.7, "run_km": 0.0, "cycle_km": 8.5, "active_cal": 290, "sleep_hours": 7.3, "workouts": 1},
            },
        },
        "habits": [
            {"id": "h1", "name": "Run / Workout 30m", "done_dates": [d(3), d(1)]},
            {"id": "h2", "name": "Deep Work (90 min)", "done_dates": [d(4), d(3), d(2), d(1), d(0)]},
            {"id": "h3", "name": "Read 20 pages", "done_dates": [d(2), d(1), d(0)]},
            {"id": "h4", "name": "No Sugar / Clean Diet", "done_dates": [d(3), d(2), d(1)]},
        ],
        "priorities": [
            {"id": "p1", "text": "Connect iPhone Shortcuts to Zepp Health", "done": False},
            {"id": "p2", "text": "Complete 4 km evening run", "done": False},
            {"id": "p3", "text": "90m focused work block before noon", "done": True},
        ],
        "goals": [
            {"id": "g1", "title": "Weekly Running", "current": 4.0, "target": 15.0, "unit": "km", "auto_source": "run_week_km"},
            {"id": "g2", "title": "2-Day Steps Total", "current": 8000, "target": 16000, "unit": "steps", "auto_source": "steps_2_days"},
            {"id": "g3", "title": "Monthly Distance", "current": 11.7, "target": 50.0, "unit": "km", "auto_source": "run_month_km"},
            {"id": "g4", "title": "Books Read (Year)", "current": 9, "target": 12, "unit": "books", "auto_source": None},
        ],
        "vision": {
            "pillars": [
                {"id": "v1", "category": "BODY", "statement": "Run 15+ km weekly and hit 8,000+ daily steps effortlessly."},
                {"id": "v2", "category": "CRAFT", "statement": "Ship meaningful work daily with zero morning distractions."},
                {"id": "v3", "category": "MIND", "statement": "Protect sleep (7.5h+), read daily, and stay consistent."},
            ],
            "quote": {
                "text": "You do not rise to the level of your goals. You fall to the level of your systems.",
                "author": "James Clear",
            },
        },
    }


def _deep_merge(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


class Storage:
    """Persists dashboard JSON state to PostgreSQL (if DATABASE_URL is set) or SQLite."""

    def __init__(self) -> None:
        self.use_postgres = bool(DATABASE_URL)
        self._init_db()

    def _pg_connect(self):
        import psycopg

        return psycopg.connect(DATABASE_URL)

    def _sqlite_connect(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(SQLITE_PATH)

    def _init_db(self) -> None:
        if self.use_postgres:
            with self._pg_connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS kv_state (
                            id TEXT PRIMARY KEY,
                            payload TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                        """
                    )
                conn.commit()
        else:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS kv_state (
                        id TEXT PRIMARY KEY,
                        payload TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()

    def load_state(self) -> dict[str, Any]:
        row_payload = None
        if self.use_postgres:
            with self._pg_connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT payload FROM kv_state WHERE id = %s", ("main",))
                    row = cur.fetchone()
                    if row:
                        row_payload = row[0]
        else:
            with self._sqlite_connect() as conn:
                cur = conn.execute("SELECT payload FROM kv_state WHERE id = ?", ("main",))
                row = cur.fetchone()
                if row:
                    row_payload = row[0]

        if not row_payload:
            state = default_state()
            self.save_state(state)
            return state

        loaded = json.loads(row_payload)
        # Merge top-level defaults for missing keys while preserving user lists/logs
        defaults = default_state()
        for key in ("profile", "health", "vision", "intel_cache", "strava", "intervals"):
            if key not in loaded or not isinstance(loaded[key], dict):
                loaded[key] = defaults[key]
            else:
                for subk, subv in defaults[key].items():
                    loaded[key].setdefault(subk, subv)
        if not isinstance(loaded["health"].get("activity_events"), list):
            loaded["health"]["activity_events"] = []
        for key in ("habits", "priorities", "goals"):
            if key not in loaded or not isinstance(loaded[key], list):
                loaded[key] = defaults[key]
        return loaded

    def save_state(self, state: dict[str, Any]) -> dict[str, Any]:
        payload = json.dumps(state, ensure_ascii=False)
        now_iso = _utc_now().isoformat(timespec="seconds")
        if self.use_postgres:
            with self._pg_connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO kv_state (id, payload, updated_at)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (id) DO UPDATE
                        SET payload = EXCLUDED.payload, updated_at = EXCLUDED.updated_at
                        """,
                        ("main", payload, now_iso),
                    )
                conn.commit()
        else:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO kv_state (id, payload, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        payload = excluded.payload,
                        updated_at = excluded.updated_at
                    """,
                    ("main", payload, now_iso),
                )
                conn.commit()
        return state


def compute_metrics(state: dict[str, Any]) -> dict[str, Any]:
    """Compute derived weekly/2-day/monthly health stats and habit streaks from raw state."""
    now = get_local_now(state)
    today = now.date()
    yesterday = today - timedelta(days=1)
    iso_cal = today.isocalendar()
    current_iso_week = f"{iso_cal.year}-W{iso_cal.week:02d}"

    # Monday of current week
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    health = state.get("health", {})
    logs: dict[str, dict[str, Any]] = health.get("daily_logs", {})

    def day_entry(d_obj) -> dict[str, Any]:
        entry = logs.get(d_obj.isoformat(), {})
        r_km = float(entry.get("run_km", 0.0) or 0.0)
        w_km = float(entry.get("walk_km", 0.0) or 0.0)
        d_km = float(entry.get("distance_km", 0.0) or 0.0)
        if w_km <= 0 and r_km <= 0 and d_km > 0:
            w_km = d_km
        if d_km <= 0:
            d_km = w_km + r_km
        return {
            "steps": int(entry.get("steps", 0) or 0),
            "walk_km": w_km,
            "distance_km": d_km,
            "run_km": r_km,
            "cycle_km": float(entry.get("cycle_km", 0.0) or 0.0),
            "active_cal": int(entry.get("active_cal", 0) or 0),
            "sleep_hours": float(entry.get("sleep_hours", 0.0) or 0.0),
            "workouts": int(entry.get("workouts", 0) or 0),
        }

    today_data = day_entry(today)
    yesterday_data = day_entry(yesterday)
    steps_today = today_data["steps"]
    steps_yesterday = yesterday_data["steps"]
    steps_2_days = steps_today + steps_yesterday

    # 7-day rolling window (6 days ago -> today)
    last_7_days = []
    steps_7_days_total = 0
    for offset in range(6, -1, -1):
        d_obj = today - timedelta(days=offset)
        entry = day_entry(d_obj)
        steps_7_days_total += entry["steps"]
        last_7_days.append(
            {
                "date": d_obj.isoformat(),
                "label": d_obj.strftime("%a")[0],  # M, T, W...
                "day_short": d_obj.strftime("%a"),
                "steps": entry["steps"],
                "run_km": entry["run_km"],
                "cycle_km": entry["cycle_km"],
                "distance_km": entry["distance_km"],
                "is_today": offset == 0,
            }
        )

    # Parse valid daily logs once for period sums and anchored overrides
    parsed_logs: list[tuple[Any, dict[str, Any]]] = []
    for date_str, raw in logs.items():
        try:
            d_obj = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        parsed_logs.append((d_obj, raw))

    def _entry_val(raw: dict[str, Any], field: str):
        if field == "steps":
            return int(raw.get("steps", 0) or 0)
        if field == "walk_km":
            w_km = float(raw.get("walk_km", 0.0) or 0.0)
            r_km = float(raw.get("run_km", 0.0) or 0.0)
            d_km = float(raw.get("distance_km", 0.0) or 0.0)
            return w_km if (w_km > 0 or r_km > 0 or d_km <= 0) else d_km
        if field == "distance_km":
            d_km = float(raw.get("distance_km", 0.0) or 0.0)
            if d_km > 0:
                return d_km
            return _entry_val(raw, "walk_km") + float(raw.get("run_km", 0.0) or 0.0)
        if field == "run_km":
            return float(raw.get("run_km", 0.0) or 0.0)
        if field == "cycle_km":
            return float(raw.get("cycle_km", 0.0) or 0.0)
        if field == "workouts":
            return int(raw.get("workouts", 0) or 0)
        return 0

    def _sum_range(start_d, end_d, field: str, is_float: bool = False):
        total = 0.0 if is_float else 0
        for d_obj, raw in parsed_logs:
            if start_d <= d_obj <= end_d:
                total += _entry_val(raw, field)
        return round(total, 2) if is_float else int(total)

    steps_week_sum = _sum_range(week_start, today, "steps")
    steps_month_sum = _sum_range(month_start, today, "steps")
    walk_week_sum = _sum_range(week_start, today, "walk_km", is_float=True)
    walk_month_sum = _sum_range(month_start, today, "walk_km", is_float=True)
    dist_week_sum = _sum_range(week_start, today, "distance_km", is_float=True)
    dist_month_sum = _sum_range(month_start, today, "distance_km", is_float=True)
    run_week_sum = _sum_range(week_start, today, "run_km", is_float=True)
    run_month_sum = _sum_range(month_start, today, "run_km", is_float=True)
    cycle_week_sum = _sum_range(week_start, today, "cycle_km", is_float=True)
    cycle_month_sum = _sum_range(month_start, today, "cycle_km", is_float=True)
    workouts_week_sum = _sum_range(week_start, today, "workouts")
    workouts_month_sum = _sum_range(month_start, today, "workouts")

    current_ym = today.strftime("%Y-%m")

    def _override_val(key: str, period_key: str, period_val: str, period_start, val_key: str, field: str, base_val):
        ov = health.get(key) or {}
        if ov.get(period_key) == period_val and ov.get(val_key) is not None:
            is_float = isinstance(base_val, float)
            ov_val = float(ov[val_key]) if is_float else int(ov[val_key])
            anchor_str = ov.get("anchor_date")
            if anchor_str:
                try:
                    anchor_d = datetime.strptime(anchor_str, "%Y-%m-%d").date()
                except ValueError:
                    anchor_d = None
                if anchor_d and period_start <= anchor_d <= today:
                    raw_anchor = logs.get(anchor_str, {})
                    anchor_now = _entry_val(raw_anchor, field)
                    anchor_base = float(ov.get("anchor_today", 0) or 0) if is_float else int(ov.get("anchor_today", 0) or 0)
                    delta_today = max(0.0 if is_float else 0, anchor_now - anchor_base)
                    after_sum = _sum_range(anchor_d + timedelta(days=1), today, field, is_float=is_float)
                    total = ov_val + delta_today + after_sum
                    return round(total, 2) if is_float else int(total)
                return round(ov_val, 2) if is_float else int(ov_val)
            return max(base_val, ov_val)
        return base_val

    steps_week = _override_val("weekly_steps_override", "iso_week", current_iso_week, week_start, "steps", "steps", steps_week_sum)
    steps_month = _override_val("monthly_steps_override", "ym", current_ym, month_start, "steps", "steps", max(steps_month_sum, steps_week))
    walk_week_km = _override_val("weekly_walk_override", "iso_week", current_iso_week, week_start, "km", "walk_km", walk_week_sum)
    walk_month_km = _override_val("monthly_walk_override", "ym", current_ym, month_start, "km", "walk_km", max(walk_month_sum, walk_week_km))
    run_week_km = _override_val("weekly_run_override", "iso_week", current_iso_week, week_start, "km", "run_km", run_week_sum)
    run_month_km = _override_val("monthly_run_override", "ym", current_ym, month_start, "km", "run_km", max(run_month_sum, run_week_km))
    dist_week_km = _override_val("weekly_distance_override", "iso_week", current_iso_week, week_start, "km", "distance_km", max(dist_week_sum, walk_week_km + run_week_km))
    dist_month_km = _override_val("monthly_distance_override", "ym", current_ym, month_start, "km", "distance_km", max(dist_month_sum, dist_week_km, walk_month_km + run_month_km))
    cycle_week_km = _override_val("weekly_cycle_override", "iso_week", current_iso_week, week_start, "km", "cycle_km", cycle_week_sum)
    cycle_month_km = _override_val("monthly_cycle_override", "ym", current_ym, month_start, "km", "cycle_km", max(cycle_month_sum, cycle_week_km))
    workouts_week = _override_val("workouts_week_override", "iso_week", current_iso_week, week_start, "count", "workouts", workouts_week_sum)
    workouts_month = _override_val("workouts_month_override", "ym", current_ym, month_start, "count", "workouts", max(workouts_month_sum, workouts_week))

    # Latest non-zero sleep
    sleep_hours = today_data["sleep_hours"] or yesterday_data["sleep_hours"]

    # Habit streaks
    habits_computed = []
    for h in state.get("habits", []):
        done_set = set(h.get("done_dates", []))
        done_today = today.isoformat() in done_set
        streak = 0
        cursor = today if done_today else yesterday
        while cursor.isoformat() in done_set:
            streak += 1
            cursor -= timedelta(days=1)
        habits_computed.append(
            {
                "id": h.get("id", ""),
                "name": h.get("name", ""),
                "done_today": done_today,
                "streak": streak,
            }
        )

    # Auto-resolve goal values
    auto_map = {
        "walk_week_km": round(walk_week_km, 1),
        "walk_month_km": round(walk_month_km, 1),
        "run_week_km": round(run_week_km, 1),
        "run_month_km": round(run_month_km, 1),
        "distance_week_km": round(dist_week_km, 1),
        "distance_month_km": round(dist_month_km, 1),
        "cycle_week_km": round(cycle_week_km, 1),
        "cycle_month_km": round(cycle_month_km, 1),
        "steps_today": steps_today,
        "steps_2_days": steps_2_days,
        "steps_week": steps_week,
        "steps_month": steps_month,
        "steps_7_days": steps_7_days_total,
        "workouts_week": workouts_week,
        "workouts_month": workouts_month,
    }
    goals_computed = []
    for g in state.get("goals", []):
        src = g.get("auto_source")
        current = auto_map[src] if src in auto_map else g.get("current", 0)
        target = float(g.get("target", 1) or 1)
        pct = max(0, min(100, int(round((float(current) / target) * 100)))) if target > 0 else 0
        goals_computed.append(
            {
                "id": g.get("id", ""),
                "title": g.get("title", ""),
                "current": current,
                "target": g.get("target", 1),
                "unit": g.get("unit", ""),
                "auto_source": src,
                "pct": pct,
            }
        )

    # Format sync timestamp cleanly
    sync_display = "Never"
    sync_short = "Never"
    raw_sync = health.get("last_sync_at")
    if raw_sync:
        try:
            dt = datetime.fromisoformat(raw_sync)
            sync_display = dt.strftime("%b %d, %I:%M %p").replace(" 0", " ")
            sync_short = dt.strftime("%I:%M %p").lstrip("0")
        except ValueError:
            sync_display = str(raw_sync)
            sync_short = sync_display

    cycle_mins = int(state.get("profile", {}).get("kindle_cycle_minutes", 120) or 120)
    next_dt = now + timedelta(minutes=cycle_mins)

    bat_raw = health.get("kindle_battery") or {}
    bat_pct = bat_raw.get("pct")
    bat_days = None
    bat_label = "BAT --"
    if bat_pct is not None:
        pct_i = max(0, min(100, int(bat_pct)))
        samples = bat_raw.get("samples") or []
        rate_per_day = 10.0  # Conservative default (~10 days per 100% on 30-min wakes)
        if len(samples) >= 2:
            s0, s1 = samples[0], samples[-1]
            hrs = max(0.0, (float(s1.get("ts", 0)) - float(s0.get("ts", 0))) / 3600.0)
            drop = int(s0.get("pct", pct_i)) - int(s1.get("pct", pct_i))
            if hrs >= 4.0 and drop >= 2:
                rate_per_day = max(1.5, min(60.0, (drop / hrs) * 24.0))
        bat_days = round(max(0.2, pct_i / rate_per_day), 1)
        days_txt = f"~{int(round(bat_days))}d" if bat_days >= 2.0 else f"~{bat_days:.1f}d"
        bat_label = f"{pct_i}% ({days_txt})" if pct_i > 15 else f"{pct_i}% CHARGE!"
    else:
        pct_i = None

    return {
        "now": now,
        "kindle_battery": {"pct": pct_i, "days_left": bat_days, "label": bat_label},
        "today_str": today.isoformat(),
        "date_display": now.strftime("%a, %b %d, %Y").upper(),
        "date_short": now.strftime("%a, %b %d").upper(),
        "time_display": now.strftime("%I:%M %p").lstrip("0"),
        "next_refresh_display": next_dt.strftime("%I:%M %p").lstrip("0"),
        "sync_display": sync_display,
        "sync_short": sync_short,
        "steps_today": steps_today,
        "steps_yesterday": steps_yesterday,
        "steps_2_days": steps_2_days,
        "steps_week": steps_week,
        "steps_month": steps_month,
        "steps_7_days_total": steps_7_days_total,
        "steps_7_days_avg": int(round(steps_7_days_total / 7)),
        "step_goal_daily": int(health.get("step_goal_daily", 8000)),
        "last_7_days": last_7_days,
        "walk_today_km": round(today_data["walk_km"], 1),
        "walk_week_km": round(walk_week_km, 1),
        "walk_month_km": round(walk_month_km, 1),
        "distance_today_km": round(today_data["distance_km"], 1),
        "distance_week_km": round(dist_week_km, 1),
        "distance_month_km": round(dist_month_km, 1),
        "run_today_km": round(today_data["run_km"], 1),
        "run_week_km": round(run_week_km, 1),
        "run_goal_weekly_km": float(health.get("run_goal_weekly_km", 15.0)),
        "run_month_km": round(run_month_km, 1),
        "run_goal_monthly_km": float(health.get("run_goal_monthly_km", 50.0)),
        "cycle_today_km": round(today_data["cycle_km"], 1),
        "cycle_week_km": round(cycle_week_km, 1),
        "cycle_month_km": round(cycle_month_km, 1),
        "workouts_today": today_data["workouts"],
        "workouts_week": workouts_week,
        "workouts_month": workouts_month,
        "workout_goal_weekly": int(health.get("workout_goal_weekly", 4)),
        "active_cal_today": today_data["active_cal"],
        "sleep_hours": round(sleep_hours, 1),
        "sleep_goal_hours": float(health.get("sleep_goal_hours", 7.5)),
        "habits": habits_computed,
        "priorities": state.get("priorities", []),
        "goals": goals_computed,
        "vision": state.get("vision", {}),
        "profile": state.get("profile", {}),
        "intel": state.get("intel_cache", {}),
    }


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"

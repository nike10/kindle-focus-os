import base64
import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from storage import get_local_now
from strava import apply_activities_to_state

INTERVALS_BASE = "https://intervals.icu/api/v1/athlete/0"


def _basic_get(url: str, api_key: str, timeout: int = 12) -> Any:
    token = base64.b64encode(f"API_KEY:{api_key}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Basic {token}",
            "User-Agent": "KindleFocusOS/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def sync_intervals_if_needed(
    state: dict[str, Any], force: bool = False, min_interval_minutes: int = 50
) -> tuple[bool, str]:
    """Pull past 45 days of Zepp workouts & steps from Intervals.icu (100% free API)."""
    cfg = state.get("intervals") or {}
    api_key = str(cfg.get("api_key", "")).strip()
    if not api_key:
        return False, "Intervals.icu API key not set"

    now_utc = datetime.now(timezone.utc)
    if not force and cfg.get("last_sync_at"):
        try:
            last_dt = datetime.fromisoformat(str(cfg["last_sync_at"]))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            if (now_utc - last_dt).total_seconds() < min_interval_minutes * 60:
                return False, "Cached"
        except ValueError:
            pass

    try:
        local_today = get_local_now(state).date()
        oldest = (local_today - timedelta(days=45)).isoformat()
        newest = local_today.isoformat()

        # 1. Activities (Run, Ride, Walk, Workouts)
        acts_url = f"{INTERVALS_BASE}/activities?oldest={oldest}&newest={newest}"
        raw_acts = _basic_get(acts_url, api_key)
        activities = []
        if isinstance(raw_acts, list):
            for a in raw_acts:
                if not isinstance(a, dict):
                    continue
                # Skip Strava-sourced stubs if empty; direct Zepp uploads have real type/distance
                if a.get("source") == "STRAVA" and not a.get("distance") and not a.get("type"):
                    continue
                activities.append(
                    {
                        "id": a.get("id") or "",
                        "name": a.get("name") or "",
                        "start_date_local": a.get("start_date_local") or a.get("start_date") or "",
                        "sport_type": a.get("type") or a.get("sport_type") or "",
                        "distance": a.get("distance") or 0.0,
                        "moving_time": a.get("moving_time") or a.get("elapsed_time") or 0,
                        "source_name": "Intervals.icu",
                    }
                )
        used = 0
        if activities:
            used = apply_activities_to_state(state, activities, preserve_overrides=True)

        # 2. Wellness (Steps) - merge cleanly without overwriting higher Shortcut counts for today
        well_url = f"{INTERVALS_BASE}/wellness?oldest={oldest}&newest={newest}"
        raw_well = _basic_get(well_url, api_key)
        logs = state.setdefault("health", {}).setdefault("daily_logs", {})
        steps_days = 0
        if isinstance(raw_well, list):
            for w in raw_well:
                if not isinstance(w, dict) or not w.get("id"):
                    continue
                d_str = str(w["id"])[:10]
                st = w.get("steps")
                if st is not None and int(float(st)) > 0:
                    entry = logs.setdefault(
                        d_str,
                        {"steps": 0, "walk_km": 0.0, "distance_km": 0.0, "run_km": 0.0, "cycle_km": 0.0, "active_cal": 0, "workouts": 0},
                    )
                    val = int(float(st))
                    # Keep whichever is higher on today so iPhone Shortcut & Intervals never clobber each other
                    if d_str == newest:
                        entry["steps"] = max(int(entry.get("steps", 0) or 0), val)
                    else:
                        entry["steps"] = val
                    steps_days += 1

        state["health"]["last_sync_at"] = get_local_now(state).isoformat(timespec="seconds")
        state["health"]["last_sync_source"] = "Intervals.icu (Zepp)"
        cfg["last_sync_at"] = now_utc.isoformat(timespec="seconds")
        cfg["last_error"] = None
        return True, f"Synced {used} workouts & {steps_days} step days"
    except Exception as exc:
        cfg["last_error"] = str(exc)[:160]
        return False, str(exc)

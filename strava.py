import json
import secrets
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from storage import get_local_now

STRAVA_AUTH_URL = "https://www.strava.com/oauth/authorize"
STRAVA_TOKEN_URL = "https://www.strava.com/oauth/token"
STRAVA_ACTIVITIES_URL = "https://www.strava.com/api/v3/athlete/activities"

RUN_TYPES = {"Run", "TrailRun", "VirtualRun", "Treadmill", "IndoorRun"}
CYCLE_TYPES = {"Ride", "VirtualRide", "EBikeRide", "GravelRide", "MountainBikeRide", "Handcycle"}
WALK_TYPES = {"Walk", "Hike"}


def _post_form(url: str, params: dict[str, Any], timeout: int = 12) -> dict[str, Any]:
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "KindleFocusOS/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def _get_json(url: str, access_token: str, timeout: int = 12) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "User-Agent": "KindleFocusOS/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def build_authorize_url(state: dict[str, Any], redirect_uri: str) -> str:
    strava = state.setdefault("strava", {})
    client_id = str(strava.get("client_id", "")).strip()
    oauth_state = secrets.token_urlsafe(16)
    strava["oauth_state"] = oauth_state
    qs = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "approval_prompt": "force",
            "scope": "activity:read_all",
            "state": oauth_state,
        }
    )
    return f"{STRAVA_AUTH_URL}?{qs}"


def exchange_code(state: dict[str, Any], code: str) -> dict[str, Any]:
    strava = state.setdefault("strava", {})
    payload = _post_form(
        STRAVA_TOKEN_URL,
        {
            "client_id": str(strava.get("client_id", "")).strip(),
            "client_secret": str(strava.get("client_secret", "")).strip(),
            "code": code,
            "grant_type": "authorization_code",
        },
    )
    strava["access_token"] = payload["access_token"]
    strava["refresh_token"] = payload["refresh_token"]
    strava["expires_at"] = int(payload.get("expires_at", 0) or 0)
    athlete = payload.get("athlete") or {}
    full_name = f"{athlete.get('firstname', '')} {athlete.get('lastname', '')}".strip()
    strava["athlete_name"] = full_name or athlete.get("username") or "Connected"
    strava.pop("oauth_state", None)
    return strava


def ensure_fresh_token(state: dict[str, Any]) -> str | None:
    strava = state.get("strava") or {}
    refresh_tok = str(strava.get("refresh_token", "")).strip()
    client_id = str(strava.get("client_id", "")).strip()
    client_secret = str(strava.get("client_secret", "")).strip()
    if not (refresh_tok and client_id and client_secret):
        return None

    expires_at = int(strava.get("expires_at", 0) or 0)
    if strava.get("access_token") and time.time() < (expires_at - 120):
        return str(strava["access_token"])

    payload = _post_form(
        STRAVA_TOKEN_URL,
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_tok,
            "grant_type": "refresh_token",
        },
    )
    strava["access_token"] = payload["access_token"]
    strava["refresh_token"] = payload.get("refresh_token", refresh_tok)
    strava["expires_at"] = int(payload.get("expires_at", 0) or 0)
    return str(strava["access_token"])


def apply_activities_to_state(
    state: dict[str, Any], activities: list[dict[str, Any]], preserve_overrides: bool = False
) -> int:
    """Aggregate activities by local date into health.daily_logs without erasing steps."""
    now = get_local_now(state)
    today = now.date()
    cutoff_date = today - timedelta(days=60)
    cutoff_str = cutoff_date.isoformat()

    health = state.setdefault("health", {})
    logs: dict[str, dict[str, Any]] = health.setdefault("daily_logs", {})

    per_day: dict[str, dict[str, Any]] = {}
    synced_events: list[dict[str, Any]] = []
    synced_sources: set[str] = set()
    count_used = 0
    for idx, act in enumerate(activities):
        start_local = str(act.get("start_date_local") or act.get("start_date") or "")
        if len(start_local) < 10:
            continue
        d_str = start_local[:10]
        if d_str < cutoff_str:
            continue
        t_str = start_local[11:16] if len(start_local) >= 16 and start_local[10] in ("T", " ") else "00:00"

        sport = str(act.get("sport_type") or act.get("type") or "")
        dist_km = float(act.get("distance", 0.0) or 0.0) / 1000.0
        dur_mins = max(0, int(round(float(act.get("moving_time") or act.get("elapsed_time") or 0) / 60.0)))
        src_name = str(act.get("source_name") or "Strava")
        synced_sources.add(src_name)
        bucket = per_day.setdefault(d_str, {"walk_km": 0.0, "run_km": 0.0, "cycle_km": 0.0, "workouts": 0})

        if sport in RUN_TYPES:
            bucket["run_km"] += dist_km
            bucket["workouts"] += 1
            count_used += 1
            cat = "run"
        elif sport in CYCLE_TYPES:
            bucket["cycle_km"] += dist_km
            bucket["workouts"] += 1
            count_used += 1
            cat = "cycle"
        elif sport in WALK_TYPES:
            bucket["walk_km"] += dist_km
            bucket["workouts"] += 1
            count_used += 1
            cat = "walk"
        else:
            # Other recorded workouts (strength, yoga, swimming, etc.)
            bucket["workouts"] += 1
            count_used += 1
            cat = "workout"

        ext_id = str(act.get("id") or f"{src_name}_{d_str}_{t_str}_{idx}")
        synced_events.append(
            {
                "id": f"ext_{ext_id}",
                "date": d_str,
                "time": t_str,
                "category": cat,
                "title": str(act.get("name") or sport or cat.title())[:60],
                "distance_km": round(dist_km, 2),
                "duration_mins": dur_mins,
                "steps": 0,
                "source": src_name,
            }
        )

    if count_used == 0 and preserve_overrides:
        return 0

    existing_events = [
        ev for ev in (health.get("activity_events") or [])
        if isinstance(ev, dict) and str(ev.get("source", "")) not in synced_sources and str(ev.get("date", "")) >= cutoff_str
    ]
    health["activity_events"] = (existing_events + synced_events)[-300:]

    if not preserve_overrides:
        for d_str, entry in logs.items():
            if d_str >= cutoff_str:
                entry["run_km"] = 0.0
                entry["cycle_km"] = 0.0
                entry["walk_km"] = 0.0
                entry["workouts"] = 0

    for d_str, b in per_day.items():
        entry = logs.setdefault(
            d_str,
            {"steps": 0, "walk_km": 0.0, "distance_km": 0.0, "run_km": 0.0, "cycle_km": 0.0, "active_cal": 0, "workouts": 0},
        )
        entry["walk_km"] = round(b["walk_km"], 2)
        entry["run_km"] = round(b["run_km"], 2)
        entry["cycle_km"] = round(b["cycle_km"], 2)
        entry["workouts"] = int(b["workouts"])

    if not preserve_overrides:
        for k in (
            "weekly_walk_override",
            "monthly_walk_override",
            "weekly_run_override",
            "monthly_run_override",
            "weekly_cycle_override",
            "monthly_cycle_override",
            "workouts_week_override",
            "workouts_month_override",
        ):
            health.pop(k, None)

    health["last_sync_at"] = now.isoformat(timespec="seconds")
    health["last_sync_source"] = "Strava + Zepp"
    return count_used


def sync_strava_if_needed(state: dict[str, Any], force: bool = False, min_interval_minutes: int = 50) -> tuple[bool, str]:
    """Pull up to last 60 days of Strava workouts if connected and interval elapsed."""
    strava = state.get("strava") or {}
    if not strava.get("refresh_token"):
        return False, "Strava not connected"

    now_utc = datetime.now(timezone.utc)
    if not force and strava.get("last_sync_at"):
        try:
            last_dt = datetime.fromisoformat(strava["last_sync_at"])
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            if (now_utc - last_dt).total_seconds() < min_interval_minutes * 60:
                return False, "Cached"
        except ValueError:
            pass

    try:
        token = ensure_fresh_token(state)
        if not token:
            return False, "Missing Strava credentials"

        after_epoch = int((now_utc - timedelta(days=45)).timestamp())
        all_acts: list[dict[str, Any]] = []
        for page in (1, 2):
            url = f"{STRAVA_ACTIVITIES_URL}?after={after_epoch}&per_page=100&page={page}"
            batch = _get_json(url, token)
            if not isinstance(batch, list) or not batch:
                break
            all_acts.extend(batch)
            if len(batch) < 100:
                break

        used = apply_activities_to_state(state, all_acts)
        strava["last_sync_at"] = now_utc.isoformat(timespec="seconds")
        strava["last_error"] = None
        return True, f"Synced {used} workouts from Strava"
    except Exception as exc:
        strava["last_error"] = str(exc)[:160]
        return False, str(exc)

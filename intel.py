import html
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

WMO_CODES: dict[int, str] = {
    0: "Clear",
    1: "Mostly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Fog",
    51: "Light Drizzle",
    53: "Drizzle",
    55: "Heavy Drizzle",
    61: "Light Rain",
    63: "Rain",
    65: "Heavy Rain",
    71: "Light Snow",
    73: "Snow",
    75: "Heavy Snow",
    80: "Showers",
    81: "Showers",
    82: "Heavy Showers",
    95: "Thunderstorm",
    96: "Storm",
    99: "Storm",
}

DEFAULT_NEWS_FEEDS: list[tuple[str, str]] = [
    ("BBC World (Global)", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC Tech", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ("Google News (Top)", "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"),
    ("Hacker News (Top)", "https://hnrss.org/frontpage?count=5"),
]


def _http_get_json(url: str, timeout: int = 8) -> dict[str, Any]:
    import json

    req = urllib.request.Request(url, headers={"User-Agent": "KindleFocusOS/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def _http_get_text(url: str, timeout: int = 8) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "KindleFocusOS/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "ignore")


def geocode_city(city: str) -> tuple[float, float, str] | None:
    """Resolve a city name to (lat, lon, resolved_name) via Open-Meteo Geocoding."""
    q = urllib.parse.quote(city.strip())
    if not q:
        return None
    try:
        data = _http_get_json(
            f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1&language=en&format=json"
        )
        results = data.get("results") or []
        if not results:
            return None
        r = results[0]
        label = r.get("name", city)
        if r.get("country_code"):
            label = f"{label}, {r['country_code']}"
        return float(r["latitude"]), float(r["longitude"]), label
    except Exception:
        return None


def fetch_weather(lat: float, lon: float) -> dict[str, Any] | None:
    """Fetch current temperature & condition from Open-Meteo (free, no key)."""
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,weather_code&timezone=auto"
        )
        data = _http_get_json(url)
        cur = data.get("current") or {}
        if "temperature_2m" not in cur:
            return None
        code = int(cur.get("weather_code", 0) or 0)
        return {
            "temp_c": round(float(cur["temperature_2m"])),
            "weather_desc": WMO_CODES.get(code, "Clear"),
        }
    except Exception:
        return None


def fetch_news(rss_url: str, limit: int = 4) -> list[str] | None:
    """Fetch concise top headlines from an RSS/Atom feed."""
    try:
        raw = _http_get_text(rss_url)
        root = ET.fromstring(raw)
        titles: list[str] = []

        # Standard RSS <item><title>
        for item in root.findall(".//item"):
            t_el = item.find("title")
            if t_el is not None and t_el.text:
                clean = html.unescape(re.sub(r"<[^>]+>", "", t_el.text)).strip()
                clean = re.sub(r"\s+", " ", clean)
                # Trim trailing " - Publisher" on Google News for cleaner E-Ink readability
                if "news.google.com" in rss_url and " - " in clean:
                    clean = clean.rsplit(" - ", 1)[0].strip()
                if clean and clean not in titles:
                    titles.append(clean)
            if len(titles) >= limit:
                break

        # Atom <entry><title> fallback
        if not titles:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//atom:entry", ns) or root.findall(".//entry"):
                t_el = entry.find("atom:title", ns) or entry.find("title")
                if t_el is not None and t_el.text:
                    clean = html.unescape(re.sub(r"<[^>]+>", "", t_el.text)).strip()
                    if clean and clean not in titles:
                        titles.append(clean)
                if len(titles) >= limit:
                    break

        return titles if titles else None
    except Exception:
        return None


def refresh_intel_if_needed(state: dict[str, Any], force: bool = False) -> tuple[dict[str, Any], bool]:
    """
    Return cached weather + important news, refreshing automatically every
    `intel_refresh_minutes` (default 150 mins = 2.5 hours).
    Returns (intel_cache, was_updated).
    """
    profile = state.setdefault("profile", {})
    cache = state.setdefault(
        "intel_cache",
        {
            "fetched_at": None,
            "temp_c": None,
            "weather_desc": "N/A",
            "headlines": [],
        },
    )

    interval_mins = max(15, int(profile.get("intel_refresh_minutes", 150) or 150))
    now_utc = datetime.now(timezone.utc)

    needs_refresh = force or not cache.get("fetched_at")
    if not needs_refresh and cache.get("fetched_at"):
        try:
            last_dt = datetime.fromisoformat(cache["fetched_at"])
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            age_secs = (now_utc - last_dt).total_seconds()
            if age_secs >= interval_mins * 60:
                needs_refresh = True
        except ValueError:
            needs_refresh = True

    if not needs_refresh:
        return cache, False

    lat = float(profile.get("weather_lat", 28.6139) or 28.6139)
    lon = float(profile.get("weather_lon", 77.2090) or 77.2090)
    rss_url = str(profile.get("news_rss_url") or DEFAULT_NEWS_FEEDS[0][1]).strip()

    updated = False
    w = fetch_weather(lat, lon)
    if w:
        cache["temp_c"] = w["temp_c"]
        cache["weather_desc"] = w["weather_desc"]
        updated = True

    headlines = fetch_news(rss_url, limit=4)
    if headlines:
        cache["headlines"] = headlines
        updated = True

    if updated:
        cache["fetched_at"] = now_utc.isoformat(timespec="seconds")

    return cache, updated

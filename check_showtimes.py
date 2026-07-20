# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "requests",
# ]
# ///
"""
Poll BookMyShow showtimes for a single event/date, diff against state.json,
and notify on Telegram when new theaters or showtimes appear.

Run with:
    cp .env.example .env   # fill in secrets locally
    uv run check_showtimes.py
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

BASE_URL = "https://in.bookmyshow.com/api/movies-data/v4/showtimes-by-event/primary-dynamic"
STATE_PATH = Path("state.json")
ENV_PATH = Path(".env")

# --- Config: adjust these for the specific movie/format/date/region you want ---
EVENT_CODE = "ET00447840"   # Spider-Man: Brand New Day - English 2D
DATE_CODE = "20260730"      # explicit date, so we're not relying on "defaults to next available"
REGION_CODE = "BANG"        # Bengaluru
LAT = "12.971599"
LON = "77.594563"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Referer": (
        f"https://in.bookmyshow.com/movies/bengaluru/spider-man-brand-new-day/"
        f"buytickets/{EVENT_CODE}/{DATE_CODE}"
    ),
    "x-region-code": REGION_CODE,
    "x-subregion-code": "BANG",
}


def load_env_file(path):
    """Load KEY=VALUE lines from path into os.environ (does not override existing vars)."""
    if not path.is_file():
        return
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line.removeprefix("export ").strip()
            key, sep, value = line.partition("=")
            if not sep:
                continue
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)


def fetch_showtimes():
    params = {
        "eventCode": EVENT_CODE,
        "dateCode": DATE_CODE,
        "isDesktop": "true",
        "regionCode": REGION_CODE,
        "xLocationShared": "false",
        "memberId": "",
        "lsId": "",
        "subCode": "",
        "lat": LAT,
        "lon": LON,
    }
    resp = requests.get(BASE_URL, params=params, headers=HEADERS, timeout=15)
    print(f"Status code: {resp.status_code}", file=sys.stderr)
    resp.raise_for_status()
    return resp.json()


def extract_venues(payload):
    """
    Walk showtimeWidgets -> groupList -> venueGroup -> venue-card entries.
    Returns a list of (venue_code, venue_name, [ (showtime_title, session_id), ... ]).
    """
    venues = []
    widgets = payload.get("data", {}).get("showtimeWidgets", [])
    for widget in widgets:
        if widget.get("type") != "groupList":
            continue
        for group in widget.get("data", []):
            for card in group.get("data", []):
                if card.get("type") != "venue-card":
                    continue
                extra = card.get("additionalData", {})
                venue_code = extra.get("venueCode")
                venue_name = extra.get("venueName")
                shows = [
                    (st.get("title"), st.get("additionalData", {}).get("sessionId"))
                    for st in card.get("showtimes", [])
                ]
                venues.append((venue_code, venue_name, shows))
    return venues


def venues_to_snapshot(venues):
    """Build venues map keyed by venueCode with sessionId -> title."""
    snapshot = {}
    for venue_code, venue_name, shows in venues:
        if not venue_code:
            continue
        showtimes = {}
        for title, session_id in shows:
            if not session_id:
                continue
            showtimes[str(session_id)] = title or ""
        if showtimes:
            snapshot[venue_code] = {
                "venueName": venue_name or venue_code,
                "showtimes": showtimes,
            }
    return snapshot


def build_state(venues_map):
    return {
        "eventCode": EVENT_CODE,
        "dateCode": DATE_CODE,
        "venues": venues_map,
    }


def load_state(path):
    if not path.is_file():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Warning: could not read {path}: {exc}", file=sys.stderr)
        return None
    venues = data.get("venues")
    if not venues:
        return None
    return data


def save_state(path, state):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
        f.write("\n")


def state_matches_config(state):
    return (
        state.get("eventCode") == EVENT_CODE
        and state.get("dateCode") == DATE_CODE
    )


def find_changes(old_venues, new_venues):
    """
    Compare venue maps. Returns list of dicts:
      kind "venue" — new theater (includes all showtimes)
      kind "showtime" — new session at an existing theater
    """
    changes = []
    for venue_code, venue_data in new_venues.items():
        venue_name = venue_data.get("venueName", venue_code)
        new_showtimes = venue_data.get("showtimes", {})
        if venue_code not in old_venues:
            for session_id, title in new_showtimes.items():
                changes.append(
                    {
                        "kind": "venue",
                        "venue_code": venue_code,
                        "venue_name": venue_name,
                        "session_id": session_id,
                        "title": title,
                    }
                )
            continue
        old_showtimes = old_venues[venue_code].get("showtimes", {})
        for session_id, title in new_showtimes.items():
            if session_id not in old_showtimes:
                changes.append(
                    {
                        "kind": "showtime",
                        "venue_code": venue_code,
                        "venue_name": venue_name,
                        "session_id": session_id,
                        "title": title,
                    }
                )
    return changes


def format_date_code(date_code):
    try:
        dt = datetime.strptime(date_code, "%Y%m%d")
        return dt.strftime("%d %b %Y")
    except ValueError:
        return date_code


def format_notification(changes, date_code):
    date_label = format_date_code(date_code)
    lines = [f"New showtimes on BookMyShow ({date_label}):", ""]
    by_venue = {}
    for ch in changes:
        key = ch["venue_code"]
        by_venue.setdefault(
            key,
            {"name": ch["venue_name"], "items": [], "is_new_venue": False},
        )
        if ch["kind"] == "venue":
            by_venue[key]["is_new_venue"] = True
        by_venue[key]["items"].append((ch["title"], ch["session_id"]))

    for venue_code, info in by_venue.items():
        prefix = "New theater" if info["is_new_venue"] else "New showtime"
        lines.append(f"{prefix}: {info['name']} ({venue_code})")
        for title, session_id in info["items"]:
            lines.append(f"  • {title or session_id}")
        lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def send_telegram(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print(
            "Telegram not sent: TELEGRAM_BOT_TOKEN and/or TELEGRAM_CHAT_ID not set",
            file=sys.stderr,
        )
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": text},
            timeout=15,
        )
    except requests.RequestException as exc:
        print(f"Telegram request failed: {exc}", file=sys.stderr)
        return False

    if resp.status_code != 200:
        body = resp.text[:500]
        print(
            f"Telegram API error: HTTP {resp.status_code}: {body}",
            file=sys.stderr,
        )
        return False

    print("Telegram notification sent.", file=sys.stderr)
    return True


def print_venues(venues):
    print(f"\nFound {len(venues)} venue(s) with showtimes:\n")
    for code, name, shows in venues:
        print(f"- {name} ({code})")
        for title, session_id in shows:
            print(f"    {title}  [session {session_id}]")


def main():
    load_env_file(ENV_PATH)

    try:
        payload = fetch_showtimes()
    except requests.RequestException as exc:
        print(f"Failed to fetch showtimes: {exc}", file=sys.stderr)
        sys.exit(1)

    with open("last_response.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print("Full response saved to last_response.json", file=sys.stderr)

    venues = extract_venues(payload)
    print_venues(venues)

    if not venues:
        print(
            "No venues found — either nothing's open yet, or the response shape changed.",
            file=sys.stderr,
        )

    current_map = venues_to_snapshot(venues)
    current_state = build_state(current_map)
    previous = load_state(STATE_PATH)

    is_baseline = (
        previous is None
        or not previous.get("venues")
        or not state_matches_config(previous)
    )

    if is_baseline:
        save_state(STATE_PATH, current_state)
        print(
            f"Baseline saved to {STATE_PATH} ({len(current_map)} venue(s)); no notification.",
            file=sys.stderr,
        )
        return

    changes = find_changes(previous["venues"], current_map)
    if not changes:
        print("No new venues or showtimes.", file=sys.stderr)
        return

    message = format_notification(changes, DATE_CODE)
    print(message)
    send_telegram(message)
    save_state(STATE_PATH, current_state)
    print(f"Updated {STATE_PATH} after detected changes.", file=sys.stderr)


if __name__ == "__main__":
    main()

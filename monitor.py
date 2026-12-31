#!/usr/bin/env python3
"""
LCSD SmartPLAY Tennis Court Availability Monitor -> Discord Webhook.

Uses the official Hong Kong DATA.GOV.HK Open Data API (updated every 5 minutes):
https://data.smartplay.lcsd.gov.hk/rest/cms/api/v1/publ/contents/open-data/tennis/file
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

OPEN_DATA_URL = (
    "https://data.smartplay.lcsd.gov.hk/rest/cms/api/v1/publ/contents/open-data/tennis/file"
)
DEFAULT_BOOKING_URL = "https://www.smartplay.lcsd.gov.hk/home"
HKT = timezone(timedelta(hours=8))

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

WEEKDAY_ALIASES = {
    "mon": 0, "monday": 0,
    "tue": 1, "tues": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
    "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}


def fetch_tennis_data(timeout: int = 20) -> list[dict[str, Any]]:
    """Fetch live tennis court availability JSON from LCSD Open Data API."""
    req = urllib.request.Request(OPEN_DATA_URL, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError(f"Unexpected API response type: {type(data)}")
    return data


def load_config(config_path: Path) -> dict[str, Any]:
    """Load configuration from JSON file, with env var overrides."""
    config: dict[str, Any] = {
        "discord_webhook_url": "",
        "booking_url": DEFAULT_BOOKING_URL,
        "venues": [],
        "districts": [],
        "dates": [],
        "days_of_week": [],
        "start_time": "",
        "end_time": "",
        "exact_start_times": [],
        "min_courts": 1,
        "poll_interval_seconds": 300,
    }
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        config.update(user_cfg)

    env_webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if env_webhook:
        config["discord_webhook_url"] = env_webhook

    return config


def parse_weekdays(days: list[str]) -> set[int]:
    result: set[int] = set()
    for d in days:
        key = d.strip().lower()
        if key in WEEKDAY_ALIASES:
            result.add(WEEKDAY_ALIASES[key])
        else:
            raise ValueError(f"Unknown weekday '{d}'. Use e.g. Monday, Sat, Sunday.")
    return result


def matches_filters(slot: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Return True if a slot has available courts and matches all configured filters."""
    try:
        avail_count = int(slot.get("Available_Courts", 0))
    except (TypeError, ValueError):
        return False

    if avail_count < int(cfg.get("min_courts", 1)):
        return False

    venues = [v.strip().lower() for v in cfg.get("venues", []) if v.strip()]
    if venues:
        v_en = str(slot.get("Venue_Name_EN", "")).lower()
        v_tc = str(slot.get("Venue_Name_TC", "")).lower()
        if not any(v in v_en or v in v_tc for v in venues):
            return False

    districts = [d.strip().lower() for d in cfg.get("districts", []) if d.strip()]
    if districts:
        d_en = str(slot.get("District_Name_EN", "")).lower()
        d_tc = str(slot.get("District_Name_TC", "")).lower()
        if not any(d in d_en or d in d_tc for d in districts):
            return False

    slot_date = str(slot.get("Available_Date", "")).strip()
    dates = [d.strip() for d in cfg.get("dates", []) if d.strip()]
    if dates and slot_date not in dates:
        return False

    days_of_week = cfg.get("days_of_week", [])
    if days_of_week:
        allowed_weekdays = parse_weekdays(days_of_week)
        try:
            dt = datetime.strptime(slot_date, "%Y-%m-%d")
        except ValueError:
            return False
        if dt.weekday() not in allowed_weekdays:
            return False

    start_time = str(slot.get("Session_Start_Time", "")).strip()
    exact_times = [t.strip() for t in cfg.get("exact_start_times", []) if t.strip()]
    if exact_times and start_time not in exact_times:
        return False

    min_start = str(cfg.get("start_time", "")).strip()
    max_start = str(cfg.get("end_time", "")).strip()
    if min_start and start_time < min_start:
        return False
    if max_start and start_time >= max_start:
        return False

    return True


def slot_key(slot: dict[str, Any]) -> str:
    return "|".join([
        str(slot.get("Venue_Name_EN", "")),
        str(slot.get("Facility_Location_Name_EN", "")),
        str(slot.get("Available_Date", "")),
        str(slot.get("Session_Start_Time", "")),
        str(slot.get("Session_End_Time", "")),
    ])


def load_state(state_path: Path) -> dict[str, int]:
    if not state_path.exists():
        return {}
    try:
        with state_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def save_state(state_path: Path, state: dict[str, int]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with state_path.open("w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def build_discord_embeds(
    slots: list[dict[str, Any]], booking_url: str = DEFAULT_BOOKING_URL
) -> list[dict[str, Any]]:
    """Group matching slots by (Venue, Date) into clean Discord embeds."""
    grouped: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for s in slots:
        key = (
            str(s.get("Venue_Name_EN", "")),
            str(s.get("Venue_Name_TC", "")),
            str(s.get("District_Name_EN", "")),
            str(s.get("Available_Date", "")),
        )
        grouped.setdefault(key, []).append(s)

    embeds: list[dict[str, Any]] = []
    for (venue_en, venue_tc, district, date_str), items in sorted(grouped.items(), key=lambda x: (x[0][3], x[0][0])):
        items.sort(key=lambda i: str(i.get("Session_Start_Time", "")))
        try:
            weekday = datetime.strptime(date_str, "%Y-%m-%d").strftime("%a")
        except ValueError:
            weekday = ""

        lines = []
        for item in items:
            start = item.get("Session_Start_Time", "")
            end = item.get("Session_End_Time", "")
            count = item.get("Available_Courts", "0")
            unit = "court" if str(count) == "1" else "courts"
            lines.append(f"• **{start}–{end}** — {count} {unit} available")

        embeds.append({
            "title": f"🎾 {venue_en} ({venue_tc})",
            "description": "\n".join(lines[:25]),
            "color": 0x2ECC71,
            "fields": [
                {"name": "Date", "value": f"{date_str} ({weekday})" if weekday else date_str, "inline": True},
                {"name": "District", "value": district, "inline": True},
                {"name": "Book", "value": f"[Open SmartPLAY]({booking_url})", "inline": True},
            ],
            "footer": {"text": "Source: LCSD SmartPLAY Open Data (updated every 5 mins)"},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    return embeds


def send_discord_webhook(webhook_url: str, embeds: list[dict[str, Any]]) -> None:
    """Send embeds to Discord webhook in batches of up to 10."""
    for i in range(0, len(embeds), 10):
        batch = embeds[i : i + 10]
        payload = {
            "username": "SmartPLAY Tennis Monitor",
            "content": "🎾 **Tennis court availability detected!**" if i == 0 else "",
            "embeds": batch,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            webhook_url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "SmartPLAY-Tennis-Monitor/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status not in (200, 204):
                    raise RuntimeError(f"Discord returned HTTP {resp.status}")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Discord webhook error HTTP {e.code}: {body}") from e
        if i + 10 < len(embeds):
            time.sleep(1)


def check_once(cfg: dict[str, Any], state_path: Path, dry_run: bool = False) -> int:
    """Run one check cycle. Returns number of newly available matching slots."""
    now_hkt = datetime.now(HKT).strftime("%Y-%m-%d %H:%M:%S HKT")
    data = fetch_tennis_data()
    matching = [s for s in data if matches_filters(s, cfg)]

    prev_state = load_state(state_path)
    new_state: dict[str, int] = {}
    newly_available: list[dict[str, Any]] = []

    for s in matching:
        k = slot_key(s)
        count = int(s["Available_Courts"])
        new_state[k] = count
        if k not in prev_state:
            newly_available.append(s)

    print(
        f"[{now_hkt}] Fetched {len(data)} slots | "
        f"{len(matching)} matching filters | {len(newly_available)} new"
    )

    if newly_available:
        booking_url = str(cfg.get("booking_url", DEFAULT_BOOKING_URL)).strip() or DEFAULT_BOOKING_URL
        embeds = build_discord_embeds(newly_available, booking_url=booking_url)
        if dry_run:
            print("--- DRY RUN (Discord payload preview) ---")
            print(json.dumps(embeds, indent=2, ensure_ascii=False))
        else:
            webhook_url = cfg.get("discord_webhook_url", "").strip()
            if not webhook_url:
                print(
                    "ERROR: discord_webhook_url is not set. "
                    "Set DISCORD_WEBHOOK_URL or update config.json.",
                    file=sys.stderr,
                )
                return len(newly_available)
            send_discord_webhook(webhook_url, embeds)
            print(f"[{now_hkt}] Sent {len(embeds)} Discord embed(s).")

    if not dry_run:
        save_state(state_path, new_state)

    return len(newly_available)


def list_venues() -> None:
    """Print all available LCSD tennis court venues grouped by district."""
    data = fetch_tennis_data()
    venues: dict[str, set[tuple[str, str]]] = {}
    for row in data:
        district = str(row.get("District_Name_EN", "Unknown")).strip()
        v_en = str(row.get("Venue_Name_EN", "")).strip()
        v_tc = str(row.get("Venue_Name_TC", "")).strip()
        venues.setdefault(district, set()).add((v_en, v_tc))

    total = sum(len(v) for v in venues.values())
    print(f"Found {total} LCSD tennis court venues across {len(venues)} districts:\n")
    for district in sorted(venues):
        print(f"[{district}]")
        for v_en, v_tc in sorted(venues[district]):
            print(f"  - {v_en} ({v_tc})")
        print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Monitor HK LCSD SmartPLAY tennis court availability and notify via Discord."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).with_name("config.json"),
        help="Path to config.json (default: ./config.json)",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=Path(__file__).with_name("state.json"),
        help="Path to state.json for deduplication (default: ./state.json)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Check once and exit (useful for cron or GitHub Actions)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print matching new slots without sending to Discord or updating state.json",
    )
    parser.add_argument(
        "--list-venues",
        action="store_true",
        help="List all 54 LCSD tennis court venues and exit",
    )
    args = parser.parse_args()

    if args.list_venues:
        list_venues()
        return

    cfg = load_config(args.config)

    if args.once or args.dry_run:
        check_once(cfg, args.state, dry_run=args.dry_run)
        return

    interval = max(60, int(cfg.get("poll_interval_seconds", 300)))
    print(f"Starting SmartPLAY Tennis Monitor (polling every {interval}s)...")
    while True:
        try:
            check_once(cfg, args.state, dry_run=False)
        except Exception as exc:
            print(f"Error during check: {exc}", file=sys.stderr)
        time.sleep(interval)


if __name__ == "__main__":
    main()

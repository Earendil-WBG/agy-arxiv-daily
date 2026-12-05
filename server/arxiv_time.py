"""Canonical US Eastern timezone and announcement schedule helpers for arXiv."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

ARXIV_TZ_NAME = "America/New_York"
ARXIV_TZ = ZoneInfo(ARXIV_TZ_NAME)
ARXIV_ANNOUNCEMENT_HOUR = 20  # 8pm ET
ARXIV_CUTOFF_HOUR = 14  # 2pm ET
# Python date.weekday(): Mon=0..Thu=3, Sun=6 (Fri=4 and Sat=5 have no announcements)
ARXIV_ANNOUNCEMENT_WEEKDAYS = frozenset({6, 0, 1, 2, 3})

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_iso_date(date_str: str) -> date:
    """Strictly parse a YYYY-MM-DD date string."""
    s = str(date_str or "").strip()
    if not _ISO_DATE_RE.match(s):
        raise ValueError(f"Invalid date format '{date_str}'; expected YYYY-MM-DD.")
    return date.fromisoformat(s)


def is_arxiv_announcement_day(d: date) -> bool:
    """Return True if arXiv makes public announcements on date d (Sun-Thu ET)."""
    return d.weekday() in ARXIV_ANNOUNCEMENT_WEEKDAYS


def format_utc_offset(dt: datetime) -> str:
    """Format a datetime's UTC offset as e.g. 'UTC-5' or 'UTC-4'."""
    offset = dt.utcoffset()
    if offset is None:
        return "UTC"
    total_minutes = int(round(offset.total_seconds() / 60))
    if total_minutes == 0:
        return "UTC"
    sign = "+" if total_minutes > 0 else "-"
    abs_mins = abs(total_minutes)
    hours, mins = divmod(abs_mins, 60)
    if mins == 0:
        return f"UTC{sign}{hours}"
    return f"UTC{sign}{hours}:{mins:02d}"


def announcement_datetime(d: date) -> datetime:
    """Return the canonical 8pm US Eastern announcement datetime for date d."""
    return datetime(d.year, d.month, d.day, ARXIV_ANNOUNCEMENT_HOUR, 0, tzinfo=ARXIV_TZ)


def announcement_meta(date_str: str) -> dict[str, Any]:
    """Return canonical arXiv announcement timezone metadata for YYYY-MM-DD."""
    d = parse_iso_date(date_str)
    dt = announcement_datetime(d)
    utc_offset = format_utc_offset(dt)
    iso_d = d.isoformat()
    return {
        "announcement_date": iso_d,
        "announcement_at": dt.isoformat(),
        "announcement_timezone": ARXIV_TZ_NAME,
        "announcement_utc_offset": utc_offset,
        "announcement_display": f"{iso_d} 8pm ({utc_offset})",
        "date_option_label": f"{iso_d} ({utc_offset})",
        "is_announcement_day": is_arxiv_announcement_day(d),
    }


def parse_rss_pubdate_to_announcement(pub_date_str: str) -> date | None:
    """Map an arXiv RSS pubDate/lastBuildDate to its canonical US Eastern announcement date.

    arXiv RSS feeds refresh at 00:00 ET (Mon-Fri), representing the previous evening's
    20:00 ET (Sun-Thu) public announcement batch.
    """
    raw = str(pub_date_str or "").strip()
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_et = dt.astimezone(ARXIV_TZ)
    if dt_et.hour < 12:
        return (dt_et - timedelta(hours=4)).date()
    return dt_et.date()


def latest_arxiv_announcement_date(now: datetime | None = None) -> date:
    """Return the most recent arXiv announcement date (Sun-Thu ET at 20:00 ET)."""
    ref = now if now is not None else datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    now_et = ref.astimezone(ARXIV_TZ)
    d = now_et.date()
    if is_arxiv_announcement_day(d) and now_et.hour >= ARXIV_ANNOUNCEMENT_HOUR:
        return d
    d = d - timedelta(days=1)
    while not is_arxiv_announcement_day(d):
        d = d - timedelta(days=1)
    return d


def previous_arxiv_announcement_date(d: date) -> date:
    """Return the most recent valid announcement date strictly before date d."""
    cur = d - timedelta(days=1)
    while not is_arxiv_announcement_day(cur):
        cur = cur - timedelta(days=1)
    return cur


def submission_window_utc(announcement_day: date) -> tuple[datetime, datetime]:
    """Return the [start_utc, end_utc] submission cutoff window for an announcement date.

    All cutoffs are 14:00 (2pm) US Eastern Time:
    - Sun -> Thu 14:00 to Fri 14:00
    - Mon -> Fri 14:00 to Mon 14:00
    - Tue/Wed/Thu -> prev day 14:00 to same day 14:00
    """
    if not is_arxiv_announcement_day(announcement_day):
        raise ValueError(
            f"{announcement_day.isoformat()} is not an arXiv announcement day (Sun-Thu ET only)."
        )
    wd = announcement_day.weekday()
    if wd == 6:  # Sunday
        start_day = announcement_day - timedelta(days=3)  # Thursday
        end_day = announcement_day - timedelta(days=2)  # Friday
    elif wd == 0:  # Monday
        start_day = announcement_day - timedelta(days=3)  # Friday
        end_day = announcement_day  # Monday
    else:  # Tuesday (1), Wednesday (2), Thursday (3)
        start_day = announcement_day - timedelta(days=1)
        end_day = announcement_day

    start_et = datetime(
        start_day.year, start_day.month, start_day.day, ARXIV_CUTOFF_HOUR, 0, tzinfo=ARXIV_TZ
    )
    end_et = datetime(
        end_day.year, end_day.month, end_day.day, ARXIV_CUTOFF_HOUR, 0, tzinfo=ARXIV_TZ
    )
    return start_et.astimezone(timezone.utc), end_et.astimezone(timezone.utc)


def mailing_date_for_announcement(announcement_day: date) -> date:
    """Return the subscriber mailing / next-morning date (Mon-Fri) for an announcement day."""
    return announcement_day + timedelta(days=1)


def build_schedule_info(now: datetime | None = None) -> dict[str, Any]:
    """Build schedule metadata consumed by the MCP App UI."""
    latest = latest_arxiv_announcement_date(now)
    return {
        "timezone": ARXIV_TZ_NAME,
        "announcement_hour": ARXIV_ANNOUNCEMENT_HOUR,
        "announcement_weekdays": [0, 1, 2, 3, 4],  # JS Date.getDay(): Sun=0 .. Thu=4
        "latest_announcement_date": latest.isoformat(),
        "latest_announcement_meta": announcement_meta(latest.isoformat()),
    }

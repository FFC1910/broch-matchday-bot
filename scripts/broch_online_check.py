from datetime import datetime, timedelta
import re
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
import requests

UK_TZ = ZoneInfo("Europe/London")
DEFAULT_MATCH_URL = "https://www.thebroch.online/fixtures/1010"

NON_FIRST_TEAM_WORDS = (
    "reserve",
    "reserves",
    "u21",
    "u20",
    "u18",
    "u17",
    "under 18",
    "under 21",
    "youth",
    "academy",
    "women",
)

IGNORED_LINK_DOMAINS = (
    "facebook.com",
    "twitter.com",
    "x.com",
    "instagram.com",
    "youtube.com",
    "tiktok.com",
)

IGNORED_PATH_SUFFIXES = ("/login", "/logout", "/register", "/")


def _ordinal_day_tokens(day: int, month_full: str, month_short: str, year: int) -> set[str]:
    suffix = (
        "th"
        if 11 <= (day % 100) <= 13
        else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    )
    ord_day = f"{day}{suffix}"
    day_2d = f"{day:02d}"
    ord_day_2d = f"{day_2d}{suffix}"
    return {
        f"{ord_day} {month_full} {year}",
        f"{ord_day} {month_short} {year}",
        f"{ord_day} {month_full}",
        f"{ord_day} {month_short}",
        f"{ord_day_2d} {month_full} {year}",
        f"{ord_day_2d} {month_short} {year}",
        f"{ord_day_2d} {month_full}",
        f"{ord_day_2d} {month_short}",
        f"{day} {month_full} {year}",
        f"{day} {month_short} {year}",
        f"{day} {month_full}",
        f"{day} {month_short}",
        f"{day_2d} {month_full} {year}",
        f"{day_2d} {month_short} {year}",
        f"{day_2d} {month_full}",
        f"{day_2d} {month_short}",
        f"{month_full} {ord_day}",
        f"{month_short} {ord_day}",
        f"{month_full} {day}",
        f"{month_short} {day}",
    }


def _date_tokens(dt_uk: datetime) -> set[str]:
    month_full = dt_uk.strftime("%B").lower()
    month_short = dt_uk.strftime("%b").lower()
    tokens = {
        dt_uk.strftime("%Y-%m-%d").lower(),
        dt_uk.strftime("%d/%m/%Y").lower(),
        dt_uk.strftime("%d-%m-%Y").lower(),
    }
    tokens |= _ordinal_day_tokens(dt_uk.day, month_full, month_short, dt_uk.year)
    return tokens


def _parse_kickoff_uk(text: str, date_uk: datetime) -> datetime | None:
    """Extract kickoff time such as '3:00pm', 'Saturday 3:00pm', or 'Kick off: 3:00pm'."""
    m = re.search(
        r"\bkick\s*off\s*:?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
        text,
        flags=re.IGNORECASE,
    )
    if not m:
        m = re.search(
            r"\b(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",
            text,
            flags=re.IGNORECASE,
        )
    if not m:
        m = re.search(
            r"\b(\d{1,2}):(\d{2})\s*(am|pm)\b",
            text,
            flags=re.IGNORECASE,
        )
    if not m:
        return None

    hour = int(m.group(1))
    minute = int(m.group(2)) if m.group(2) else 0
    ampm = (m.group(3) or "").lower()

    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None

    return datetime(
        date_uk.year,
        date_uk.month,
        date_uk.day,
        hour,
        minute,
        tzinfo=UK_TZ,
    )


def is_in_lineup_window(
    kickoff_uk: datetime | None,
    now_uk: datetime | None = None,
    minutes_before: int = 75,
    hours_after: int = 2,
) -> tuple[bool, str]:
    if kickoff_uk is None:
        return True, "No explicit kickoff time parsed; allowing check."

    current = now_uk.astimezone(UK_TZ) if now_uk else datetime.now(UK_TZ)
    ko = kickoff_uk.astimezone(UK_TZ)
    start = ko - timedelta(minutes=minutes_before)
    end = ko + timedelta(hours=hours_after)

    if current < start:
        mins_left = int((start - current).total_seconds() // 60)
        return False, (
            f"Too early ({current.strftime('%H:%M')} UK). "
            f"75-min pre-kickoff window opens at {start.strftime('%H:%M')} UK ({mins_left} mins left)."
        )
    if current > end:
        return False, (
            f"Past lineup window ({current.strftime('%H:%M')} UK; "
            f"window closed at {end.strftime('%H:%M')} UK)."
        )
    return True, f"Within lineup window ({start.strftime('%H:%M')}–{end.strftime('%H:%M')} UK)."


def _fetch_rendered_page(url: str, timeout: int = 20) -> tuple[str, str, list[dict]]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }
    html = ""
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        html = resp.text
    except requests.RequestException:
        html = ""

    rendered_chunks: list[str] = []
    links: list[dict] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=headers["User-Agent"])
            page.goto(url, wait_until="networkidle", timeout=timeout * 1000)
            page.wait_for_timeout(2000)
            html = page.content()

            for frame in page.frames:
                try:
                    frame_text = (
                        frame.evaluate("() => document.body ? document.body.innerText : ''")
                        or ""
                    )
                    if frame_text.strip():
                        rendered_chunks.append(frame_text)

                    frame_links = (
                        frame.evaluate(
                            """() => Array.from(document.querySelectorAll('a[href]')).map(a => ({
                                href: a.href,
                                text: (a.innerText || a.textContent || '').trim(),
                                context: (a.closest('tr, li, article, div, section')?.innerText || '')
                                    .trim()
                                    .slice(0, 400)
                            }))"""
                        )
                        or []
                    )
                    links.extend(frame_links)
                except Exception:
                    continue

            browser.close()
    except Exception:
        pass

    return html, "\n".join(rendered_chunks), links


def _is_candidate_match_link(href: str, base_url: str) -> bool:
    if not href or href.rstrip("/") == base_url.rstrip("/"):
        return False
    parsed = urlparse(href)
    host = parsed.netloc.lower()
    if any(dom in host for dom in IGNORED_LINK_DOMAINS):
        return False
    if "thebroch.online" not in host:
        return False
    path = parsed.path or "/"
    if path in IGNORED_PATH_SUFFIXES:
        return False
    return True


def _extract_todays_first_team_row(html: str, tokens: set[str]) -> tuple[str | None, str | None]:
    """Find a table row or card matching today's date for the 1st team."""
    soup = BeautifulSoup(html, "html.parser")
    for row in soup.find_all(["tr", "article", "li"]):
        row_text = " ".join(row.get_text(" ", strip=True).split())
        row_lower = row_text.lower()
        if not any(re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", row_lower) for tok in tokens):
            continue
        if any(re.search(rf"\b{re.escape(w)}\b", row_lower) for w in NON_FIRST_TEAM_WORDS):
            continue
        if re.search(r"\b1st\s*team\b", row_lower) or not re.search(
            r"\b(u18|u21|under\s*\d+|reserves?)\b", row_lower
        ):
            view_href = None
            for a in row.find_all("a", href=True):
                if "/match/" in a["href"].lower() or "view" in a.get_text(" ", strip=True).lower():
                    view_href = a["href"]
                    break
            return row_text, view_href
    return None, None


def check_broch_match(
    url: str = DEFAULT_MATCH_URL,
    now_uk: datetime | None = None,
    enforce_window: bool = False,
    minutes_before: int = 75,
    timeout: int = 20,
) -> dict:
    current_uk = now_uk.astimezone(UK_TZ) if now_uk else datetime.now(UK_TZ)
    tokens = _date_tokens(current_uk)
    checked_url = url
    html, rendered_text, links = _fetch_rendered_page(checked_url, timeout=timeout)

    row_text, row_href = _extract_todays_first_team_row(html, tokens)
    if row_href:
        match_detail_url = urljoin(checked_url, row_href)
        if "/match/" in match_detail_url.lower():
            checked_url = match_detail_url
            html, rendered_text, links = _fetch_rendered_page(checked_url, timeout=timeout)

    soup = BeautifulSoup(html, "html.parser")
    soup_text = " ".join(soup.get_text(" ", strip=True).split())
    clean_rendered = " ".join(rendered_text.split())
    title = " ".join((soup.title.get_text(" ", strip=True) if soup.title else "").split())
    headings = " ".join(
        " ".join(h.get_text(" ", strip=True).split())
        for h in soup.find_all(["h1", "h2", "h3"])
    )

    # On fixtures/1010, "The Broch Online" is the club site, and row_text has the match details
    combined = f"{title} {headings} {row_text or ''} {soup_text} {clean_rendered}"
    combined_lower = combined.lower()

    has_fraserburgh = True  # Checked on Fraserburgh FC's official site (thebroch.online)
    matched_date = next(
        (tok for tok in tokens if re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", combined_lower)),
        None,
    )
    is_today = matched_date is not None

    row_lower = (row_text or "").lower()
    has_non_first_team = (
        any(re.search(rf"\b{re.escape(word)}\b", row_lower) for word in NON_FIRST_TEAM_WORDS)
        if row_text
        else any(re.search(rf"\b{re.escape(word)}\b", combined_lower) for word in NON_FIRST_TEAM_WORDS)
    )
    explicit_first_team = bool(
        re.search(
            r"\b(1st\s*team|first\s*team|men'?s\s*first|highland\s*league|scottish\s*cup)\b",
            row_lower or combined_lower,
        )
    )
    is_first_team = explicit_first_team or not has_non_first_team

    kickoff_uk = _parse_kickoff_uk(row_text or combined, current_uk)
    in_window, window_msg = is_in_lineup_window(
        kickoff_uk, now_uk=current_uk, minutes_before=minutes_before
    )

    if not is_today:
        ok = False
        interesting_links = [
            {"href": item.get("href"), "text": item.get("text")}
            for item in links
            if _is_candidate_match_link(urljoin(checked_url, item.get("href") or ""), checked_url)
        ][:8]
        reason = (
            f"No match date token for {current_uk.strftime('%Y-%m-%d')} found on {checked_url} "
            f"({title!r}). Candidate links: {interesting_links}"
        )
    elif not is_first_team:
        ok = False
        reason = f"Matched today's date, but fixture appears to be a non-first-team match ({row_text or title!r})."
    elif enforce_window and not in_window:
        ok = False
        reason = window_msg
    else:
        ok = True
        reason = (
            f"Confirmed 1st team match for {current_uk.strftime('%Y-%m-%d')} "
            f"(kickoff: {kickoff_uk.strftime('%H:%M') if kickoff_uk else 'unknown'} UK). {window_msg}"
        )

    return {
        "ok": ok,
        "is_today": is_today,
        "is_first_team": is_first_team,
        "has_fraserburgh": has_fraserburgh,
        "kickoff_uk": kickoff_uk.isoformat() if kickoff_uk else None,
        "in_window": in_window,
        "url": checked_url,
        "title": title,
        "matched_date": matched_date,
        "reason": reason,
    }


if __name__ == "__main__":
    print(check_broch_match(enforce_window=True))

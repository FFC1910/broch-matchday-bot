from datetime import datetime, timedelta
import re
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
import requests

UK_TZ = ZoneInfo("Europe/London")
DEFAULT_MATCH_URL = "https://www.thebroch.online/match/1009"
MATCHES_MENU_URL = "https://www.thebroch.online/menu/matches-2"

NON_FIRST_TEAM_WORDS = (
    "reserve",
    "reserves",
    "u21",
    "u20",
    "u18",
    "u17",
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
    return {
        f"{ord_day} {month_full} {year}",
        f"{ord_day} {month_short} {year}",
        f"{ord_day} {month_full}",
        f"{ord_day} {month_short}",
        f"{day} {month_full} {year}",
        f"{day} {month_short} {year}",
        f"{day} {month_full}",
        f"{day} {month_short}",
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
    """Extract kickoff time such as '3:00pm', '3:00 pm', or '15:00' after 'Kick off:'."""
    m = re.search(
        r"\bkick\s*off\s*:?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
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
                                    .slice(0, 300)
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


def _search_page_for_todays_match(
    page_url: str, tokens: set[str], timeout: int = 20
) -> str | None:
    html, rendered_text, links = _fetch_rendered_page(page_url, timeout=timeout)
    soup = BeautifulSoup(html, "html.parser")
    page_blob = " ".join(f"{soup.get_text(' ', strip=True)} {rendered_text}".split()).lower()

    # If the page itself already displays today's date and is not a menu page, return it
    if "/menu/" not in page_url.lower() and any(
        re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", page_blob) for tok in tokens
    ):
        if not any(re.search(rf"\b{re.escape(w)}\b", page_blob) for w in NON_FIRST_TEAM_WORDS):
            return page_url

    match_candidates: list[str] = []
    menu_or_list_links: list[str] = []

    for item in links:
        href = urljoin(page_url, item.get("href") or "")
        if not _is_candidate_match_link(href, page_url):
            continue
        text_lower = " ".join((item.get("text") or "").split()).lower()
        blob = " ".join(f"{item.get('text', '')} {item.get('context', '')}".split()).lower()

        if any(re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", blob) for tok in tokens):
            if not any(re.search(rf"\b{re.escape(w)}\b", blob) for w in NON_FIRST_TEAM_WORDS):
                return href

        if "/match/" in href.lower() and href not in match_candidates:
            match_candidates.append(href)
        elif any(k in text_lower for k in ("fixture", "matches", "result")) and href not in menu_or_list_links:
            menu_or_list_links.append(href)

    for cand_url in match_candidates[:8]:
        try:
            _, cand_text, _ = _fetch_rendered_page(cand_url, timeout=15)
            cand_lower = " ".join(cand_text.split()).lower()
            if any(re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", cand_lower) for tok in tokens):
                if not any(re.search(rf"\b{re.escape(w)}\b", cand_lower) for w in NON_FIRST_TEAM_WORDS):
                    return cand_url
        except Exception:
            continue

    for list_url in menu_or_list_links[:3]:
        try:
            _, sub_text, sub_links = _fetch_rendered_page(list_url, timeout=15)
            for item in sub_links:
                href = urljoin(list_url, item.get("href") or "")
                if not _is_candidate_match_link(href, list_url):
                    continue
                blob = " ".join(f"{item.get('text', '')} {item.get('context', '')}".split()).lower()
                if any(re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", blob) for tok in tokens):
                    if not any(re.search(rf"\b{re.escape(w)}\b", blob) for w in NON_FIRST_TEAM_WORDS):
                        return href
            sub_lower = " ".join(sub_text.split()).lower()
            if any(re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", sub_lower) for tok in tokens):
                if not any(re.search(rf"\b{re.escape(w)}\b", sub_lower) for w in NON_FIRST_TEAM_WORDS):
                    return list_url
        except Exception:
            continue

    return None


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

    soup = BeautifulSoup(html, "html.parser")
    soup_text = " ".join(soup.get_text(" ", strip=True).split())
    combined_probe = f"{soup_text} {rendered_text}".lower()

    if "/menu/" in checked_url.lower() or not any(
        re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", combined_probe) for tok in tokens
    ):
        found_url = _search_page_for_todays_match(checked_url, tokens, timeout=timeout)
        if not found_url and checked_url.rstrip("/") != MATCHES_MENU_URL.rstrip("/"):
            found_url = _search_page_for_todays_match(MATCHES_MENU_URL, tokens, timeout=timeout)
        if found_url and found_url.rstrip("/") != checked_url.rstrip("/"):
            checked_url = found_url
            html, rendered_text, links = _fetch_rendered_page(checked_url, timeout=timeout)
            soup = BeautifulSoup(html, "html.parser")
            soup_text = " ".join(soup.get_text(" ", strip=True).split())

    title = " ".join((soup.title.get_text(" ", strip=True) if soup.title else "").split())
    headings = " ".join(
        " ".join(h.get_text(" ", strip=True).split())
        for h in soup.find_all(["h1", "h2", "h3"])
    )
    clean_rendered = " ".join(rendered_text.split())
    combined = f"{title} {headings} {soup_text} {clean_rendered}"
    combined_lower = combined.lower()

    has_fraserburgh = bool(re.search(r"\b(fraserburgh|the broch)\b", combined_lower))
    matched_date = next(
        (tok for tok in tokens if re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", combined_lower)),
        None,
    )
    is_today = matched_date is not None

    has_non_first_team = any(
        re.search(rf"\b{re.escape(word)}\b", combined_lower) for word in NON_FIRST_TEAM_WORDS
    )
    explicit_first_team = bool(
        re.search(
            r"\b(1st\s*team|first\s*team|men'?s\s*first|highland\s*league|scottish\s*cup)\b",
            combined_lower,
        )
    )
    is_first_team = explicit_first_team or not has_non_first_team

    kickoff_uk = _parse_kickoff_uk(combined, current_uk)
    in_window, window_msg = is_in_lineup_window(
        kickoff_uk, now_uk=current_uk, minutes_before=minutes_before
    )

    if not has_fraserburgh:
        ok = False
        reason = f"Page does not mention Fraserburgh / The Broch ({title!r})."
    elif not is_today:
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
        reason = f"Matched today's date, but page appears to be a non-first-team fixture ({title!r})."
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

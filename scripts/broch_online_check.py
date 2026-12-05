from datetime import datetime
import re
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup

UK_TZ = ZoneInfo("Europe/London")
DEFAULT_MATCH_URL = "https://www.thebroch.online/match/1009"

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


def _date_tokens(dt_uk: datetime) -> set[str]:
    month_full = dt_uk.strftime("%B").lower()
    month_short = dt_uk.strftime("%b").lower()
    day_num = str(dt_uk.day)
    day_pad = dt_uk.strftime("%d")
    return {
        dt_uk.strftime("%Y-%m-%d").lower(),
        dt_uk.strftime("%d/%m/%Y").lower(),
        dt_uk.strftime("%d-%m-%Y").lower(),
        f"{day_num} {month_full}",
        f"{day_num} {month_short}",
        f"{day_pad} {month_full}",
        f"{day_pad} {month_short}",
        f"{month_full} {day_num}",
        f"{month_short} {day_num}",
    }


def check_broch_match(
    url: str = DEFAULT_MATCH_URL,
    now_uk: datetime | None = None,
    timeout: int = 20,
) -> dict:
    """
    Fetch `url` and verify whether it is a Fraserburgh First Team match for today (UK time).
    Returns:
      {
        "ok": bool,
        "is_today": bool,
        "is_first_team": bool,
        "has_fraserburgh": bool,
        "url": str,
        "title": str,
        "matched_date": str | None,
        "reason": str,
      }
    """
    current_uk = now_uk.astimezone(UK_TZ) if now_uk else datetime.now(UK_TZ)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }

    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    title = " ".join((soup.title.get_text(" ", strip=True) if soup.title else "").split())
    headings = " ".join(
        " ".join(h.get_text(" ", strip=True).split())
        for h in soup.find_all(["h1", "h2", "h3"])
    )
    body_text = " ".join(soup.get_text(" ", strip=True).split())

    combined_lower = f"{title} {headings} {body_text}".lower()
    has_fraserburgh = bool(re.search(r"\b(fraserburgh|the broch)\b", combined_lower))

    tokens = _date_tokens(current_uk)
    matched_date = next(
        (tok for tok in tokens if re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", combined_lower)),
        None,
    )
    is_today = matched_date is not None

    has_non_first_team = any(
        re.search(rf"\b{re.escape(word)}\b", combined_lower) for word in NON_FIRST_TEAM_WORDS
    )
    explicit_first_team = bool(
        re.search(r"\b(first team|1st team|men'?s first|highland league|scottish cup)\b", combined_lower)
    )
    is_first_team = explicit_first_team or not has_non_first_team

    if not has_fraserburgh:
        reason = f"Page does not mention Fraserburgh / The Broch ({title!r})."
    elif not is_today:
        reason = (
            f"No match date token for {current_uk.strftime('%Y-%m-%d')} found on {url} "
            f"({title!r})."
        )
    elif not is_first_team:
        reason = f"Matched today's date, but page appears to be a non-first-team fixture ({title!r})."
    else:
        reason = f"Confirmed First Team fixture for {current_uk.strftime('%Y-%m-%d')} (matched: {matched_date})."

    return {
        "ok": has_fraserburgh and is_today and is_first_team,
        "is_today": is_today,
        "is_first_team": is_first_team,
        "has_fraserburgh": has_fraserburgh,
        "url": url,
        "title": title,
        "matched_date": matched_date,
        "reason": reason,
    }


if __name__ == "__main__":
    result = check_broch_match()
    print(result)

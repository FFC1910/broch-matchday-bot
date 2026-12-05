from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

LIVE_PAGES = [
    "https://www.bbc.co.uk/sport/football/scottish-highland-league/scores-fixtures",
    "https://www.bbc.co.uk/sport/football/scottish-cup/scores-fixtures",
    "https://www.bbc.co.uk/sport/football/live",
]

EXCLUDED_PATH_PARTS = (
    "/scores-fixtures",
    "/tables",
    "/results",
    "/fixtures",
    "/top-scorers",
)


def find_fraserburgh_bbc_url(timeout: int = 20) -> str | None:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }
    for page_url in LIVE_PAGES:
        try:
            resp = requests.get(page_url, headers=headers, timeout=timeout)
            if resp.status_code != 200:
                continue
        except requests.RequestException:
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            full_url = urljoin(page_url, href)
            low_url = full_url.lower()

            if "/sport/football/" not in low_url:
                continue
            if any(bad in low_url for bad in EXCLUDED_PATH_PARTS):
                continue

            text = " ".join(a.get_text(" ", strip=True).split()).lower()
            if "fraserburgh" in f"{low_url} {text}" and ("/live/" in low_url or " v " in text or " vs " in text):
                return full_url

    return None

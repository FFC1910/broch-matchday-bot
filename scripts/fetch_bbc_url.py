from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

CANDIDATE_PAGES = [
    "https://www.bbc.co.uk/sport/football/scottish-highland-league/scores-fixtures",
    "https://www.bbc.co.uk/sport/football/scottish-cup/scores-fixtures",
    "https://www.bbc.co.uk/sport/football/live",
]


def find_fraserburgh_bbc_url(timeout: int = 20) -> str | None:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }
    for page_url in CANDIDATE_PAGES:
        try:
            resp = requests.get(page_url, headers=headers, timeout=timeout)
            if resp.status_code != 200:
                continue
        except requests.RequestException:
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = " ".join(a.get_text(" ", strip=True).split()).lower()
            blob = f"{href.lower()} {text}"
            if "fraserburgh" in blob and "/sport/football/" in href.lower():
                return urljoin(page_url, href)
    return None

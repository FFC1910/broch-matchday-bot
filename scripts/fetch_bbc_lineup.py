import json
import re
import unicodedata
from pathlib import Path
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright


def strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(ch)
    )


def normalize_lookup_key(name: str) -> str:
    cleaned = strip_accents(name).lower()
    cleaned = re.sub(r"\(c\)", "", cleaned)
    cleaned = re.sub(r"[^a-z.\s-]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def resolve_full_name(bbc_name: str, squad_lookup: dict[str, str]) -> str:
    base_name = re.sub(r"\(c\)", "", bbc_name, flags=re.IGNORECASE).strip()
    key = normalize_lookup_key(base_name)

    if key in squad_lookup:
        return strip_accents(squad_lookup[key])

    no_dots = key.replace(".", "")
    for k, full_name in squad_lookup.items():
        if k.replace(".", "") == no_dots:
            return strip_accents(full_name)

    parts = no_dots.split()
    if parts:
        surname = parts[-1]
        surname_matches = [
            full_name for k, full_name in squad_lookup.items()
            if k.replace(".", "").split()[-1] == surname
        ]
        if len(surname_matches) == 1:
            return strip_accents(surname_matches[0])

    return strip_accents(base_name)


def order_lineup(starters: list[dict], subs: list[dict], gk_names: set[str] | None = None) -> dict:
    gk_names = {n.lower() for n in (gk_names or {"rodrigo vitols", "edward flinn", "joe barbour"})}
    sorted_starters = sorted(starters, key=lambda p: int(p["number"]))

    sub_gks = [p for p in subs if p["name"].lower() in gk_names]
    sub_outfield = sorted(
        [p for p in subs if p["name"].lower() not in gk_names],
        key=lambda p: int(p["number"]),
    )
    return {"starters": sorted_starters, "subs": sub_gks + sub_outfield}


def fetch_rendered_html(url: str) -> str:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="networkidle", timeout=45000)

        # Click the "Line-ups" tab if it isn't already expanded
        lineups_tab = page.get_by_text("Line-ups", exact=True)
        if lineups_tab.count() > 0:
            lineups_tab.first.click()

        # Wait up to 15s for the lineup card ("Manager:") to render
        page.wait_for_selector("text=Manager:", timeout=15000)
        html = page.content()
        browser.close()
        return html


def fetch_fraserburgh_bbc_lineup(url: str, squad_file: str = "assets/squad.json") -> dict:
    squad_path = Path(squad_file)
    raw_squad = json.loads(squad_path.read_text(encoding="utf-8")) if squad_path.exists() else {}
    squad_lookup = {normalize_lookup_key(k): v for k, v in raw_squad.items()}

    html = fetch_rendered_html(url)
    soup = BeautifulSoup(html, "html.parser")

    team_container = None
    for heading in soup.find_all(["h2", "h3", "h4", "span", "div"]):
        if heading.get_text(strip=True) == "Fraserburgh":
            parent = heading.parent
            for _ in range(5):
                if not parent:
                    break
                txt = parent.get_text("\n", strip=True)
                if "Manager:" in txt and "Formation:" in txt:
                    team_container = parent
                    break
                parent = parent.parent
        if team_container:
            break

    if not team_container:
        return {"starters": [], "subs": []}

    raw_lines = [
        line.strip()
        for line in team_container.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]

    starters = []
    subs = []
    seen_numbers = set()
    in_subs_section = False

    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]

        if line.lower() in {"substitutes", "subs"}:
            in_subs_section = True
            i += 1
            continue

        if line.startswith("Manager:") and len(starters) >= 11:
            break

        if line.isdigit() and 1 <= int(line) <= 99 and (i + 1) < len(raw_lines):
            num = int(line)
            next_line = raw_lines[i + 1]

            if ("." in next_line or " " in next_line) and num not in seen_numbers:
                seen_numbers.add(num)
                player_entry = {
                    "number": num,
                    "name": resolve_full_name(next_line, squad_lookup),
                }
                if not in_subs_section and len(starters) < 11:
                    starters.append(player_entry)
                else:
                    subs.append(player_entry)
                i += 2
                continue

        i += 1

    return order_lineup(starters, subs)

import json
import re
import unicodedata
from pathlib import Path
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

POSITION_WORDS = {
    "goalkeeper",
    "keeper",
    "gk",
    "defender",
    "defence",
    "def",
    "midfielder",
    "midfield",
    "mid",
    "striker",
    "forward",
    "fwd",
    "winger",
    "substitute",
    "substitutes",
    "sub",
    "subs",
    "defensive",
    "attacking",
    "central",
    "left",
    "right",
    "wide",
    "holding",
    "captain",
}

NUMBER_FALLBACK = {
    1: "Rodrigo Vitols",
    2: "Will Sim",
    3: "Bryan Hay",
    4: "Jamie MacLellan",
    5: "Kieran Simpson",
    6: "Paul Young",
    7: "Callan Gray",
    8: "William West",
    9: "Ryan Sargent",
    10: "Liam Strachan",
    11: "Scott Barbour",
    14: "Logan Watt",
    16: "Greg Buchan",
    17: "Sean Butcher",
    18: "Flynn McKay",
    22: "Fraser Mackie",
    23: "Edward Flinn",
    24: "Lewis Duncan",
    27: "Angus Robbie",
    28: "Matthew Mahoney",
}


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


def _clean_bbc_player_name(raw_line: str) -> str:
    text = re.sub(r"\b\d{1,3}['’]\b", "", raw_line)
    text = re.sub(r"\(c\)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[^A-Za-zÀ-ÿ.\s'-]", " ", text)
    tokens = [tok for tok in re.sub(r"\s+", " ", text).strip().split()]

    while len(tokens) > 1 and tokens[-1].lower().strip(".") in POSITION_WORDS:
        tokens.pop()

    if len(tokens) == 1 and tokens[0].lower().strip(".") in POSITION_WORDS:
        return ""

    return " ".join(tokens).strip()


def resolve_full_name(bbc_name: str, squad_lookup: dict[str, str], shirt_number: int | None = None) -> str:
    cleaned = _clean_bbc_player_name(bbc_name)
    key = normalize_lookup_key(cleaned)

    if not key:
        return NUMBER_FALLBACK.get(shirt_number, "") if shirt_number else ""

    # 1. Exact normalized key match
    if key in squad_lookup:
        return strip_accents(squad_lookup[key])

    no_dots = key.replace(".", "")
    for k, full_name in squad_lookup.items():
        if k.replace(".", "") == no_dots:
            return strip_accents(full_name)

    parts = no_dots.split()
    if not parts:
        return NUMBER_FALLBACK.get(shirt_number, strip_accents(cleaned))

    surname = parts[-1]

    # 2. First initial + surname match
    if len(parts) >= 2 and len(parts[0]) == 1:
        initial = parts[0]
        initial_matches = []
        for _, full_name in squad_lookup.items():
            clean_full = strip_accents(full_name).strip()
            name_words = clean_full.split()
            if len(name_words) >= 2:
                first_ok = name_words[0].lower().startswith(initial)
                last_ok = normalize_lookup_key(name_words[-1]) == surname
                if first_ok and last_ok and clean_full not in initial_matches:
                    initial_matches.append(clean_full)
        if len(initial_matches) == 1:
            return initial_matches[0]

    # 3. Unique surname match across squad values
    surname_matches = []
    for _, full_name in squad_lookup.items():
        clean_full = strip_accents(full_name).strip()
        name_words = clean_full.split()
        if name_words and normalize_lookup_key(name_words[-1]) == surname:
            if clean_full not in surname_matches:
                surname_matches.append(clean_full)
    if len(surname_matches) == 1:
        return surname_matches[0]

    # 4. Shirt-number fallback if name is still a single word or matches surname in NUMBER_FALLBACK
    resolved = strip_accents(cleaned)
    if shirt_number in NUMBER_FALLBACK:
        fallback_full = NUMBER_FALLBACK[shirt_number]
        fallback_words = fallback_full.split()
        if len(resolved.split()) == 1 or (
            fallback_words and normalize_lookup_key(fallback_words[-1]) == surname
        ):
            return fallback_full

    return resolved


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
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(url, wait_until="domcontentloaded", timeout=45000)

        for btn_text in ["Yes, I agree", "Accept additional cookies", "Reject additional cookies"]:
            btn = page.get_by_role("button", name=btn_text)
            if btn.count() > 0:
                try:
                    btn.first.click(timeout=3000)
                except Exception:
                    pass
                break

        lineups_tab = page.get_by_text("Line-ups", exact=True)
        if lineups_tab.count() > 0:
            try:
                lineups_tab.first.scroll_into_view_if_needed(timeout=5000)
                lineups_tab.first.click(timeout=5000)
            except Exception:
                pass

        try:
            page.locator("text=Formation:").last.wait_for(state="attached", timeout=20000)
        except Exception:
            page.wait_for_timeout(3000)

        page.wait_for_timeout(1500)
        html = page.content()
        browser.close()
        return html


def parse_team_block(lines: list[str], squad_lookup: dict[str, str]) -> tuple[list[dict], list[dict]]:
    starters = []
    subs = []
    seen_numbers = set()
    in_subs_section = False

    i = 0
    while i < len(lines):
        line = lines[i]
        low = line.lower()

        if low in {"substitutes", "subs"}:
            in_subs_section = True
            i += 1
            continue

        if len(starters) >= 11 and (line.startswith("Manager:") or line.startswith("Formation:")):
            break

        if line.isdigit() and 1 <= int(line) <= 99 and (i + 1) < len(lines):
            num = int(line)
            next_line = lines[i + 1]
            cleaned_name = _clean_bbc_player_name(next_line)
            if (
                cleaned_name
                and not next_line.isdigit()
                and not re.match(r"^\d{1,3}['’]$", next_line)
                and num not in seen_numbers
            ):
                seen_numbers.add(num)
                entry = {
                    "number": num,
                    "name": resolve_full_name(cleaned_name, squad_lookup, shirt_number=num),
                }
                if not in_subs_section and len(starters) < 11:
                    starters.append(entry)
                else:
                    subs.append(entry)
                i += 2
                continue

        i += 1

    return starters, subs


def fetch_fraserburgh_bbc_lineup(url: str, squad_file: str = "assets/squad.json") -> dict:
    squad_path = Path(squad_file)
    raw_squad = json.loads(squad_path.read_text(encoding="utf-8")) if squad_path.exists() else {}
    squad_lookup = {normalize_lookup_key(k): v for k, v in raw_squad.items()}

    html = fetch_rendered_html(url)
    soup = BeautifulSoup(html, "html.parser")
    all_lines = [line.strip() for line in soup.get_text("\n", strip=True).splitlines() if line.strip()]

    candidate_indices = [
        idx for idx, line in enumerate(all_lines)
        if line == "Fraserburgh" and any("Manager:" in x or "Formation:" in x for x in all_lines[idx : idx + 6])
    ]

    if not candidate_indices:
        candidate_indices = [idx for idx, line in enumerate(all_lines) if line == "Fraserburgh"]

    for start_idx in candidate_indices:
        slice_lines = all_lines[start_idx + 1 : start_idx + 180]
        starters, subs = parse_team_block(slice_lines, squad_lookup)
        if len(starters) >= 11:
            return order_lineup(starters, subs)

    return {"starters": [], "subs": []}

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

        # Wait for the Line-ups section ("Formation:" or "Fraserburgh") to render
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
            if ("." in next_line or " " in next_line) and not next_line.isdigit() and num not in seen_numbers:
                seen_numbers.add(num)
                entry = {"number": num, "name": resolve_full_name(next_line, squad_lookup)}
                if not in_subs_section and len(starters) < 11:
                    starters.append(entry)
                else:
                    subs.append(entry)
                i += 2
                continue

        m = re.match(r"^(\d{1,2})\s+([A-Za-zÀ-ÿ].+)$", line)
        if m:
            num = int(m.group(1))
            raw_name = m.group(2).strip()
            if ("." in raw_name or " " in raw_name) and num not in seen_numbers:
                seen_numbers.add(num)
                entry = {"number": num, "name": resolve_full_name(raw_name, squad_lookup)}
                if not in_subs_section and len(starters) < 11:
                    starters.append(entry)
                else:
                    subs.append(entry)
                i += 1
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
        slice_lines = all_lines[start_idx + 1 : start_idx + 140]
        starters, subs = parse_team_block(slice_lines, squad_lookup)
        if len(starters) >= 11:
            return order_lineup(starters, subs)

    print("DEBUG: Total lines extracted:", len(all_lines))
    for idx, line in enumerate(all_lines):
        if "fraserburgh" in line.lower() or "vitols" in line.lower() or "cowie" in line.lower():
            print(f"DEBUG [{idx}]:", all_lines[max(0, idx - 2) : idx + 15])

    return {"starters": [], "subs": []}

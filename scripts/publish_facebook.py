import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from broch_online_check import DEFAULT_MATCH_URL, check_broch_match
from fetch_bbc_lineup import fetch_fraserburgh_bbc_lineup
from generate_lineup import generate_lineup_graphic

try:
    from fetch_bbc_url import find_fraserburgh_bbc_url
except ModuleNotFoundError:
    find_fraserburgh_bbc_url = None

INVALID_PLAYER_NAMES = {
    "w", "d", "l",
    "brora rangers", "inverurie loco works", "banks o' dee", "banks o dee",
    "formartine united", "fraserburgh", "the broch", "rothes", "keith",
    "huntly", "buckie thistle", "nairn county", "strathspey thistle",
    "clachnacuddin", "wick academy", "lossiemouth", "turriff united",
    "deveronvale", "brechin city",
}


def _strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(ch)
    )


def _normalize_key(name: str) -> str:
    cleaned = _strip_accents(name).lower()
    cleaned = re.sub(r"\(c\)", "", cleaned)
    cleaned = re.sub(r"[^a-z.\s-]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _load_squad_lookup(squad_file: str = "assets/squad.json") -> dict[str, str]:
    path = Path(squad_file)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {_normalize_key(k): _strip_accents(v) for k, v in raw.items()}


def _resolve_name(raw_name: str, squad_lookup: dict[str, str]) -> str:
    cleaned = re.sub(r"\(c\)", "", raw_name, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    key = _normalize_key(cleaned)

    if key in squad_lookup:
        return squad_lookup[key]

    no_dots = key.replace(".", "")
    for k, full_name in squad_lookup.items():
        if k.replace(".", "") == no_dots:
            return full_name

    parts = no_dots.split()
    if parts:
        surname = parts[-1]
        matches = [
            full_name for full_name in squad_lookup.values()
            if _normalize_key(full_name).split()[-1] == surname
        ]
        if len(matches) == 1:
            return matches[0]

    return _strip_accents(cleaned)


def parse_lineup_text(text: str, squad_lookup: dict[str, str]) -> dict:
    starters: list[dict] = []
    subs: list[dict] = []
    in_subs = False

    tokens = [part.strip() for part in re.split(r"[\r\n;|]+", text) if part.strip()]
    for line in tokens:
        low_clean = line.lower().rstrip(":")
        if low_clean in {"subs", "substitutes", "bench"}:
            in_subs = True
            continue
        if low_clean in {"xi", "starting xi", "starters", "lineup", "line up"}:
            in_subs = False
            continue

        m = re.match(r"^(\d{1,2})\s*[.)-]?\s+(.+)$", line)
        if not m:
            continue

        num = int(m.group(1))
        name = _resolve_name(m.group(2), squad_lookup)
        entry = {"number": num, "name": name}

        if not in_subs and len(starters) < 11:
            starters.append(entry)
        else:
            subs.append(entry)

    return {"starters": starters, "subs": subs}


def _is_valid_lineup(starters: list[dict], subs: list[dict]) -> bool:
    if len(starters) != 11:
        return False
    for p in starters + subs:
        num = p.get("number")
        name = _normalize_key(str(p.get("name", "")))
        if not isinstance(num, int) or not (1 <= num <= 99):
            return False
        if not name or name in INVALID_PLAYER_NAMES:
            return False
    return True


def publish_photo_to_page(page_id: str, token: str, image_path: str, caption: str) -> dict:
    url = "https://graph.facebook.com/v27.0/" + page_id + "/photos"
    with open(image_path, "rb") as img_file:
        resp = requests.post(
            url,
            data={"caption": caption, "access_token": token},
            files={"source": img_file},
            timeout=30,
        )
    resp.raise_for_status()
    return resp.json()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--broch-url",
        default=DEFAULT_MATCH_URL,
        help="thebroch.online match page URL for today's First Team check",
    )
    parser.add_argument(
        "--bbc-url",
        default="",
        help="Optional explicit BBC Sport match URL",
    )
    parser.add_argument(
        "--auto-fetch",
        action="store_true",
        help="Auto-discover BBC Sport URL after verifying today's Broch match",
    )
    parser.add_argument(
        "--lineup-text",
        default="",
        help="Optional manual lineup override (11 starters, then SUBS followed by subs)",
    )
    parser.add_argument(
        "--caption",
        default="Your Broch line up for today's match",
    )
    parser.add_argument(
        "--output",
        default="broch_lineup.jpg",
    )
    args = parser.parse_args()

    squad_lookup = _load_squad_lookup()
    dry_run = os.getenv("DRY_RUN", "true").lower() == "true"

    if args.lineup_text.strip():
        lineup = parse_lineup_text(args.lineup_text, squad_lookup)
    else:
        check = check_broch_match(args.broch_url)
        print("Broch match check:", json.dumps(check))
        if not check["ok"]:
            raise RuntimeError(f"Auto-fetch blocked: {check['reason']}")

        bbc_url = args.bbc_url.strip()
        if not bbc_url and args.auto_fetch:
            if find_fraserburgh_bbc_url is None:
                raise RuntimeError(
                    "scripts/fetch_bbc_url.py not found; provide --bbc-url or --lineup-text."
                )
            bbc_url = find_fraserburgh_bbc_url() or ""
        if not bbc_url:
            raise RuntimeError(
                "No BBC URL available. Supply --bbc-url, enable --auto-fetch, or pass --lineup-text."
            )

        lineup = fetch_fraserburgh_bbc_lineup(bbc_url)

    print("Using lineup:", json.dumps(lineup, indent=2))
    starters = lineup.get("starters", []) if isinstance(lineup, dict) else []
    subs = lineup.get("subs", []) if isinstance(lineup, dict) else []

    if not _is_valid_lineup(starters, subs):
        raise RuntimeError(
            f"Invalid lineup data (starters={len(starters)}). Likely not a valid match lineup yet "
            f"or matched a fixtures/form table. Pass --lineup-text or an explicit BBC match URL."
        )

    image_path = generate_lineup_graphic(
        starters=starters,
        subs=subs,
        output_path=args.output,
    )

    if dry_run:
        print("DRY_RUN=true: Generated " + image_path + " without posting to Facebook.")
        return

    page_id = os.environ["FACEBOOK_PAGE_ID"]
    token = os.environ["FACEBOOK_PAGE_TOKEN"]
    result = publish_photo_to_page(page_id, token, image_path, args.caption)
    print("Published to Facebook:", json.dumps(result))


if __name__ == "__main__":
    main()

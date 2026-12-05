import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from generate_lineup import generate_lineup_graphic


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
    parser.add_argument("--lineup-json", default="", help="Path to JSON file containing starters and subs")
    parser.add_argument("--lineup-text", default="", help="Raw text lines of starters and subs")
    parser.add_argument("--caption", default="Your Broch line up for today's match")
    parser.add_argument("--output", default="broch_lineup.jpg")
    args = parser.parse_args()

    squad_lookup = _load_squad_lookup()
    dry_run = os.getenv("DRY_RUN", "true").lower() == "true"

    if args.lineup_json and Path(args.lineup_json).exists():
        data = json.loads(Path(args.lineup_json).read_text(encoding="utf-8"))
        starters = [
            {"number": int(p["number"]), "name": _resolve_name(str(p["name"]), squad_lookup)}
            for p in data.get("starters", [])
        ]
        subs = [
            {"number": int(p["number"]), "name": _resolve_name(str(p["name"]), squad_lookup)}
            for p in data.get("subs", [])
        ]
        lineup = {"starters": starters, "subs": subs}
    elif args.lineup_text.strip():
        lineup = parse_lineup_text(args.lineup_text, squad_lookup)
    else:
        raise RuntimeError("No lineup provided. Pass --lineup-text or --lineup-json.")

    print("Using lineup:", json.dumps(lineup, indent=2))
    starters = lineup.get("starters", [])
    subs = lineup.get("subs", [])

    if len(starters) < 11:
        raise RuntimeError(f"Expected 11 starters, got {len(starters)}.")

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

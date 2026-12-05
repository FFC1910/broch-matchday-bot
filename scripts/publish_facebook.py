import argparse
import json
import os
import sys
from pathlib import Path
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fetch_bbc_lineup import fetch_fraserburgh_bbc_lineup
from generate_lineup import generate_lineup_graphic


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
    parser.add_argument("--bbc-url", required=True, help="BBC Sport live/match URL")
    parser.add_argument("--caption", default="BROCH LINE UP #FraserburghFC #BackTheBroch")
    parser.add_argument("--output", default="broch_lineup.jpg")
    args = parser.parse_args()

    dry_run = os.getenv("DRY_RUN", "true").lower() == "true"
    lineup = fetch_fraserburgh_bbc_lineup(args.bbc_url)

    print("Fetched lineup:", json.dumps(lineup, indent=2))
    starters = lineup.get("starters", []) if isinstance(lineup, dict) else []
    subs = lineup.get("subs", []) if isinstance(lineup, dict) else []

    if len(starters) < 11:
        raise RuntimeError(
            "Expected 11 starters, got " + str(len(starters)) + ". Lineup may not be published or parsed yet."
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

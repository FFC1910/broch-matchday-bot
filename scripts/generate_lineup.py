import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

TRAILING_POSITIONS = {
    "goalkeeper",
    "gk",
    "defender",
    "def",
    "midfielder",
    "mid",
    "striker",
    "forward",
    "fwd",
    "substitute",
    "substitutes",
    "sub",
    "subs",
}


def draw_outlined_text(draw, xy, text, font, fill=(255, 255, 255), stroke_width=4, anchor="la"):
    draw.text(
        xy,
        text,
        font=font,
        fill=fill,
        stroke_width=stroke_width,
        stroke_fill=(0, 0, 0),
        anchor=anchor,
    )


def _extract_raw_number_and_name(player: dict) -> tuple[str, str]:
    if not isinstance(player, dict):
        return "", str(player or "").strip()

    num = str(
        player.get("number")
        or player.get("shirt_number")
        or player.get("shirt")
        or ""
    ).strip()

    name = ""
    for key in ("name", "player_name", "full_name", "player", "display_name"):
        val = player.get(key)
        if isinstance(val, str) and val.strip():
            name = val.strip()
            break

    return num, name


def format_player(player: dict) -> str:
    raw_num, raw_name = _extract_raw_number_and_name(player)

    if raw_name.startswith("{") and "name" in raw_name:
        m = re.search(r"['\"]name['\"]\s*:\s*['\"]([^'\"]+)['\"]", raw_name)
        if m:
            raw_name = m.group(1).strip()

    cleaned = re.sub(r"\s+", " ", raw_name).strip()
    num_match = re.match(r"^(\d{1,2})\s*[.)-]?\s+(.*)$", cleaned)
    if num_match:
        if not raw_num:
            raw_num = num_match.group(1)
        cleaned = num_match.group(2).strip()

    cleaned = re.sub(r"[^A-Za-zÀ-ÿ.\s'-]", " ", cleaned)
    words = [w for w in re.sub(r"\s+", " ", cleaned).strip().split()]

    while len(words) > 1 and words[-1].lower().strip(".") in TRAILING_POSITIONS:
        words.pop()

    name_str = " ".join(words).strip()
    formatted_name = " ".join(
        "Mc" + part[2:].upper() if part.lower().startswith("mc") and len(part) > 2 else part.upper()
        for part in name_str.split()
    )

    if raw_num and formatted_name:
        return f"{raw_num}. {formatted_name}"
    if formatted_name:
        return formatted_name
    return f"{raw_num}." if raw_num else ""


def _fit_font(
    draw,
    text: str,
    font_path: str,
    start_size: int,
    min_size: int,
    max_right_x: int,
    x: int,
) -> ImageFont.FreeTypeFont:
    size = start_size
    font = ImageFont.truetype(font_path, size=size)
    while size > min_size:
        bbox = draw.textbbox((x, 0), text, font=font, anchor="la")
        if bbox[2] <= max_right_x:
            break
        size -= 2
        font = ImageFont.truetype(font_path, size=size)
    return font


def generate_lineup_graphic(
    starters: list[dict],
    subs: list[dict],
    bg_path: str = "assets/lineup_bg.png",
    font_path: str = "assets/Montserrat-ExtraBold.ttf",
    output_path: str = "broch_lineup.jpg",
) -> str:
    img = Image.open(bg_path).convert("RGBA")
    width, _ = img.size
    draw = ImageDraw.Draw(img)

    xi_font_size = 42
    subs_font_size = 32
    right_margin = width - 40

    xi_x = 45
    xi_start_y = 485
    xi_row_gap = 62

    for idx, player in enumerate(starters[:11]):
        y = xi_start_y + (idx * xi_row_gap)
        label = format_player(player)
        font = _fit_font(draw, label, font_path, xi_font_size, 28, 565, xi_x)
        draw_outlined_text(
            draw,
            (xi_x, y),
            label,
            font=font,
            stroke_width=4,
            anchor="la",
        )

    subs_x = 585
    subs_start_y = xi_start_y + xi_row_gap
    subs_row_gap = 48

    subs_header_font = ImageFont.truetype(font_path, size=subs_font_size)
    draw_outlined_text(
        draw,
        (subs_x, subs_start_y),
        "SUBS",
        font=subs_header_font,
        stroke_width=4,
        anchor="la",
    )

    for idx, player in enumerate(subs[:9]):
        y = subs_start_y + ((idx + 1) * subs_row_gap)
        label = format_player(player)
        font = _fit_font(draw, label, font_path, subs_font_size, 22, right_margin, subs_x)
        draw_outlined_text(
            draw,
            (subs_x, y),
            label,
            font=font,
            stroke_width=4,
            anchor="la",
        )

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(output_path, quality=95)
    return output_path

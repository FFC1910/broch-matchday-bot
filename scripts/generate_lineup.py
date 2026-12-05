import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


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


def _clean_player_parts(player: dict) -> tuple[str, str]:
    raw_num = str(player.get("number", "")).strip()
    raw_name = str(player.get("name", "")).strip()

    # If a stringified dict was passed, pull out number and name cleanly
    if raw_name.startswith("{") and "name" in raw_name:
        m_name = re.search(r"['\"]name['\"]\s*:\s*['\"]([^'\"]+)['\"]", raw_name)
        m_num = re.search(r"['\"]number['\"]\s*:\s*['\"]?(\d+)['\"]?", raw_name)
        if m_name:
            raw_name = m_name.group(1).strip()
        if not raw_num and m_num:
            raw_num = m_num.group(1).strip()

    # Take the first segment before any comma/newline and keep letters, spaces, hyphens, apostrophes
    first_segment = re.split(r"[,\n]+", raw_name)[0].strip()
    name = re.sub(r"[^A-Za-zÀ-ÿ\s'-]", "", first_segment)
    name = re.sub(r"\s+", " ", name).strip()

    # Strip any leading duplicate shirt number like "1. " or "1 "
    num_match = re.match(r"^(\d{1,2})\s*[.)-]?\s+(.*)$", name)
    if num_match:
        if not raw_num:
            raw_num = num_match.group(1)
        name = num_match.group(2).strip()

    return raw_num, name


def format_player(player: dict) -> str:
    num, name = _clean_player_parts(player)
    formatted_name = " ".join(
        "Mc" + part[2:].upper() if part.lower().startswith("mc") and len(part) > 2 else part.upper()
        for part in name.split()
    )
    return f"{num}. {formatted_name}" if num else formatted_name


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
    subs_font_size = 36
    right_margin = width - 40

    xi_x = 45
    xi_start_y = 485
    xi_row_gap = 64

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
    subs_row_gap = 62

    subs_header_font = ImageFont.truetype(font_path, size=subs_font_size)
    draw_outlined_text(
        draw,
        (subs_x, subs_start_y),
        "SUBS",
        font=subs_header_font,
        stroke_width=4,
        anchor="la",
    )

    for idx, player in enumerate(subs):
        y = subs_start_y + ((idx + 1) * subs_row_gap)
        label = format_player(player)
        font = _fit_font(draw, label, font_path, subs_font_size, 24, right_margin, subs_x)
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

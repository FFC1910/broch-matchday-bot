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


def format_player(player: dict) -> str:
    name = player["name"].strip()
    formatted_name = " ".join(
        "Mc" + part[2:].upper() if part.lower().startswith("mc") and len(part) > 2 else part.upper()
        for part in name.split()
    )
    return f"{player['number']}. {formatted_name}"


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

    title_font = ImageFont.truetype(font_path, size=112)
    xi_font = ImageFont.truetype(font_path, size=42)
    subs_font = ImageFont.truetype(font_path, size=36)

    draw_outlined_text(
        draw,
        (width // 2, 315),
        "BROCH LINE UP",
        font=title_font,
        stroke_width=8,
        anchor="ma",
    )

    xi_x = 45
    xi_start_y = 485
    xi_row_gap = 64

    for idx, player in enumerate(starters[:11]):
        y = xi_start_y + (idx * xi_row_gap)
        draw_outlined_text(
            draw,
            (xi_x, y),
            format_player(player),
            font=xi_font,
            stroke_width=4,
            anchor="la",
        )

    subs_x = 585
    subs_start_y = xi_start_y + xi_row_gap
    subs_row_gap = 62

    draw_outlined_text(
        draw,
        (subs_x, subs_start_y),
        "SUBS",
        font=subs_font,
        stroke_width=4,
        anchor="la",
    )

    for idx, player in enumerate(subs):
        y = subs_start_y + ((idx + 1) * subs_row_gap)
        draw_outlined_text(
            draw,
            (subs_x, y),
            format_player(player),
            font=subs_font,
            stroke_width=4,
            anchor="la",
        )

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(output_path, quality=95)
    return output_path

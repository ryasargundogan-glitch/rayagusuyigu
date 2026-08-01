"""Görev Planlayıcı PWA ikonlarını üretir (192x192, 512x512, maskable dahil)."""
from PIL import Image, ImageDraw, ImageFont
import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "icons")
os.makedirs(OUT, exist_ok=True)

BG = (15, 15, 26)       # --bg
ACCENT = (31, 106, 165)  # --accent
ACCENT2 = (41, 128, 185)  # --accent2


def draw_icon(size, safe_margin_ratio):
    img = Image.new("RGB", (size, size), BG)
    d = ImageDraw.Draw(img)
    margin = int(size * safe_margin_ratio)

    # rounded square background
    d.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=int(size * 0.18),
        fill=ACCENT,
    )

    # checklist glyph
    pad = margin + int(size * 0.14)
    line_h = int(size * 0.09)
    gap = int(size * 0.16)
    box = int(size * 0.09)
    for i in range(3):
        y = pad + i * gap
        # checkbox
        d.rounded_rectangle([pad, y, pad + box, y + box], radius=box // 4,
                             outline=(232, 232, 240), width=max(2, size // 60))
        if i < 2:
            d.line([pad + box * 0.2, y + box * 0.55, pad + box * 0.45, y + box * 0.8],
                    fill=(232, 232, 240), width=max(2, size // 60))
            d.line([pad + box * 0.45, y + box * 0.8, pad + box * 0.85, y + box * 0.15],
                    fill=(232, 232, 240), width=max(2, size // 60))
        # line
        lx = pad + box + int(size * 0.06)
        d.rounded_rectangle(
            [lx, y + box * 0.3, size - margin - int(size * 0.14), y + box * 0.7],
            radius=box // 4, fill=(232, 232, 240, 180) if False else (200, 210, 225),
        )

    return img


# standard icon (any purpose)
draw_icon(192, 0.06).save(os.path.join(OUT, "icon-192.png"))
draw_icon(512, 0.06).save(os.path.join(OUT, "icon-512.png"))

# maskable icon needs bigger safe zone (content within ~80% center circle)
draw_icon(192, 0.16).save(os.path.join(OUT, "icon-maskable-192.png"))
draw_icon(512, 0.16).save(os.path.join(OUT, "icon-maskable-512.png"))

print("icons written to", OUT)

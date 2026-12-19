"""Antialiased appearance icons, independent of symbol-font availability."""
import math
from PIL import Image, ImageDraw, ImageFont, ImageTk
from ui_fonts import FONT_FOLDER


def sidebar_icon(root, name, color):
    """Small, theme-colored line icons for the workspace menu."""
    size = max(16, round(16 * float(root.tk.call("tk", "scaling")) / (96 / 72)))
    image = Image.new("RGBA", (80, 64))
    draw = ImageDraw.Draw(image)

    def line(points):
        draw.line([(round(x * 4), round(y * 4)) for x, y in points],
                  fill=color, width=5, joint="curve")

    if name == "settings":
        teeth = []
        for index in range(32):
            angle = index * math.tau / 32
            radius = 6.6 if index % 4 in (1, 2) else 5.1
            teeth.append((8 + radius * math.cos(angle), 8 + radius * math.sin(angle)))
        line(teeth + teeth[:1])
        draw.ellipse((24, 24, 40, 40), outline=color, width=5)
    elif name == "match":
        line([(1, 8), (4, 8), (6, 4), (9, 12), (11, 7), (15, 7)])
    elif name == "falling":
        for x, y in ((3, 5), (8, 2), (13, 7)):
            line([(x, y), (x, y + 4)])
        line([(1, 14), (15, 14)])
    elif name == "piano":
        line([(2, 3), (14, 3), (14, 13), (2, 13), (2, 3)])
        for x in (6, 10):
            line([(x, 3), (x, 13)])
            draw.rectangle((x * 4 - 3, 13, x * 4 + 3, 32), fill=color)
    elif name == "open":
        line([(2, 12), (2, 4), (6, 4), (8, 6), (14, 6)])
        line([(2, 12), (4, 7), (15, 7), (13, 12), (2, 12)])
    elif name == "trash":
        line([(3, 4), (13, 4)])
        line([(6, 4), (6, 2), (10, 2), (10, 4)])
        line([(4.5, 4), (5.2, 13.5), (10.8, 13.5), (11.5, 4)])
        line([(7, 6.8), (7, 11.2)])
        line([(9, 6.8), (9, 11.2)])
    else:
        line([(4, 2), (10, 2), (13, 5), (13, 14), (4, 14), (4, 2)])
        if name == "new":
            line([(6, 9), (11, 9)])
            line([(8.5, 6.5), (8.5, 11.5)])
        else:
            line([(6, 7), (11, 7)])
            line([(6, 10), (11, 10)])
    return ImageTk.PhotoImage(image.resize((round(size * 1.25), size), Image.Resampling.LANCZOS), master=root)


def theme_icon(root, name, color):
    size = max(32, round(32 * float(root.tk.call("tk", "scaling")) / (96 / 72)))
    factor = 4
    mask = Image.new("L", (128, 128))
    draw = ImageDraw.Draw(mask)
    if name == "Light":
        draw.ellipse((43, 43, 85, 85), outline=255, width=7)
        for index in range(8):
            angle = index * math.pi / 4
            draw.line((64 + math.cos(angle) * 35, 64 + math.sin(angle) * 35,
                       64 + math.cos(angle) * 49, 64 + math.sin(angle) * 49), fill=255, width=7)
    else:
        draw.ellipse((25, 22, 101, 101), fill=255)
        draw.ellipse((48, 10, 114, 79), fill=0)
        if name == "Midnight":
            draw.polygon([(99, 26), (103, 36), (114, 40), (103, 44), (99, 54), (95, 44), (84, 40), (95, 36)], fill=255)
    image = Image.new("RGBA", mask.size, color)
    image.putalpha(mask)
    return ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS), master=root)


def language_flag(root, code):
    flag = Image.new("RGB", (120, 80), {"en": "#012169", "zh-TW": "#fe0000", "id": "white"}[code])
    draw = ImageDraw.Draw(flag)
    if code == "id":
        draw.rectangle((0, 0, 119, 39), fill="#ce1126")
    elif code == "zh-TW":
        draw.rectangle((0, 0, 59, 39), fill="#000095")
        points = []
        for index in range(24):
            angle = index * math.pi / 12
            radius = 15 if index % 2 == 0 else 9
            points.append((30 + radius * math.cos(angle), 20 + radius * math.sin(angle)))
        draw.polygon(points, fill="white")
        draw.ellipse((21, 11, 39, 29), fill="#000095")
        draw.ellipse((22, 12, 38, 28), fill="white")
    else:
        for diagonal in ((0, 0, 120, 80), (0, 80, 120, 0)):
            draw.line(diagonal, fill="white", width=15)
            draw.line(diagonal, fill="#c8102e", width=5)
        for axis in ((60, 0, 60, 80), (0, 40, 120, 40)):
            draw.line(axis, fill="white", width=24)
        for axis in ((60, 0, 60, 80), (0, 40, 120, 40)):
            draw.line(axis, fill="#c8102e", width=14)
    preview = Image.new("RGBA", (112, 80))
    preview.paste(flag.resize((102, 68), Image.Resampling.LANCZOS), (5, 6))
    return ImageTk.PhotoImage(preview, master=root)


def text_size_preview(root, index, palette):
    scale = 4
    image = Image.new("RGBA", (112 * scale, 80 * scale))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 447, 319), radius=20, fill=palette["workspace"],
                           outline=palette["border"], width=4)
    font = ImageFont.truetype(str(FONT_FOLDER / "RobotoSlab-Bold.ttf"), (24, 34, 44)[index] * scale)
    draw.text((56 * scale, 44 * scale), "Aa", font=font, anchor="mm", fill=palette["text"])
    draw.line((26 * scale, 65 * scale, 86 * scale, 65 * scale), fill=palette["border"], width=4)
    draw.line((26 * scale, 65 * scale, (40 + 14 * index) * scale, 65 * scale),
              fill=palette["accent"], width=8)
    return ImageTk.PhotoImage(image.resize((112, 80), Image.Resampling.LANCZOS), master=root)


def theme_preview(root, palette):
    """Small window preview; each card retains its own theme colors."""
    scale = 4
    image = Image.new("RGBA", (112 * scale, 80 * scale))
    draw = ImageDraw.Draw(image)
    def rect(box, fill, radius=0):
        box = tuple(round(value * scale) for value in box)
        if radius:
            draw.rounded_rectangle(box, radius=radius * scale, fill=fill)
        else:
            draw.rectangle(box, fill=fill)
    rect((0, 0, 111, 79), palette["workspace"], 5)
    rect((0, 0, 111, 14), palette["header"], 5)
    rect((0, 10, 111, 14), palette["header"])
    rect((0, 15, 24, 79), palette["surface"])
    rect((4, 21, 20, 25), palette["accent"], 1)
    rect((4, 31, 19, 33), palette["border"])
    rect((4, 40, 19, 42), palette["border"])
    rect((35, 24, 100, 74), "white", 2)
    for y in (39, 43, 47, 51, 55):
        rect((42, y, 93, y + .4), "#52647b")
    for x, y in ((52, 51), (65, 47), (78, 43)):
        draw.ellipse((x * scale, y * scale, (x + 4) * scale, (y + 2) * scale), fill="#203853")
        rect((x + 3, y - 10, x + 3.5, y + 1), "#203853")
    return ImageTk.PhotoImage(image.resize((112, 80), Image.Resampling.LANCZOS), master=root)


def rounded_plus_button(root, outer_bg, fill, fg, size=42, radius=10):
    """Crisp antialiased rounded-square icon button containing a centered '+' sign."""
    scale = 4
    dim = size * scale
    image = Image.new("RGBA", (dim, dim), outer_bg)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, dim - 1, dim - 1), radius=radius * scale, fill=fill)
    center = dim / 2
    arm = round(size * 0.21 * scale)
    half_stroke = max(2, round(size * 0.032 * scale))
    bar_r = half_stroke
    draw.rounded_rectangle(
        (round(center - arm), round(center - half_stroke), round(center + arm), round(center + half_stroke)),
        radius=bar_r,
        fill=fg,
    )
    draw.rounded_rectangle(
        (round(center - half_stroke), round(center - arm), round(center + half_stroke), round(center + arm)),
        radius=bar_r,
        fill=fg,
    )
    return ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS), master=root)


def compose_preview(root, palette, width=220, height=166):
    """Minimal sheet-and-keyboard artwork for the Home Compose mode panel."""
    scale = 4
    w, h = width * scale, height * scale
    image = Image.new("RGBA", (w, h), palette["surface"])
    draw = ImageDraw.Draw(image)

    # Soft rounded backdrop inside the compose card.
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=12 * scale, fill=palette["workspace"])

    # Miniature white sheet music card floating above the keyboard.
    px1, py1, px2, py2 = 22 * scale, 14 * scale, (width - 22) * scale, (height - 52) * scale
    draw.rounded_rectangle((px1 + 3 * scale, py1 + 3 * scale, px2 + 3 * scale, py2 + 3 * scale),
                           radius=6 * scale, fill=palette["border"])
    draw.rounded_rectangle((px1, py1, px2, py2), radius=6 * scale, fill="#ffffff",
                           outline=palette["border"], width=scale)

    # Two miniature 5-line staves + subtle notes + warm playhead cursor.
    sx1, sx2 = px1 + 14 * scale, px2 - 14 * scale
    for staff_y in (py1 + 22 * scale, py1 + 60 * scale):
        gap = 5 * scale
        for i in range(5):
            y = staff_y + i * gap
            draw.line((sx1, y, sx2, y), fill="#c7d0df", width=scale)
        for frac in (0, 0.5, 1.0):
            bx = round(sx1 + (sx2 - sx1) * frac)
            draw.line((bx, staff_y, bx, staff_y + 4 * gap), fill="#a8b4c8", width=scale)

    # Playhead bar & a few stylized notes on the first staff.
    play_x = sx1 + round((sx2 - sx1) * 0.68)
    draw.rectangle((play_x - 2 * scale, py1 + 16 * scale, play_x + 2 * scale, py1 + 48 * scale),
                   fill=palette["accent"])
    note_color = "#24344d"
    for frac, step in ((0.14, 3), (0.30, 2), (0.46, 1), (0.60, 2)):
        nx = sx1 + round((sx2 - sx1) * frac)
        ny = py1 + 22 * scale + step * 5 * scale
        draw.ellipse((nx - 4 * scale, ny - 3 * scale, nx + 4 * scale, ny + 3 * scale), fill=note_color)
        draw.line((nx + 3 * scale, ny, nx + 3 * scale, ny - 15 * scale), fill=note_color, width=2 * scale)

    # Miniature piano keyboard strip along the bottom.
    kx1, ky1, kx2, ky2 = 16 * scale, (height - 44) * scale, (width - 16) * scale, (height - 10) * scale
    draw.rounded_rectangle((kx1, ky1, kx2, ky2), radius=5 * scale, fill="#ffffff",
                           outline=palette["border"], width=scale)
    white_count = 10
    key_w = (kx2 - kx1) / white_count
    highlight_white = {2, 5}
    for i in range(white_count):
        x1 = round(kx1 + i * key_w)
        x2 = round(kx1 + (i + 1) * key_w)
        if i in highlight_white:
            draw.rectangle((x1 + scale, ky1 + scale, x2 - scale, ky2 - scale), fill=palette["badge"])
        if i > 0:
            draw.line((x1, ky1, x1, ky2), fill=palette["border"], width=scale)
    black_after = {0, 1, 3, 4, 5, 7, 8}
    bh = round((ky2 - ky1) * 0.58)
    bw = round(key_w * 0.58)
    for i in black_after:
        cx = round(kx1 + (i + 1) * key_w)
        draw.rounded_rectangle((cx - bw // 2, ky1, cx + bw // 2, ky1 + bh),
                               radius=2 * scale, fill="#1f293d")

    return ImageTk.PhotoImage(image.resize((width, height), Image.Resampling.LANCZOS), master=root)

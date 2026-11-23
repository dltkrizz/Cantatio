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

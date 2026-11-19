"""Antialiased appearance icons, independent of symbol-font availability."""
import math
from PIL import Image, ImageDraw, ImageTk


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

"""Rounded image borders for native ttk buttons, preserving their behavior."""
from PIL import Image, ImageDraw, ImageTk


def configure_rounded_buttons(root, style, palette, theme, parent_background=None, base_style=None):
    cache = getattr(root, "_cantatio_button_assets", None)
    if cache is None:
        cache = root._cantatio_button_assets = {}
    roles = {
        "TButton": ("button", "hover"),
        "Action.TButton": ("button", "hover"),
        "Primary.TButton": ("accent", "accent"),
        "Nav.TButton": ("surface", "hover"),
        "Selected.Nav.TButton": ("badge", "hover"),
        "Session.Nav.TButton": ("button", "hover"),
        "Selected.Session.Nav.TButton": ("badge", "hover"),
        "Theme.TButton": ("button", "hover"),
        "Selected.Theme.TButton": ("badge", "hover"),
    }
    if base_style:
        roles = {base_style: roles.get(base_style, roles["TButton"])}
    parent_background = parent_background or palette["surface"]
    for key, (normal_color, hover_color) in roles.items():
        target = f"Rounded.{theme}.{parent_background.lstrip('#')}.{key}" if base_style else key
        element = f"Cantatio.{theme}.{parent_background.lstrip('#')}.{key}.rounded"
        if element not in cache:
            def image(color, focus=False, pressed=False, hovered=False):
                size, factor = 32, 4
                bitmap = Image.new("RGBA", (size * factor, size * factor), parent_background)
                draw = ImageDraw.Draw(bitmap)
                # Reserve space inside the widget, so hover growth doesn't
                # change its layout or move neighboring controls.
                inset = 2 if hovered else (11 if pressed else 8)
                bounds = (inset, inset, size * factor - inset - 1, size * factor - inset - 1)
                draw.rounded_rectangle(bounds, radius=7 * factor,
                                       fill=color, outline=palette["muted"] if focus else color,
                                       width=factor if focus else 1)
                if pressed:
                    shade = Image.new("RGBA", bitmap.size)
                    ImageDraw.Draw(shade).rounded_rectangle(bounds,
                                                            radius=7 * factor, fill=(0, 0, 0, 18))
                    bitmap = Image.alpha_composite(bitmap, shade)
                return ImageTk.PhotoImage(bitmap.resize((size, size), Image.Resampling.LANCZOS), master=root)
            normal = image(palette[normal_color])
            hover = image(palette[hover_color], hovered=True)
            pressed = image(palette[hover_color], pressed=True)
            disabled = image(palette["button"])
            focused = image(palette[normal_color], focus=True)
            cache[element] = [normal, hover, pressed, disabled, focused]
            style.element_create(element, "image", normal, ("disabled", disabled), ("pressed", pressed),
                                 ("active", hover), ("focus", focused), border=9, sticky="nsew")
        style.layout(target, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": "nsew"})]})]})])
        style.configure(target, background=parent_background)
        style.map(target, background=[("disabled", parent_background), ("active", parent_background)])
        if base_style:
            return target

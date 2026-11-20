"""Rounded image borders for native ttk buttons, preserving their behavior."""
from PIL import Image, ImageDraw, ImageTk


def configure_rounded_buttons(root, style, palette, theme, parent_background=None, base_style=None):
    cache = getattr(root, "_cantatio_button_assets", None)
    if cache is None:
        cache = root._cantatio_button_assets = {}
    layouts = getattr(root, "_cantatio_button_layouts", None)
    if layouts is None:
        layouts = root._cantatio_button_layouts = {}
    roles = {
        "TButton": ("button", "hover"),
        "Action.TButton": ("button", "hover"),
        "Primary.TButton": ("accent", "accent"),
        "Compact.TButton": ("button", "hover"),
        "Compact.Primary.TButton": ("accent", "accent"),
        "Nav.TButton": ("surface", "hover"),
        "Selected.Nav.TButton": ("badge", "badge"),
        "Session.Nav.TButton": ("surface", "hover"),
        "Selected.Session.Nav.TButton": ("badge", "badge"),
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
                selected = key.startswith("Selected.") and ".Nav." in key
                outline = {"Light": "#b5c1e9", "Dark": "#535e89", "Midnight": "#48557c"}[theme] if selected else color
                draw.rounded_rectangle(bounds, radius=7 * factor,
                                       fill=color, outline=palette["muted"] if focus else outline,
                                       width=factor if focus or selected else 1)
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
            compact = ".Nav." in f".{key}" or key.startswith("Compact.")
            style.element_create(element, "image", normal, ("disabled", disabled), ("pressed", pressed),
                                 ("active", hover), ("focus", focused), border=9,
                                 padding=0 if compact else 9, sticky="nsew")
        # A cached element can back a global style and a parent-specific style.
        # Rebind only when the target actually needs a different element.
        if layouts.get(target) != element:
            style.layout(target, [(element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": "nsew"})]})]})])
            style.configure(target, background=parent_background)
            style.map(target, background=[("disabled", parent_background), ("active", parent_background)])
            layouts[target] = element
        if base_style:
            return target


def configure_workspace_surfaces(root, style, palette, theme):
    if not hasattr(root, "_cantatio_surface_assets"):
        root._cantatio_surface_assets = {}
    cache = root._cantatio_surface_assets
    for role, background, fill, outline, radius in (
        ("flyout", "workspace", "surface", "border", 7),
        ("chip", "surface", "badge", "badge", 5),
    ):
        element = f"Cantatio.{theme}.{role}"
        if element not in cache:
            bitmap = Image.new("RGBA", (96, 96), palette[background])
            ImageDraw.Draw(bitmap).rounded_rectangle((0, 0, 95, 95), radius=radius * 4,
                                                    fill=palette[fill], outline=palette[outline], width=4)
            cache[element] = ImageTk.PhotoImage(bitmap.resize((24, 24), Image.Resampling.LANCZOS), master=root)
            style.element_create(element, "image", cache[element], border=8, padding=0, sticky="nsew")
        if getattr(root, "_cantatio_surface_theme", None) != theme:
            layout = {"sticky": "nsew"}
            if role == "chip":
                layout["children"] = [("Label.padding", {"sticky": "nsew", "children": [
                    ("Label.label", {"sticky": "nsew"})]})]
            style.layout("Flyout.TFrame" if role == "flyout" else "ScoreStatus.TLabel", [(element, layout)])
    root._cantatio_surface_theme = theme

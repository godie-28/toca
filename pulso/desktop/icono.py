"""Toca's icon (owner, 2026-11-30): the original corner triangle with its line underneath, in orange (#FF8A4C, the
orange of the streak number) on a #01130E tile.

One drawing, three uses: the tray icon (image()), the .exe icon (ico(), written at build time) and the SVG served to
the pages (svg(): tab icon and the logo in the bar). Drawn on a 256 grid.
"""
DARK = "#01130E"
ORANGE = "#FF8A4C"
RADIUS = 56
SHAPES = [
    [(56, 184), (200, 40), (200, 184)],                     # the triangle
    [(56, 204), (200, 204), (200, 216), (56, 216)],         # the line underneath
]


def svg(tile=True) -> str:
    """tile=False: only the orange drawing, cropped to it (the logo next to the name inside the app)."""
    polys = "".join(f'<polygon points="{" ".join(f"{x},{y}" for x, y in p)}"/>' for p in SHAPES)
    if not tile:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="56 40 144 176" role="img" aria-label="Toca">'
                f'<g fill="{ORANGE}">{polys}</g></svg>\n')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" aria-label="Toca">'
            f'<rect width="256" height="256" rx="{RADIUS}" fill="{DARK}"/><g fill="{ORANGE}">{polys}</g></svg>\n')


def image(size=64):
    """The icon as a Pillow image (drawn 4× larger, then reduced, for smooth edges)."""
    from PIL import Image, ImageDraw
    big = size * 4
    k = big / 256
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=RADIUS * k, fill=DARK)
    for p in SHAPES:
        d.polygon([(x * k, y * k) for x, y in p], fill=ORANGE)
    return img.resize((size, size), Image.LANCZOS)


def ico(path):
    """A Windows .ico with the usual sizes (the .exe, the taskbar, the Start menu)."""
    sizes = [16, 24, 32, 48, 64, 128, 256]
    image(256).save(path, format="ICO", sizes=[(s, s) for s in sizes],
                    append_images=[image(s) for s in sizes[:-1]])
    return path

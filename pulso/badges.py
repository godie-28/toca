"""Manual badges for projects and institutions (owner decisions, append-only).

A badge is a local SVG or PNG the owner chooses. Barrerapp validates it, copies it into its own storage
(<data>/badges/<sha256>/) and links the copy, never the original path: moving or deleting the source file
later changes nothing. Files are content-addressed and never deleted, so a badge shared by several projects
(an institution badge) cannot disappear because one project stops using it.

- SVG: parsed safely (no DOCTYPE/entities), rebuilt from an allowlist of drawing elements and attributes
  (no scripts, event handlers, external references, foreignObject, styles with url()), served as
  `mark.svg` with a restrictive CSP and always rendered through <img>. Vector is kept for every size.
- PNG: signature + header checked; with Pillow (bundled in the desktop build) the transparent margin is
  trimmed, the mark is centred on a square and px16…px96 derivatives are produced (Lanczos, a light unsharp
  mask at 16/24 px so the small sizes stay legible). The original is kept. Without Pillow the original is
  served and the browser scales it.

Resolution for a project's mark: its own badge → the badge of its confirmed institution → the approved emblem
of that institution (web/emblems.js) → the neutral placeholder. Removing a badge appends a link row with
badge_id NULL: it never touches the project, its history, progress or evidence.
"""
import hashlib
import json
import re
import shutil
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from . import config, institutions, timeutil

MAX_SVG = 512 * 1024
MAX_PNG = 4 * 1024 * 1024
MAX_PX = 4096
SIZES = (16, 24, 32, 48, 64, 96)          # XS 16 · S 24 · M 32 · L 48, and 2× for HiDPI
PNG_SIG = b"\x89PNG\r\n\x1a\n"
SVG_NS, XLINK_NS = "http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

ELEMENTS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "defs", "lineargradient",
            "radialgradient", "stop", "clippath", "mask", "use", "symbol", "title", "desc", "text", "tspan"}
ATTRS = {"d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "fx", "fy", "width", "height", "points",
         "transform", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit",
         "stroke-dasharray", "stroke-dashoffset", "opacity", "fill-opacity", "stroke-opacity", "fill-rule",
         "clip-rule", "viewbox", "preserveaspectratio", "id", "offset", "stop-color", "stop-opacity", "gradientunits",
         "gradienttransform", "spreadmethod", "clip-path", "mask", "maskunits", "maskcontentunits", "clippathunits",
         "href", "style", "font-family", "font-size", "font-weight", "text-anchor", "dominant-baseline", "display",
         "visibility", "vector-effect", "shape-rendering", "version"}
STYLE_PROPS = {"fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "opacity",
               "fill-opacity", "stroke-opacity", "fill-rule", "clip-rule", "stop-color", "stop-opacity", "display",
               "visibility", "font-family", "font-size", "font-weight", "text-anchor", "stroke-dasharray"}
DRAWABLE = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "use", "text"}
_BAD_VALUE = re.compile(r"javascript:|data:|expression\s*\(|@import|behavior\s*:", re.I)
_URL = re.compile(r"url\(\s*([^)]*)\)", re.I)


def root() -> Path:
    d = config.data_dir() / "badges"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------- validation ---------------------------------------------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _safe_value(name: str, value: str) -> str | None:
    if name == "style":                                    # declaration by declaration: keep the safe ones
        kept = []
        for decl in value.split(";"):
            if ":" not in decl:
                continue
            prop, val = (x.strip() for x in decl.split(":", 1))
            if prop.lower() in STYLE_PROPS and _safe_value(prop.lower(), val) is not None:
                kept.append(f"{prop}:{val}")
        return ";".join(kept) or None
    if _BAD_VALUE.search(value):
        return None
    for ref in _URL.findall(value):                       # only internal references: url(#id)
        if not ref.strip("'\" ").startswith("#"):
            return None
    if name == "href" and not value.startswith("#"):
        return None
    return value


def sanitize_svg(raw: bytes) -> tuple[bytes, dict]:
    if len(raw) > MAX_SVG:
        raise ValueError("El SVG es demasiado grande (máximo 512 KB)")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("El SVG no está en UTF-8")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ValueError("SVG no admitido: contiene DOCTYPE o entidades")
    try:
        src = ET.fromstring(text)
    except ET.ParseError:
        raise ValueError("El archivo no es un SVG válido")
    if _local(src.tag) != "svg":
        raise ValueError("El archivo no es un SVG (falta <svg>)")
    drawn = 0

    def clean(el):
        nonlocal drawn
        name = _local(el.tag)
        out = ET.Element(f"{{{SVG_NS}}}{name}" if name not in ("lineargradient", "radialgradient", "clippath")
                         else f"{{{SVG_NS}}}" + {"lineargradient": "linearGradient", "radialgradient": "radialGradient",
                                                 "clippath": "clipPath"}[name])
        for k, v in el.attrib.items():
            lk = _local(k) if k.startswith("{") else k.lower()
            if lk.startswith("on") or lk not in ATTRS:
                continue
            v = _safe_value(lk, v.strip())
            if v is None:
                continue
            real = {"viewbox": "viewBox", "preserveaspectratio": "preserveAspectRatio", "gradientunits": "gradientUnits",
                    "gradienttransform": "gradientTransform", "spreadmethod": "spreadMethod", "maskunits": "maskUnits",
                    "maskcontentunits": "maskContentUnits", "clippathunits": "clipPathUnits"}.get(lk, lk)
            out.set(f"{{{XLINK_NS}}}href" if k == f"{{{XLINK_NS}}}href" else real, v)
        if name in ("text", "tspan", "title", "desc") and el.text:
            out.text = el.text[:200]
        drawn += name in DRAWABLE
        for child in el:
            if _local(child.tag) in ELEMENTS:
                c = clean(child)
                if child.tail and name in ("text", "tspan"):
                    c.tail = child.tail[:200]
                out.append(c)
        return out

    svg = clean(src)
    if not drawn:
        raise ValueError("El SVG no contiene ningún dibujo")
    w, h = svg.get("width"), svg.get("height")
    if not svg.get("viewBox"):
        num = lambda v: float(re.match(r"[\d.]+", v or "").group()) if re.match(r"[\d.]+", v or "") else None
        if not (num(w) and num(h)):
            raise ValueError("El SVG no indica su tamaño (viewBox o width/height)")
        svg.set("viewBox", f"0 0 {num(w):g} {num(h):g}")
    for a in ("width", "height"):                          # scales to whatever box the UI gives it
        svg.attrib.pop(a, None)
    out = ET.tostring(svg, encoding="utf-8", xml_declaration=False)
    return out, {"kind": "svg"}


def png_size(raw: bytes) -> tuple[int, int]:
    if not raw.startswith(PNG_SIG) or raw[12:16] != b"IHDR" or len(raw) < 33:
        raise ValueError("El archivo no es un PNG válido")
    w, h = struct.unpack(">II", raw[16:24])
    if not (8 <= w <= MAX_PX and 8 <= h <= MAX_PX):
        raise ValueError(f"PNG fuera de rango ({w}×{h}); usa entre 8 y {MAX_PX} px por lado")
    return w, h


def _png_variants(raw: bytes, folder: Path) -> list[int]:
    try:
        from io import BytesIO
        from PIL import Image, ImageFilter
    except ImportError:
        return []
    try:
        im = Image.open(BytesIO(raw))
        im.verify()
        im = Image.open(BytesIO(raw)).convert("RGBA")
    except Exception:
        raise ValueError("El PNG está dañado")
    box = im.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if box:
        im = im.crop(box)                                  # trim the transparent margin: the mark fills its box
    side = max(im.size)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    made = []
    for px in SIZES:
        v = sq.resize((px, px), Image.LANCZOS)
        if px <= 24:
            v = v.filter(ImageFilter.UnsharpMask(radius=0.6, percent=60, threshold=1))
        v.save(folder / f"px{px}.png", optimize=True)
        made.append(px)
    return made


def validate(raw: bytes, filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    head = raw[:512].lstrip()
    if raw.startswith(PNG_SIG):
        if len(raw) > MAX_PNG:
            raise ValueError("El PNG es demasiado grande (máximo 4 MB)")
        return "png"
    if ext == ".svg" or head.startswith(b"<svg") or head.startswith(b"<?xml"):
        return "svg"
    raise ValueError("Formato no admitido: elige un archivo SVG o PNG")


# ---------- storage ------------------------------------------------------------------------------------------------
def store(conn, raw: bytes, filename: str) -> dict:
    """Validate and copy into internal storage (idempotent by content). Returns the asset row."""
    kind = validate(raw, filename)
    sha = hashlib.sha256(raw).hexdigest()
    row = conn.execute("SELECT * FROM badge_assets WHERE id=?", (sha,)).fetchone()
    if row and (root() / sha).is_dir():
        return dict(row)
    folder = root() / sha
    tmp = root() / (sha + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        if kind == "svg":
            clean, _ = sanitize_svg(raw)
            (tmp / "original.svg.txt").write_bytes(raw)     # kept for reference, never served
            (tmp / "mark.svg").write_bytes(clean)
            w = h = None
            sizes = []
        else:
            w, h = png_size(raw)
            (tmp / "original.png").write_bytes(raw)
            sizes = _png_variants(raw, tmp)
        shutil.rmtree(folder, ignore_errors=True)
        tmp.rename(folder)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    name = Path(filename or "").name[:120] or f"insignia.{kind}"
    conn.execute("INSERT OR REPLACE INTO badge_assets(id, kind, original_name, bytes, width, height, sizes, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?)", (sha, kind, name, len(raw), w, h, json.dumps(sizes), timeutil.now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM badge_assets WHERE id=?", (sha,)).fetchone())


def assign(conn, target_type: str, target_key, badge_id: str | None) -> None:
    if target_type not in ("project", "institution"):
        raise ValueError("Destino de insignia no válido")
    if badge_id is not None and not conn.execute("SELECT 1 FROM badge_assets WHERE id=?", (badge_id,)).fetchone():
        raise ValueError("Insignia desconocida")
    conn.execute("INSERT INTO badge_links(target_type, target_key, badge_id, created_at) VALUES (?,?,?,?)",
                 (target_type, str(target_key), badge_id, timeutil.now()))
    conn.commit()


def current(conn) -> dict:
    """(target_type, target_key) → asset dict or None (latest link wins)."""
    out = {}
    for t, k, bid in conn.execute("SELECT target_type, target_key, badge_id FROM badge_links ORDER BY id"):
        out[(t, k)] = bid
    assets = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM badge_assets")}
    return {key: _public(assets[bid]) if bid in assets else None for key, bid in out.items()}


def _public(a: dict) -> dict:
    return {"id": a["id"], "kind": a["kind"], "name": a["original_name"], "sizes": json.loads(a.get("sizes") or "[]"),
            "base": f"/badges/{a['id']}/"}


def resolve(project: dict, institution: dict, cur: dict) -> dict:
    """What the UI shows for this project, with where it comes from."""
    own = cur.get(("project", str(project["id"])))
    inst = cur.get(("institution", institution["key"])) if institution.get("confirmed") else None
    if own:
        return {"badge": {**own, "source": "project"}, "own": own, "institution": inst}
    if inst:
        return {"badge": {**inst, "source": "institution"}, "own": None, "institution": inst}
    return {"badge": None, "own": None, "institution": inst}


def file_for(sha: str, name: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{64}", sha) or not re.fullmatch(r"mark\.svg|original\.png|px\d{2}\.png", name):
        return None
    f = root() / sha / name
    return f if f.is_file() else None


def institution_projects(conn, key: str, projects: list[dict]) -> list[int]:
    return institutions.members(conn, key, projects)

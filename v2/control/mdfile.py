"""The control file: a strict, human-editable Markdown schema (schema 1). Parse and render are exact inverses on
canonical text (render(parse(t)) == t), so Barrerapp can rewrite the file without losing anything.

    # Barrerapp — Archivo de control
    <!-- barrerapp-control esquema=1 -->
    > instructions (regenerated on every write)

    ## Proyectos madre | ## Trabajo | ## Mis proyectos | ## Herramientas personales | ## Sin contexto suficiente | ## Sin clasificar
    ### <name>
    - id: project:5                       stable identity, never edited (empty or «nuevo» = create it)
    - tipo: madre | derivado | línea | obra | fase     what kind of entity it is (a mother is a container; optional)
    - estado: en desarrollo               (a mother has none of its own)
    - institución: Mi Empresa             or «sin confirmar»
    - naturaleza: …  - propósito: …
    - padre: project:1                    shown inside the parent; nothing moves
    - fusionar en: project:5              V1 merge (conversations follow; the source is kept as merged)
    - relacionados: claude:perdix (posible serie), claude:maynard
    - alias: p:23
    - notas:
      > free text, one «> » line each
    - unidades:
      - [ ] comprometida · hoy · Título `wu:12`

    ## Decisiones pendientes
    free text kept verbatim to the end of the file

No free-text interpretation: unknown sections or fields are errors, never guesses.
"""
import re

SCHEMA = 1
HEADER = "<!-- barrerapp-control esquema=1 -->"
TITLE = "# Barrerapp — Archivo de control"
SECTIONS = {"madres": "Proyectos madre", "mis_proyectos": "Mis proyectos", "trabajo": "Trabajo", "herramientas": "Herramientas personales",
            "candidatos": "Sin contexto suficiente", "sin_clasificar": "Sin clasificar"}
SECTION_BY_TITLE = {v.lower(): k for k, v in SECTIONS.items()}
PENDING = "Decisiones pendientes"
ROLES = ("madre", "derivado", "línea", "obra", "fase")
STATES = ("en desarrollo", "incubación", "reserva", "en espera", "pausado", "cerrado", "descartado", "por revisar")
UNIT_STATES = {"propuesta": "proposed", "comprometida": "committed", "en curso": "in_progress", "hecha": "done",
               "verificada": "verified", "descartada": "discarded"}
UNIT_LABEL = {v: k for k, v in UNIT_STATES.items()}
FIELDS = {"id": "id", "tipo": "role", "estado": "state", "institución": "institution", "naturaleza": "nature", "propósito": "purpose",
          "padre": "parent", "fusionar en": "merge_into", "relacionados": "related", "alias": "aliases"}
FIELD_LABEL = {v: k for k, v in FIELDS.items()}
ID_RE = re.compile(r"^(project:\d+|p:\d+|madre:[a-z0-9][a-z0-9\-]*|claude:[a-z0-9][a-z0-9\-]*|prop:[0-9a-f]+|folder:[\w\-]+|site:[\w.\-]+)$")
UNIT_RE = re.compile(r"^  - \[( |x|X)\] (?P<rest>.+?)(?: `(?P<id>wu:\d+)`)?$")
REF_RE = re.compile(r"^(?P<id>[\w:\-.]+)(?: \((?P<note>[^()]*)\))?$")
UNCONFIRMED = "sin confirmar"

INSTRUCTIONS = [
    "> Qué quieres impulsar y cómo quieres verlo. Lo que ocurrió (conversaciones, eventos, evidencias, historial de",
    "> decisiones) lo guarda Barrerapp aparte, en su carpeta de datos. Este archivo no es un historial.",
    ">",
    "> - Edita el texto después de los dos puntos. **No cambies las líneas `id:`**: son la identidad estable.",
    "> - Mover un bloque a otra sección cambia su ámbito. Un proyecto nuevo va con `- id: nuevo`.",
    "> - Borrar un bloque o una unidad **no borra nada**. Para retirarlo, usa `estado: descartado` o la unidad `descartada`.",
    "> - tipo: madre (contenedor principal, sin estado propio) · derivado · línea · obra · fase. Las ramas usan `padre:`.",
    "> - estado: en desarrollo · incubación · reserva · en espera · pausado · cerrado · descartado · por revisar.",
    "> - unidad: propuesta · comprometida · en curso · hecha · descartada (`verificada` solo la pone Barrerapp).",
    ">   Añade `hoy ·` a una unidad comprometida o en curso para elegirla para Hoy. Las propuestas nunca van a Hoy.",
    "> - Nada se aplica al guardar: Barrerapp → Ajustes → Archivo de control → Previsualizar → Aplicar.",
]


class ParseError(ValueError):
    def __init__(self, errors):
        super().__init__("; ".join(f"línea {n}: {m}" for n, m in errors))
        self.errors = errors


def _ref_list(text, line, errors):
    out = []
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        m = REF_RE.match(part)
        if not m or not ID_RE.match(m.group("id")):
            errors.append((line, f"referencia no válida: «{part}»"))
            continue
        out.append({"id": m.group("id"), "note": m.group("note")})
    return out


def _unit(line_text, n, errors):
    m = UNIT_RE.match(line_text)
    if not m:
        errors.append((n, "una unidad se escribe «  - [ ] estado · título»"))
        return None
    parts = m.group("rest").split(" · ")
    if len(parts) < 2:
        errors.append((n, "a la unidad le falta «estado · título»"))
        return None
    state = parts[0].strip().lower()
    today = len(parts) > 2 and parts[1].strip().lower() == "hoy"
    title = " · ".join(parts[2:] if today else parts[1:]).strip()
    if state not in UNIT_STATES:
        errors.append((n, f"estado de unidad desconocido: «{parts[0]}»"))
        return None
    checked = m.group(1) in "xX"
    if checked and state not in ("hecha", "verificada"):
        state = "hecha"                                 # ticking the box is the owner saying «done»
    elif not checked and state in ("hecha", "verificada"):
        errors.append((n, f"«{state}» con la casilla vacía: marca [x] o cambia el estado"))
        return None
    if not title:
        errors.append((n, "unidad sin título"))
        return None
    return {"id": m.group("id"), "title": " ".join(title.split()), "state": UNIT_STATES[state], "today": today,
            "line": n}


def parse(text: str) -> dict:
    """→ {"projects": [...], "pending": str}. Raises ParseError with every problem found (nothing partial)."""
    lines = text.replace("\r\n", "\n").split("\n")
    errors, projects, scope, cur, mode = [], [], None, None, None
    pending, in_pending = [], False
    if HEADER not in lines[:4]:
        raise ParseError([(1, f"falta la cabecera «{HEADER}» (¿es un archivo de control de Barrerapp?)")])
    for i, raw in enumerate(lines, start=1):
        line = raw.rstrip()
        if in_pending:
            pending.append(raw)
            continue
        if not line or line.startswith("# ") or line == HEADER or (line.startswith(">") and cur is None):
            if not line:
                mode = None if mode != "notes" else mode
            continue
        if line.startswith("## "):
            title = line[3:].strip()
            cur, mode = None, None
            if title.lower() == PENDING.lower():
                in_pending = True
                continue
            scope = SECTION_BY_TITLE.get(title.lower())
            if not scope:
                errors.append((i, f"sección desconocida: «{title}»"))
            continue
        if line.startswith("### "):
            if scope is None:
                errors.append((i, "proyecto fuera de una sección"))
            cur = {"name": " ".join(line[4:].split()), "scope": scope, "id": None, "role": None, "state": None, "institution": None,
                   "nature": None, "purpose": None, "parent": None, "merge_into": None, "related": [], "aliases": [],
                   "notes": None, "units": [], "line": i}
            projects.append(cur)
            mode = None
            continue
        if cur is None:
            errors.append((i, f"texto fuera de un proyecto: «{line[:50]}»"))
            continue
        if mode == "notes" and line.startswith("  >"):
            cur["notes"] = (cur["notes"] + "\n" if cur["notes"] is not None else "") + line[4:]
            continue
        if mode == "units" and line.startswith("  - "):
            u = _unit(line, i, errors)
            if u:
                cur["units"].append(u)
            continue
        m = re.match(r"^- ([^:]+):(.*)$", line)
        if not m:
            errors.append((i, f"línea no reconocida: «{line[:60]}»"))
            continue
        key, val = m.group(1).strip().lower(), m.group(2).strip()
        mode = None
        if key == "notas":
            mode, cur["notes"] = "notes", None
            if val:
                errors.append((i, "las notas van en líneas «  > » debajo de «- notas:»"))
            continue
        if key == "unidades":
            mode = "units"
            continue
        field = FIELDS.get(key)
        if not field:
            errors.append((i, f"campo desconocido: «{key}»"))
            continue
        if field == "id":
            if val.lower() in ("", "nuevo"):
                cur["id"] = None
            elif not ID_RE.match(val):
                errors.append((i, f"id no válido: «{val}»"))
            else:
                cur["id"] = val
        elif field == "role":
            if val.lower() not in ROLES:
                errors.append((i, f"tipo desconocido: «{val}» (madre, derivado, línea, obra, fase)"))
            else:
                cur["role"] = val.lower()
        elif field == "state":
            if val.lower() not in STATES:
                errors.append((i, f"estado desconocido: «{val}»"))
            else:
                cur["state"] = val.lower()
        elif field in ("related", "aliases"):
            cur[field] = _ref_list(val, i, errors)
        elif field in ("parent", "merge_into"):
            if val and not ID_RE.match(val):
                errors.append((i, f"referencia no válida: «{val}»"))
            cur[field] = val or None
        elif field == "institution":
            cur[field] = None if val.lower() in ("", UNCONFIRMED) else val
        else:
            cur[field] = val or None
    _validate(projects, errors)
    if errors:
        raise ParseError(sorted(errors))
    while pending and not pending[-1].strip():
        pending.pop()
    while pending and not pending[0].strip():
        pending.pop(0)
    return {"projects": projects, "pending": "\n".join(pending)}


def _validate(projects, errors):
    ids, units = {}, {}
    for p in projects:
        if not p["state"] and p.get("role") != "madre":
            errors.append((p["line"], f"«{p['name']}» no tiene estado"))
        if p.get("role") == "madre" and p["parent"]:
            errors.append((p["line"], f"«{p['name']}» es un proyecto madre: no tiene padre"))
        if p["id"]:
            if p["id"] in ids:
                errors.append((p["line"], f"id repetido: {p['id']} (también en la línea {ids[p['id']]})"))
            ids[p["id"]] = p["line"]
        for u in p["units"]:
            if u["id"]:
                if u["id"] in units:
                    errors.append((u["line"], f"unidad repetida: {u['id']}"))
                units[u["id"]] = u["line"]
            if u["today"] and u["state"] not in ("committed", "in_progress"):
                errors.append((u["line"], "solo una unidad comprometida o en curso puede ir a Hoy"))
        if p["merge_into"] and p["parent"]:
            errors.append((p["line"], "un proyecto se fusiona o tiene padre, no ambas cosas"))
    known = set(ids)
    for p in projects:
        for ref in ([p["parent"]] if p["parent"] else []) + ([p["merge_into"]] if p["merge_into"] else []):
            if ref == p["id"]:
                errors.append((p["line"], f"«{p['name']}» no puede referirse a sí mismo"))
            elif ref not in known:
                errors.append((p["line"], f"{ref} no está en el archivo"))
    parent = {p["id"]: p["parent"] for p in projects if p["id"]}
    for start in parent:
        seen, cur = set(), start
        while cur in parent and parent[cur]:
            if cur in seen:
                errors.append((ids[start], f"ciclo de padres en {start}"))
                break
            seen.add(cur)
            cur = parent[cur]


def _refs(refs):
    return ", ".join(r["id"] + (f" ({r['note']})" if r.get("note") else "") for r in refs)


def render(model: dict) -> str:
    out = [TITLE, "", HEADER, ""] + INSTRUCTIONS
    for scope, title in SECTIONS.items():
        group = [p for p in model["projects"] if p["scope"] == scope]
        if not group:
            continue
        out += ["", f"## {title}"]
        for p in group:
            out += ["", f"### {p['name']}", f"- id: {p['id'] or 'nuevo'}"]
            if p.get("role"):
                out.append(f"- tipo: {p['role']}")
            if p.get("state"):
                out.append(f"- estado: {p['state']}")
            out.append(f"- institución: {p['institution'] or UNCONFIRMED}")
            for f in ("nature", "purpose", "parent", "merge_into"):
                if p.get(f):
                    out.append(f"- {FIELD_LABEL[f]}: {p[f]}")
            for f in ("related", "aliases"):
                if p.get(f):
                    out.append(f"- {FIELD_LABEL[f]}: {_refs(p[f])}")
            if p.get("notes"):
                out.append("- notas:")
                out += [("  > " + ln).rstrip() for ln in p["notes"].split("\n")]
            if p.get("units"):
                out.append("- unidades:")
                for u in p["units"]:
                    box = "x" if u["state"] in ("done", "verified") else " "
                    today = "hoy · " if u.get("today") else ""
                    uid = f" `{u['id']}`" if u.get("id") else ""
                    out.append(f"  - [{box}] {UNIT_LABEL[u['state']]} · {today}{u['title']}{uid}")
    if model.get("pending"):
        out += ["", f"## {PENDING}", "", model["pending"]]
    return "\n".join(out) + "\n"

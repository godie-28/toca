"""Daily routines (owner's request 2026-11-30): each person chooses from a list which ones to keep and adds their own.

They live in the person's tasks.db (table routines), never in the code. The first time, the table is filled:
  * the catalog of common routines (CATALOG), a few on, the rest off — anyone can switch them;
  * in the owner's copy, his own routines from pulso/perfil_dueno.py (e.g. walking his dog), on, as before.
Later versions may add routines to the catalog: they join the list (with their default) without touching the rest.
A routine may have a time (HH:MM) and an optional end: while it is that time, its icon shows on Hoy's clock. Without an
end, the icon shows for an hour. A title ending in «…» («Reunión con…») asks for the rest when it goes to Hoy.
A routine's key never changes: Hoy's tasks point to it with the label «rutina:KEY».
"""
import re
import time
import unicodedata

from pulso import perfil

# key, title, icon (a drawing in hoy.js or a library icon from iconos.js), on by default, time, end
CATALOG = [
    ("ducha", "Una ducha", "ducha", True, None, None),
    ("cafe", "Un café", "cafe", True, None, None),
    ("plantas", "Regar las plantas", "plantas", True, None, None),
    ("comer", "Comer", "utensils", True, "12:00", "14:00"),
    ("perro", "Sacar al perro", "perro", False, None, None),
    ("reunion", "Reunión con…", "handshake", False, None, None),
    ("banco", "Ir al banco", "landmark", False, None, None),
    ("compra", "Hacer la compra", "shopping-basket", False, None, None),
    ("llamar", "Llamar a…", "phone", False, None, None),
    ("correo", "Revisar el correo", "mail", False, None, None),
    ("facturas", "Pagar facturas", "receipt-text", False, None, None),
    ("cita", "Cita con…", "calendar-clock", False, None, None),
    ("medico", "Ir al médico", "stethoscope", False, None, None),
    ("recoger", "Recoger a…", "car", False, None, None),
    ("cocinar", "Cocinar", "cooking-pot", False, None, None),
    ("agua", "Beber agua", "glass-water", False, None, None),
    ("ejercicio", "Hacer ejercicio", "dumbbell", False, None, None),
    ("caminar", "Salir a caminar", "footprints", False, None, None),
    ("leer", "Leer un rato", "book-open", False, None, None),
    ("cama", "Hacer la cama", "bed", False, None, None),
    ("ordenar", "Ordenar la casa", "house", False, None, None),
    ("basura", "Sacar la basura", "trash-2", False, None, None),
    ("fruta", "Comer fruta", "apple", False, None, None),
    ("medicina", "Tomar la medicación", "pill", False, None, None),
    ("respirar", "Respirar cinco minutos", "brain", False, None, None),
]
ICON_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_TITLE = 60
FILL_MAX = 120


def ensure(tconn):
    """Fill the table the first time; afterwards only add catalog routines it does not have yet."""
    now = time.time()
    have = {r[0] for r in tconn.execute("SELECT key FROM routines")}
    if not have:
        own = list(perfil.ROUTINES)                 # the owner's: (key, title); empty in a shared copy
        own_keys = {k for k, _ in own}
        rows, pos = [], 0
        for k, title in own:                        # the owner's copy: exactly the routines he had, in his order
            cat = next((c for c in CATALOG if c[0] == k), None)
            icon = perfil.ROUTINE_ICONS.get(k, cat[2] if cat else k)
            rows.append((k, title, icon, 1, 0 if cat else 1, pos, cat[4] if cat else None, cat[5] if cat else None))
            pos += 1
        for k, t, i, on, at, until in CATALOG:
            if k not in own_keys:
                rows.append((k, t, i, int(on and not own), 0, pos, at, until))
                pos += 1
        if own:                                     # the owner asked for «Comer» 12–14 on his clock (2026-11-30)
            rows = [r[:3] + ((1,) if r[0] == "comer" else (r[3],)) + r[4:] for r in rows]
    else:                                           # a newer catalog: the new routines join with their default
        pos = (tconn.execute("SELECT MAX(position) FROM routines").fetchone()[0] or 0) + 1
        rows = []
        for k, t, i, on, at, until in CATALOG:
            if k not in have:
                rows.append((k, t, i, int(on), 0, pos, at, until))
                pos += 1
    if rows:
        tconn.executemany("INSERT INTO routines(key, title, icon, active, custom, position, at, until, created_at, updated_at) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?)", [r + (now, now) for r in rows])
        tconn.commit()


def all_(tconn) -> list[dict]:
    """Every routine the person can see in the editor (catalog + own, not removed), in order."""
    return [{"key": r[0], "title": r[1], "icon": r[2], "active": bool(r[3]), "custom": bool(r[4]), "at": r[5], "until": r[6]}
            for r in tconn.execute("SELECT key, title, icon, active, custom, at, until FROM routines WHERE deleted=0 "
                                   "ORDER BY position, created_at")]


def active(tconn) -> list[dict]:
    return [r for r in all_(tconn) if r["active"]]


def title_of(tconn, key) -> str | None:
    r = tconn.execute("SELECT title FROM routines WHERE key=? AND deleted=0", (key,)).fetchone()
    return r[0] if r else None


def filled_title(tconn, key, text=None, exact=False) -> str:
    """The Hoy task's title: the routine's, or «Reunión con…» completed by the person («Reunión con Ana»).
    exact: the person wrote the whole sentence in the app (they may have rewritten it): keep it as written."""
    base = title_of(tconn, key)
    if base is None:
        raise KeyError(key)
    t = " ".join(str(text or "").split())
    if not t:
        return base
    if len(t) > FILL_MAX:
        raise ValueError(f"Demasiado largo (máximo {FILL_MAX} letras)")
    if not exact and base.endswith("…") and not t.lower().startswith(base[:-1].strip().lower()):
        t = base[:-1].rstrip() + " " + t
    return t


def _clean_title(title) -> str:
    t = " ".join(str(title or "").split())
    if not t:
        raise ValueError("La rutina necesita un nombre")
    if len(t) > MAX_TITLE:
        raise ValueError(f"El nombre es demasiado largo (máximo {MAX_TITLE} letras)")
    return t


def _clean_icon(icon) -> str | None:
    if icon in (None, ""):
        return None
    if not ICON_NAME.match(str(icon)):
        raise ValueError("Ese icono no existe")
    return str(icon)


def _clean_time(v, what) -> str | None:
    if v in (None, ""):
        return None
    if not HHMM.match(str(v)):
        raise ValueError(f"La hora {what} debe ser HH:MM")
    return str(v)


def clean_window(at, until):
    """(at, until) checked: HH:MM, an end only with a start, the end after the start."""
    at, until = _clean_time(at, "de inicio"), _clean_time(until, "de fin")
    if until and not at:
        raise ValueError("Pon primero la hora de inicio")
    if at and until and until <= at:
        raise ValueError("La hora de fin debe ser después de la de inicio")
    return at, until


def set_active(tconn, key, on: bool):
    cur = tconn.execute("UPDATE routines SET active=?, updated_at=? WHERE key=? AND deleted=0", (int(bool(on)), time.time(), key))
    if not cur.rowcount:
        raise KeyError(key)
    tconn.commit()


def set_time(tconn, key, at=None, until=None):
    """Give a routine a time (and an optional end), or take it away (at=None)."""
    at, until = _clean_time(at, "de inicio"), _clean_time(until, "de fin")
    if until and not at:
        raise ValueError("Pon primero la hora de inicio")
    if at and until and until <= at:
        raise ValueError("La hora de fin debe ser después de la de inicio")
    cur = tconn.execute("UPDATE routines SET at=?, until=?, updated_at=? WHERE key=? AND deleted=0", (at, until, time.time(), key))
    if not cur.rowcount:
        raise KeyError(key)
    tconn.commit()


def add(tconn, title, icon=None, at=None, until=None) -> str:
    title, icon = _clean_title(title), _clean_icon(icon)
    if any(r["title"].lower() == title.lower() for r in all_(tconn)):
        raise ValueError(f"Ya tienes una rutina llamada «{title}»")
    base = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()).strip("-")[:24] or "rutina"
    key, n = "mia-" + base, 2
    while tconn.execute("SELECT 1 FROM routines WHERE key=?", (key,)).fetchone():
        key, n = f"mia-{base}-{n}", n + 1
    pos = (tconn.execute("SELECT MAX(position) FROM routines").fetchone()[0] or 0) + 1
    now = time.time()
    tconn.execute("INSERT INTO routines(key, title, icon, active, custom, position, created_at, updated_at) "
                  "VALUES (?,?,?,1,1,?,?,?)", (key, title, icon, pos, now, now))
    tconn.commit()
    if at:
        set_time(tconn, key, at, until)
    return key


def edit(tconn, key, title=None, icon=None):
    r = tconn.execute("SELECT title, icon FROM routines WHERE key=? AND deleted=0", (key,)).fetchone()
    if not r:
        raise KeyError(key)
    t = _clean_title(title) if title is not None else r[0]
    if t.lower() != r[0].lower() and any(x["title"].lower() == t.lower() for x in all_(tconn)):
        raise ValueError(f"Ya tienes una rutina llamada «{t}»")
    i = _clean_icon(icon) if icon is not None else r[1]
    tconn.execute("UPDATE routines SET title=?, icon=?, updated_at=? WHERE key=?", (t, i, time.time(), key))
    tconn.commit()


def remove(tconn, key):
    """Only the person's own routines can be removed (catalog ones are just switched off). Marked, never erased."""
    r = tconn.execute("SELECT custom FROM routines WHERE key=? AND deleted=0", (key,)).fetchone()
    if not r:
        raise KeyError(key)
    if not r[0]:
        raise ValueError("Las rutinas de la lista solo se desactivan")
    tconn.execute("UPDATE routines SET deleted=1, active=0, updated_at=? WHERE key=?", (time.time(), key))
    tconn.commit()

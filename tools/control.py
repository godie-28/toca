"""Barrerapp control file from the command line — the way the owner's Markdown gets into Barrerapp.

The owner does not use a settings screen: they edit or send a Markdown file and Claude applies it here.

    py -3 tools/control.py status                  is the file in step with Barrerapp?
    py -3 tools/control.py show                    the six mothers, their branches, states and unit counts
    py -3 tools/control.py preview [FILE]          what applying FILE (or the current file) would change; writes nothing
    py -3 tools/control.py apply [FILE] [--yes]    backup → (replace the file with FILE) → apply every change → verify
    py -3 tools/control.py undo                    undo the last apply (keeps anything changed afterwards)
    py -3 tools/control.py backup                  consistent backup of the store (sqlite online backup + sha256)
    py -3 tools/control.py guia                    refresh «Estado actual» in GUIA_CHATGPT_PROYECTOS.md (run after apply)

FILE must follow the strict schema (v2/control/mdfile.py; see CLAUDE.md). A free-form Markdown from the owner is first
translated into the schema by Claude (keep every id; new things get `id: nuevo`), then previewed, then applied.
`apply` without --yes only previews. Conflicts are resolved in favour of the file (the owner's latest word).
Nothing is ever deleted: removing a block deletes nothing; «descartado»/«descartada» are recorded state changes.
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from pulso import storage  # noqa: E402

COUNTED = ("projects", "work_units", "work_unit_log", "conversation_links", "project_log", "institution_links")


def paths():
    st = storage.resolve()
    if not st["available"]:
        raise SystemExit("Almacenamiento no disponible: " + st["reason"])
    ptr = storage.read_pointer() or {}
    cfile = Path(os.environ.get("BARRERAPP_CONTROL_FILE") or ptr.get("control_file") or ROOT / "config" / "BARRERAPP_CONTROL.md")
    return Path(st["data"]), cfile


def control():
    from v2.control.sync import Control
    from v2.depurador import engine
    from v2 import paths as v2paths
    data, cfile = paths()
    journal = engine.Journal(v2paths.journal_path()) if v2paths.journal_path().is_file() else None
    return Control(data, cfile, journal=journal)


def counts(data: Path) -> dict:
    c = sqlite3.connect(f"file:{data / 'pulso.db'}?mode=ro", uri=True)
    out = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in COUNTED}
    c.close()
    e = sqlite3.connect(f"file:{data / 'evidence.db'}?mode=ro", uri=True)
    out["raw_evidence"] = e.execute("SELECT COUNT(*) FROM raw_evidence").fetchone()[0]
    e.close()
    return out


def backup(reason="manual") -> Path:
    data, cfile = paths()
    dst = data / "backups" / f"control-{time.strftime('%Y%m%d-%H%M%S')}"
    dst.mkdir(parents=True)
    man = {"made_at": time.strftime("%Y-%m-%d %H:%M:%S"), "reason": reason, "files": {}}
    for name in ("pulso.db", "tasks.db", "control.db", "evidence.db"):
        src = data / name
        if not src.is_file():
            continue
        s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        d = sqlite3.connect(dst / name)
        s.backup(d)
        ok = d.execute("PRAGMA integrity_check").fetchone()[0]
        d.close()
        s.close()
        man["files"][name] = {"sha256": hashlib.sha256((dst / name).read_bytes()).hexdigest(), "integrity": ok}
        if ok != "ok":
            raise SystemExit(f"Integridad fallida en la copia de {name}: no se aplica nada")
    if cfile.is_file():
        shutil.copy2(cfile, dst / cfile.name)
    man["counts"] = counts(data)
    (dst / "MANIFEST.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    return dst


def print_plan(pl):
    if not pl["ok"]:
        print("El archivo NO es válido; no se aplica nada:")
        for e in pl["errors"]:
            print(f"  línea {e['line']}: {e['message']}")
        return
    c = pl["counts"]
    print(f"Cambios: {c['to_app']} hacia Barrerapp · {c['conflicts']} conflictos · {c['to_file']} desde Barrerapp al archivo")
    for w in pl.get("warnings", []):
        print("  aviso:", w)
    for ch in pl["changes"]:
        tag = {"to_app": "→ app ", "to_file": "→ md  ", "conflict": "CONFL."}[ch["direction"]]
        print(f"  {tag} {'*' if ch.get('material') else ' '} {ch['entity_name']}: {ch['label']}")


def cmd_status(_):
    ctl = control()
    st = ctl.status()
    print("Archivo:", st["path"])
    if not st["exists"]:
        return print("No existe.")
    if not st["valid"]:
        print_plan({"ok": False, "errors": st["errors"]})
        return
    print("Sincronizado" if st["synced"] else "Con cambios pendientes", st.get("counts"))
    for a in st["applies"][:3]:
        print(f"  aplicación #{a['id']} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(a['at']))} · {a['changes']} cambios"
              + (" · deshecha" if a["undone_at"] else ""))


def cmd_show(_):
    from v2 import app_api
    ctl = control()
    v = app_api.projects_view(ctl)
    E = {p["id"]: p for p in v["projects"]}

    def walk(pid, depth):
        for k in E[pid]["children"]:
            c = E[k]
            if c.get("merge_into") or c["state"] in ("descartado", "cerrado"):
                continue
            print("  " * depth + f"- {c['name']} · {c['state']} · {c.get('role') or '—'} · {len(c['units'])} unidades  [{k}]")
            walk(k, depth + 1)
    for i, m in enumerate(v["mothers"], 1):
        print(f"{i:02d} {E[m]['name'].upper()}  [{m}]")
        walk(m, 1)


GUIDE = ROOT / "GUIA_CHATGPT_PROYECTOS.md"
GUIDE_START, GUIDE_END = "<!-- estado-actual:inicio -->", "<!-- estado-actual:fin -->"
OPEN_UNITS = ("proposed", "committed", "in_progress")


def guide_state() -> str:
    """The six mothers, their live branches and their open tasks, by name only (what ChatGPT needs; no ids)."""
    from v2 import app_api
    ctl = control()
    v = app_api.projects_view(ctl)
    E = {p["id"]: p for p in v["projects"]}
    out = []

    def walk(pid, depth):
        for k in E[pid]["children"]:
            c = E[k]
            if c.get("merge_into") or c["state"] in ("descartado", "cerrado"):
                continue
            out.append("  " * depth + f"- **{c['name']}** · {c['state']} · {c.get('role') or 'derivado'}")
            for u in [u for u in c["units"] if u["state"] in OPEN_UNITS]:
                out.append("  " * (depth + 1) + f"- tarea {u['label'].lower()}: {u['title']}")
            walk(k, depth + 1)
    for m in v["mothers"]:
        out.append("")
        out.append(f"### {E[m]['name']}")
        walk(m, 0)
    return chr(10).join(out).strip()


def cmd_guia(_):
    text = GUIDE.read_text(encoding="utf-8")
    a, b = text.index(GUIDE_START) + len(GUIDE_START), text.index(GUIDE_END)
    stamp = time.strftime("%Y-%m-%d %H:%M")
    nl = chr(10)
    block = nl + f"_Actualizado automáticamente el {stamp}._" + nl * 2 + guide_state() + nl * 2
    GUIDE.write_text(text[:a] + block + text[b:], encoding="utf-8", newline=nl)
    print("Guía actualizada:", GUIDE)


def cmd_preview(a):
    ctl = control()
    if a.file:
        from v2.control import mdfile
        try:
            model = mdfile.parse(Path(a.file).read_text(encoding="utf-8"))
        except mdfile.ParseError as e:
            return print_plan({"ok": False, "errors": [{"line": n, "message": m} for n, m in e.errors]})
        return print_plan(ctl.plan(model))
    print_plan(ctl.plan())


def cmd_apply(a):
    if not a.yes:
        print("(solo previsualización: añade --yes para aplicar)")
        return cmd_preview(a)
    data, _ = paths()
    before = counts(data)
    bk = backup("antes de aplicar el archivo de control" + (f" ({Path(a.file).name})" if a.file else ""))
    print("Respaldo:", bk)
    ctl = control()
    if a.file:
        r = ctl.replace(Path(a.file).read_text(encoding="utf-8"), reason=f"importado {Path(a.file).name}")
        if not r["ok"]:
            return print_plan({"ok": False, "errors": r["errors"]})
    pl = ctl.plan()
    if not pl["ok"]:
        return print_plan(pl)
    print_plan(pl)
    sel = [c["key"] for c in pl["changes"] if c["direction"] == "to_app"]
    choices = {c["key"]: "file" for c in pl["changes"] if c["direction"] == "conflict"}
    if not sel and not choices:
        res = {"applied": 0, "apply_id": None}
        ctl.sync_from_app("sin cambios")
    else:
        res = ctl.apply(sel, choices, origin="claude")
    after = counts(data)
    shrunk = {k: (before[k], after[k]) for k in before if after[k] < before[k]}
    print(f"Aplicados {res['applied']} cambios (aplicación #{res.get('apply_id')}).", "Archivo sincronizado." if ctl.status().get("synced") else "")
    print("Recuentos:", {k: f"{before[k]}→{after[k]}" for k in before})
    if shrunk:
        print("ATENCIÓN: bajó algún recuento:", shrunk, "— revisa y, si hace falta, `undo` o restaura", bk)
    if GUIDE.is_file():
        cmd_guia(None)                 # the ChatGPT guide always shows the current projects


def cmd_undo(_):
    ctl = control()
    last = next((x for x in ctl.history(50) if not x["undone_at"]), None)
    if not last:
        return print("No hay aplicaciones que deshacer")
    r = ctl.undo(last["id"])
    print(f"Deshecha la aplicación #{r['undone']}: {r['operations']} operaciones" + (f"; se conservó {r['kept']}" if r["kept"] else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("show").set_defaults(fn=cmd_show)
    p = sub.add_parser("preview")
    p.add_argument("file", nargs="?")
    p.set_defaults(fn=cmd_preview)
    p = sub.add_parser("apply")
    p.add_argument("file", nargs="?")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_apply)
    sub.add_parser("undo").set_defaults(fn=cmd_undo)
    sub.add_parser("backup").set_defaults(fn=lambda _: print(backup("manual")))
    sub.add_parser("guia").set_defaults(fn=cmd_guia)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()

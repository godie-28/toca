"""Command line: py -3 -m pulso <command>

  run [--open] [--no-collector]   start the local app (server + collector + ChatGPT inbox)
  stop                            stop a running instance
  recompute [--date YYYY-MM-DD]   rebuild episodes + pulse for a day (default: today)
  import <file>                   import a ChatGPT export (.zip or conversations.json) and discover projects
  discover                        look for project candidates again
  note "<texto>"                  add a same-day note written/pasted by the owner (ChatGPT summary)
  freshness                       show how up to date the semantic evidence is
  evaluate <export...> [--ground-truth gt.json] [--out dir] [--with-current-db]
                                  run the semantic analyzer in isolation (never touches your projects)
  reanalyze [--no-archives]       rebuild every automatic interpretation, keeping owner decisions
  export                          write a readable JSON/CSV export into data/export/
  demo load|clear                 add or remove the demo data
  privacy-report                  show exactly what the OS collector has stored
  autostart on|off                start automatically when Windows starts
  ground-truth [--file F.json]    show (or apply a newer version of) the owner-provided ground truth
  capture install|uninstall|status|ingest       Claude Capture (shadow mode)
  web-capture install|uninstall|status|ingest   Web Conversation Capture: Chrome → native host
  sync [--full]                   ingest the capture spools and run the V1 batch (context, proposals)
  backup                          make today's automatic backup now
  restore [--from DIR]            restore databases and settings from a backup (current files are kept aside)
  depuracion                      analyse the last 120 days of the ChatGPT export (candidates only)
"""
import argparse
import json
import logging
import os
import sys
import urllib.request
import webbrowser
from pathlib import Path

from . import bootstrap, chatgpt, config, db, demo, discovery, export, ground_truth, pulse, tasks, timeutil


def _url(settings, path=""):
    return f"http://127.0.0.1:{settings['port']}{path}"


def _running(settings) -> bool:
    try:
        with urllib.request.urlopen(_url(settings, "/api/status"), timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def cmd_run(args, settings):
    if _running(settings):
        print("Pulso ya está en marcha:", _url(settings))
        if args.open:
            webbrowser.open(_url(settings))
        return
    logging.basicConfig(filename=config.data_dir() / "pulso.log", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    from . import backup
    from .server import make_server
    backup.recover_if_broken()
    conn, tconn = db.connect(), tasks.connect()
    bootstrap.startup(conn, tconn)
    conn.close()
    tconn.close()
    app, httpd = make_server(settings)
    app.start_workers(collector=not args.no_collector)
    pid_file = config.data_dir() / "pulso.pid"
    pid_file.write_text(str(os.getpid()))
    print("Pulso en marcha:", _url(settings), "(Ctrl+C para detener)")
    if args.open:
        webbrowser.open(_url(settings))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.shutdown()
        httpd.server_close()
        pid_file.unlink(missing_ok=True)


def cmd_stop(args, settings):
    if not _running(settings):
        print("Pulso no estaba en marcha.")
        return
    req = urllib.request.Request(_url(settings, "/api/shutdown"), method="POST", data=b"", headers={"X-Pulso": "1"})
    urllib.request.urlopen(req, timeout=15).read()
    print("Pulso detenido.")


def cmd_recompute(args, settings):
    conn = db.connect()
    out = pulse.recompute_day(conn, args.date or timeutil.today())
    for c in out["candidates"]:
        print(f"[detectado] {c['name']} — {c['discovery'].get('suggestion_label')}")
    for p in out["pulse"]:
        print(f"{p['name']} — {p['status']}: {p['reason']} | posición: {p['position']['band']}")
    for o in out["other"]:
        print(f"  · {o['title']}" + (f" — {o['percent']}%" if o["percent"] else ""))


def cmd_import(args, settings):
    conn = db.connect()
    print(json.dumps(chatgpt.import_bytes(conn, Path(args.file).read_bytes(), args.file), ensure_ascii=False, indent=2))


def cmd_discover(args, settings):
    print(json.dumps(discovery.run(db.connect()), ensure_ascii=False))


def cmd_note(args, settings):
    from . import ingest
    from .sources.other import ManualNoteSource
    print(json.dumps(ingest.ingest(db.connect(), ManualNoteSource(args.text).read()), ensure_ascii=False, indent=2))


def cmd_freshness(args, settings):
    from . import freshness
    print(json.dumps(freshness.state(db.connect()), ensure_ascii=False, indent=2))


def cmd_evaluate(args, settings):
    from . import evaluation
    from .sources.chatgpt_export import ChatGPTExportSource
    batches = [ChatGPTExportSource(raw=Path(f).read_bytes(), origin=Path(f).name).read() for f in args.exports]
    gt = json.loads(Path(args.ground_truth).read_text(encoding="utf-8")) if args.ground_truth else None
    result = evaluation.run(batches, base_db=config.main_db_path() if args.with_current_db else None, ground_truth=gt)
    out = evaluation.write_report(result, Path(args.out) if args.out else config.data_dir() / "evaluation")
    print(json.dumps(result["counts"], ensure_ascii=False))
    if "comparison" in result:
        c = result["comparison"]
        print(json.dumps({"projects": c["projects"],
                          **{k: {kk: vv for kk, vv in c[k].items() if kk != "rows"}
                             for k in ("progress", "milestones", "scope_changes", "blockers")}},
                         ensure_ascii=False, indent=2))
    print("Resultados en", out)


def cmd_reanalyze(args, settings):
    from . import reanalysis
    print(json.dumps(reanalysis.reanalyze(db.connect(), from_archives=not args.no_archives), ensure_ascii=False, indent=2))


def cmd_export(args, settings):
    print(export.export_all(db.connect(), tasks.connect()))


def cmd_demo(args, settings):
    conn, tconn = db.connect(), tasks.connect()
    if args.action == "load":
        if demo.has_demo(conn):
            print("Los datos demo ya están cargados.")
        else:
            demo.load(conn, tconn)
            print("Datos demo cargados.")
    else:
        demo.clear(conn, tconn)
        print("Datos demo eliminados.")


def cmd_privacy_report(args, settings):
    conn = db.connect()
    rows = conn.execute("SELECT type, metadata, reference FROM signals WHERE source='os'").fetchall()
    keys, apps, refs = set(), set(), 0
    for r in rows:
        m = json.loads(r["metadata"])
        keys |= set(m)
        if "app" in m:
            apps.add(m["app"])
        refs += r["reference"] is not None
    cols = [r[1] for r in conn.execute("PRAGMA table_info(signals)")]
    print(f"Señales del sistema operativo: {len(rows)}")
    print(f"Columnas de la tabla: {cols}")
    print(f"Campos de metadata usados: {sorted(keys)} (permitidos: app, kind)")
    print(f"Aplicaciones registradas: {sorted(apps)}")
    print(f"Señales del SO con referencia (debe ser 0): {refs}")


def cmd_ground_truth(args, settings):
    conn = db.connect()
    tconn = tasks.connect()
    bootstrap.startup(conn, tconn)
    if args.file:
        print(json.dumps(ground_truth.apply(conn, ground_truth.load_file(Path(args.file))), ensure_ascii=False))
    for p in conn.execute("SELECT id, name FROM projects WHERE status NOT IN ('deleted','merged') ORDER BY id"):
        s = ground_truth.summary(ground_truth.for_project(conn, p["id"]))
        if not s:
            continue
        counts = ", ".join(f"{sec['label'].lower()}: {len(sec['items'])}" for sec in s["sections"])
        print(f"{p['name']} — {s['subtitle']['text'] if s['subtitle'] else ''}")
        print(f"   {counts}")
        print(f"   desconocido: {', '.join(u['label'].lower() for u in s['unknown'])}")


def cmd_autostart(args, settings):
    startup = Path(os.environ.get("PULSO_STARTUP_DIR") or
                   Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup")
    target = startup / "PulsoLocal.cmd"
    if args.action == "on":
        root = config.ROOT
        target.write_text(f'@echo off\r\ncd /d "{root}"\r\nstart "" pyw -3 -m pulso run\r\n', encoding="utf-8")
        print("Pulso se iniciará automáticamente con Windows.")
    else:
        target.unlink(missing_ok=True)
        print("Inicio automático desactivado.")


def cmd_capture(args, settings):
    """Claude Capture (shadow mode). install: user-level hooks + the Barrerapp repository in the allowlist."""
    from .capture import install, store
    data_dir = Path(args.data_dir) if args.data_dir else install.default_data_dir()
    if args.action == "install":
        out = install.install(data_dir, [install.barrerapp_repo()], mode=args.mode)
        print(json.dumps(out, ensure_ascii=False, indent=1))
    elif args.action == "uninstall":
        print("Hooks de Barrerapp retirados." if install.uninstall() else "No había hooks de Barrerapp.")
    elif args.action == "ingest":
        print(store.ingest(data_dir))
    else:
        print(json.dumps(store.status(data_dir), ensure_ascii=False, indent=1))


def cmd_web_capture(args, settings):
    """Web Conversation Capture (shadow mode). install: native host for Chrome + a stable copy of the extension."""
    from .capture import install, web
    data_dir = Path(args.data_dir) if args.data_dir else install.default_data_dir()
    if args.action == "install":
        print(json.dumps(install.install_web(data_dir), ensure_ascii=False, indent=1))
    elif args.action == "uninstall":
        print("Host de captura web retirado." if install.uninstall_web() else "No estaba instalado.")
    elif args.action == "ingest":
        print(web.ingest(data_dir))
    else:
        print(json.dumps(web.status(data_dir), ensure_ascii=False, indent=1))


def cmd_sync(args, settings):
    from . import flow
    print(json.dumps(flow.sync(db.connect(), full=args.full), ensure_ascii=False))


def cmd_backup(args, settings):
    from . import backup
    print(backup.run(force=True))


def cmd_restore(args, settings):
    from . import backup
    if _running(settings):
        sys.exit("Cierra Barrerapp antes de restaurar.")
    print(json.dumps(backup.restore(source=args.source), ensure_ascii=False, indent=1))


def cmd_depuracion(args, settings):
    from . import depuracion
    out = depuracion.run(db.connect())
    print(json.dumps({k: v for k, v in out.items() if k != "batch"}, ensure_ascii=False))


def main(argv=None):
    p = argparse.ArgumentParser(prog="pulso", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--open", action="store_true")
    r.add_argument("--no-collector", action="store_true")
    sub.add_parser("stop")
    rc = sub.add_parser("recompute")
    rc.add_argument("--date")
    im = sub.add_parser("import")
    im.add_argument("file")
    sub.add_parser("export")
    sub.add_parser("discover")
    n = sub.add_parser("note")
    n.add_argument("text")
    sub.add_parser("freshness")
    ev = sub.add_parser("evaluate")
    ev.add_argument("exports", nargs="+")
    ev.add_argument("--ground-truth")
    ev.add_argument("--out")
    ev.add_argument("--with-current-db", action="store_true")
    ra = sub.add_parser("reanalyze")
    ra.add_argument("--no-archives", action="store_true")
    d = sub.add_parser("demo")
    d.add_argument("action", choices=["load", "clear"])
    sub.add_parser("privacy-report")
    g = sub.add_parser("ground-truth")
    g.add_argument("--file")
    a = sub.add_parser("autostart")
    a.add_argument("action", choices=["on", "off"])
    cc = sub.add_parser("capture", help="Claude Capture en modo sombra")
    cc.add_argument("action", choices=["install", "uninstall", "status", "ingest"])
    cc.add_argument("--data-dir", help="carpeta de datos del exe (por defecto %%LOCALAPPDATA%%/Barrerapp/data)")
    cc.add_argument("--mode", choices=["shadow", "testing"], default="shadow")
    wc = sub.add_parser("web-capture", help="Web Conversation Capture en modo sombra")
    wc.add_argument("action", choices=["install", "uninstall", "status", "ingest"])
    wc.add_argument("--data-dir", help="carpeta de datos del exe (por defecto %%LOCALAPPDATA%%/Barrerapp/data)")
    sy = sub.add_parser("sync")
    sy.add_argument("--full", action="store_true")
    sub.add_parser("backup")
    rs = sub.add_parser("restore")
    rs.add_argument("--from", dest="source")
    sub.add_parser("depuracion")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    settings = config.load_settings()
    globals()["cmd_" + args.cmd.replace("-", "_")](args, settings)


if __name__ == "__main__":
    main()

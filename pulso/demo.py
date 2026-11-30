"""Demo data for development and tests. Never loaded automatically: only from Ajustes or
`pulso demo load`. It contains ONLY raw inputs (a fictitious ChatGPT export, app sessions and
a few tasks) whose topics deliberately do not overlap the user's real projects. Everything is
flagged is_demo=1 and is removed with `pulso demo clear`."""
from datetime import datetime, time as dtime, timedelta

from . import chatgpt, db, signals, tasks

DEMO_VERSION = "3"

# (days_ago, hour, minute, conversation_id, title, [user messages])
DEMO_CONVERSATIONS = [
    # Portonapp: continuous work, progress, and today a committed scope increase.
    (12, 9, 0, "demo-portónpp-1", "Portonapp idea inicial", [
        "Quiero crear Portonapp, una app para que los vecinos abran el portón del condominio desde el móvil. "
        "El objetivo es que cada vecino pueda abrir el portón sin control remoto.",
    ]),
    (9, 10, 0, "demo-portónpp-2", "Portonapp login vecinos", [
        "Estoy desarrollando Portonapp. El siguiente paso es tener la primera versión funcional con login de "
        "vecinos y apertura del portón.",
        "Decidimos usar Firebase para el login de vecinos.",
    ]),
    (6, 11, 0, "demo-portónpp-3", "Portonapp autenticación", [
        "Ya funciona el login de vecinos en Portonapp.",
    ]),
    (3, 16, 0, "demo-portónpp-4", "Portonapp relé portón", [
        "Terminé la conexión con el relé y la apertura del portón desde el móvil.",
        "Estará listo cuando un vecino pueda abrir el portón desde su móvil en una prueba real.",
    ]),
    (1, 18, 0, "demo-portónpp-5", "Portonapp pruebas con vecinos", [
        "Probé Portonapp con dos vecinos del condominio.",
    ]),
    (0, 9, 10, "demo-portónpp-6", "Portonapp registro vecinos", [
        "Ya funciona el registro de vecinos con login por invitación en Portonapp.",
        "Decidimos incorporar también la integración con el portero automático, es necesaria para la primera versión.",
        "Podríamos añadir un chat entre vecinos.",
    ]),
    # Cabaña: active, blocked today.
    (10, 12, 0, "demo-cabaña-1", "Cabaña permiso de edificación", [
        "Estoy construyendo una cabaña pequeña en el terreno. El siguiente paso es conseguir el permiso de "
        "edificación de la cabaña.",
    ]),
    (5, 12, 0, "demo-cabaña-2", "Cabaña planos arquitecto", [
        "Decidimos con el arquitecto la distribución de los planos de la cabaña.",
    ]),
    (0, 12, 30, "demo-cabaña-3", "Cabaña trámite municipal", [
        "Estoy bloqueado esperando a que la municipalidad revise el permiso de edificación de la cabaña.",
    ]),
    # Irrigation: really part of Cabaña, discovered separately → the user merges it.
    (4, 19, 0, "demo-riego-1", "Sistema de riego huerto", [
        "Quiero diseñar el sistema de riego por goteo para el huerto.",
    ]),
    (2, 19, 0, "demo-riego-2", "Riego por goteo huerto", [
        "Comparemos mangueras de goteo y aspersores para el riego del huerto.",
    ]),
    # Travel log: active project that stopped moving (never overlaps a real project, AGENTS.md rule 13).
    (20, 15, 0, "demo-viajes-1", "Bitácora de viajes mapa", [
        "Quiero armar una bitácora de viajes con un mapa. El siguiente paso es publicar tres crónicas de viaje.",
    ]),
    (16, 15, 0, "demo-viajes-2", "Bitácora de viajes formato", [
        "Decidimos usar un cuaderno impreso para la bitácora de viajes.",
    ]),
    (13, 15, 0, "demo-viajes-3", "Bitácora de viajes crónicas", [
        "Terminé la primera crónica de la bitácora de viajes.",
    ]),
    # An approved idea without execution.
    (7, 21, 0, "demo-recetas-1", "Idea app de recetas", [
        "Me gustaría algún día crear una app de recetas con lo que hay en la nevera. La idea es sugerir platos "
        "con los ingredientes disponibles.",
    ]),
    # Recurring research: activity, not a project.
    (3, 14, 0, "demo-3d-1", "Investigación impresoras 3D", [
        "Compara impresoras 3D de resina y filamento para prototipos pequeños.",
    ]),
    (0, 14, 0, "demo-3d-2", "Impresoras 3D resina vs filamento", [
        "Qué impresora 3D recomiendas por menos de 500 dólares para prototipos.",
        "Comparemos la Bambu Lab A1 con la Prusa MK4 para impresiones de prototipos.",
        "Y qué mantenimiento necesita una impresora de resina.",
    ]),
    # One-off work.
    (0, 17, 0, "demo-banner-1", "Banner para cliente Café Origen", [
        "Necesito medidas estándar para un banner web de una cafetería.",
        "Dame tres variantes de texto corto para el banner.",
    ]),
]

# (days_ago, hour, minute, app, kind, minutes)
DEMO_APP_SESSIONS = [
    (0, 9, 0, "VS Code", None, 45),
    (0, 10, 30, "Zoom", "meeting", 40),
    (0, 13, 30, "Chrome", None, 35),
    (0, 14, 5, "ChatGPT", None, 20),
    (0, 16, 50, "Photoshop", None, 55),
    (0, 20, 30, "Figma", None, 15),
]

DEMO_TASKS = ["Llamar a la municipalidad por el permiso", "Comprar filamento PLA",
              "Enviar presupuesto del banner"]


def _ts(days_ago, hour, minute):
    d = datetime.now().date() - timedelta(days=days_ago)
    return datetime.combine(d, dtime(hour, minute)).timestamp()


def demo_export() -> list[dict]:
    convs = []
    for days_ago, h, m, cid, title, msgs in DEMO_CONVERSATIONS:
        mapping = {}
        for n, text in enumerate(msgs):
            t = _ts(days_ago, h, m) + n * 180
            mapping[f"{cid}-u{n}"] = {"message": {"author": {"role": "user"}, "create_time": t,
                                                  "content": {"content_type": "text", "parts": [text]}}}
            mapping[f"{cid}-a{n}"] = {"message": {"author": {"role": "assistant"}, "create_time": t + 30,
                                                  "content": {"content_type": "text",
                                                              "parts": ["(respuesta de ejemplo: ¡ya está terminado!)"]}}}
        convs.append({"id": cid, "conversation_id": cid, "title": title, "mapping": mapping})
    return convs


def load(conn, tconn) -> dict:
    result = chatgpt.import_data(conn, demo_export(), is_demo=True)
    for days_ago, h, m, app, kind, minutes in DEMO_APP_SESSIONS:
        meta = {"app": app, **({"kind": kind} if kind else {})}
        start = _ts(days_ago, h, m)
        signals.record(conn, source="os", type="app_session", ts=start, duration_s=minutes * 60,
                       dedup_parts=("demo", app, int(start)), metadata=meta, is_demo=True)
    for title in DEMO_TASKS:
        tasks.create(tconn, title, is_demo=True)
    db.set_meta(conn, "demo_state", "loaded")
    db.set_meta(conn, "demo_version", DEMO_VERSION)
    db.set_meta(conn, "demo_manual", "1")
    return result


def clear(conn, tconn) -> None:
    pids = [r[0] for r in conn.execute("SELECT id FROM projects WHERE is_demo=1")]
    marks = ",".join("?" * len(pids)) or "NULL"
    conn.execute("DELETE FROM corrections WHERE is_demo=1 OR signal_key IN "
                 "(SELECT dedup_key FROM signals WHERE is_demo=1)")
    conn.execute(f"DELETE FROM conversation_links WHERE is_demo=1 OR project_id IN ({marks}) OR conversation_id IN "
                 "(SELECT json_extract(metadata, '$.conversation_id') FROM signals WHERE is_demo=1)", pids)
    for table in ("project_facts", "project_log", "milestones"):
        conn.execute(f"DELETE FROM {table} WHERE is_demo=1 OR project_id IN ({marks})", pids)
    conn.execute("DELETE FROM signals WHERE is_demo=1")
    conn.execute(f"DELETE FROM institution_links WHERE project_id IN ({marks})", pids)
    conn.execute(f"DELETE FROM badge_links WHERE target_type='project' AND target_key IN ({marks})", [str(p) for p in pids])
    conn.execute("DELETE FROM projects WHERE is_demo=1")
    for table in ("episodes", "daily_pulse", "project_events", "project_position"):
        conn.execute(f"DELETE FROM {table}")  # projections: rebuilt on demand
    conn.commit()
    tconn.execute("DELETE FROM tasks WHERE is_demo=1")
    if pids:
        tconn.execute(f"UPDATE tasks SET project_id=NULL WHERE project_id IN ({marks})", pids)
    tconn.commit()
    db.set_meta(conn, "demo_state", "cleared")


def has_demo(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM projects WHERE is_demo=1 UNION SELECT 1 FROM signals WHERE is_demo=1")
                .fetchone())

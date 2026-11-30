"""Web Conversation Capture, end-to-end (development tool; not part of the product).

Real Chrome (headless, throwaway profiles) + the real extension + the real native host registered for this
Windows user (`py -3 -m pulso web-capture install` first). chatgpt.com, claude.ai and example.com are resolved to a
local HTTPS fixture (tools/web_capture_fixture.html) that imitates the structure the adapters rely on, so nothing
reaches the real sites and no account is used. The host writes into <workdir>/data (BARRERAPP_WEB_DATA_DIR is set
only on this test's Chrome), never into the real Barrerapp data. Barrerapp is not running during the browser
phases (it is «closed»); ingestion runs afterwards, as Barrerapp does when it opens.

    py -3 tools\\web_capture_e2e.py <workdir> [chrome.exe]
"""
import collections
import http.server
import json
import os
import shutil
import ssl
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pulso.capture import install, web  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OPENSSL = r"C:\Program Files\Git\usr\bin\openssl.exe"
FIXTURE = (ROOT / "tools" / "web_capture_fixture.html").read_bytes()


class Fixture(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if "favicon" in self.path:
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(FIXTURE)))
        self.end_headers()
        self.wfile.write(FIXTURE)

    def log_message(self, *a):
        pass


def serve(work: Path) -> int:
    cert, key = work / "cert.pem", work / "key.pem"
    if not cert.is_file():
        subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=fixture",
                        "-addext", "subjectAltName=DNS:chatgpt.com,DNS:claude.ai,DNS:example.com",
                        "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd.server_address[1]


def drive(chrome, work, port, profile, label, phase, *extra):
    r = subprocess.run(["node", str(ROOT / "tools" / "web_capture_driver.mjs"), chrome, str(install.extension_source()),
                        str(work / f"profile-{profile}"), str(work / "data"), str(port), label, phase, *extra],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    line = (r.stdout.strip().splitlines() or ["{}"])[-1]
    out = json.loads(line) if line.startswith("{") else {"ok": False, "error": r.stdout[-500:] + r.stderr[-500:]}
    print(f"  {phase:8} {profile:9} → {'ok' if out.get('ok') else 'FALLO ' + str(out.get('error'))}  {out.get('steps')}", flush=True)
    return out


def spool(work):
    rows = []
    for f in sorted((work / "data" / "web_spool").glob("web-*.jsonl")):
        rows += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows


def main():
    work = Path(sys.argv[1]).resolve()
    chrome = sys.argv[2] if len(sys.argv) > 2 else CHROME
    if work.exists():
        shutil.rmtree(work)
    (work / "data").mkdir(parents=True)
    if not install._registered(install.CHROME_KEY):
        sys.exit("Primero: py -3 -m pulso web-capture install")
    origin = f"chrome-extension://{install.EXTENSION_ID}/"
    web.save(web.default_config(work / "data", [origin]), work / "data")
    port = serve(work)
    print("fixture https on port", port)
    runs = {"chatgpt": drive(chrome, work, port, "personal", "personal", "chatgpt"),
            "claude": drive(chrome, work, port, "trabajo", "trabajo", "claude")}
    web.set_enabled(work / "data", enabled=False)                       # «Desactivar» in Ajustes
    runs["disabled"] = drive(chrome, work, port, "trabajo", "-", "single", "cl-dis-0001", "CL-DESACTIVADO-NO-DEBE")
    web.set_enabled(work / "data", enabled=True)
    cfg = web.config_path(work / "data")
    cfg.rename(cfg.with_suffix(".off"))                                   # host cannot accept: records wait in the queue
    runs["queued"] = drive(chrome, work, port, "trabajo", "-", "single", "cl-q-0001", "CL-EN-COLA")
    cfg.with_suffix(".off").rename(cfg)
    runs["reconnect"] = drive(chrome, work, port, "trabajo", "-", "single", "cl-q-0002", "CL-DESPUES-DE-RECONECTAR")

    runs["thread"] = drive(chrome, work, port, "personal", "-", "thread")
    runs["turns"] = drive(chrome, work, port, "personal", "-", "turns")
    runs["history"] = drive(chrome, work, port, "personal", "-", "history")
    runs["degraded"] = drive(chrome, work, port, "personal", "-", "degraded")

    rows = spool(work)
    msgs = [r for r in rows if r["kind"] == "message"]
    text = json.dumps(rows, ensure_ascii=False)
    by = lambda prefix: [m for m in msgs if m["data"]["text"].startswith(prefix)]
    one = lambda prefix: len(by(prefix)) == 1
    conv_of = lambda prefix: {m["session"] for m in by(prefix)}
    ok_user = collections.Counter(m["session"] for m in msgs if m["data"]["text"] == "ok" and m["data"]["role"] == "user")
    evidence_before = (work / "data" / "evidence.db").exists()
    first = web.ingest(work / "data")
    second = web.ingest(work / "data")
    st = web.status(work / "data", host_installed=True)
    profiles = {(m["data"]["profile"], m["src"]) for m in msgs}
    installs = {m["data"]["profile"]: m["data"]["install"] for m in msgs}
    checks = {
        "all browser runs completed": all(r.get("ok") for r in runs.values()),
        "ChatGPT: user message captured once": one("CGPT-U1") and by("CGPT-U1")[0]["data"]["role"] == "user",
        "ChatGPT: reply captured once, complete (not mid-stream)": one("CGPT-A1") and "segunda línea" in by("CGPT-A1")[0]["data"]["text"],
        "ChatGPT: conversation id + title": conv_of("CGPT-U1") == {"old-conv-0001"} and by("CGPT-U1")[0]["data"]["title"] == "Chat antiguo",
        "reload: no duplicates": one("CGPT-U1") and one("CGPT-A1") and one("CL-U1") and one("CL-A1"),
        "re-render: no duplicates": one("CGPT-A1") and one("CL-A2"),
        "switch conversation: attributed to the new one": conv_of("CGPT-U2") == {"conv-b-0002"} and conv_of("CGPT-A2") == {"conv-b-0002"},
        "same text twice = two messages, not more": ok_user.get("conv-b-0002") == 2 and ok_user.get("cl-old-0001") == 2,
        "new chat: messages keep the id it gets": conv_of("CGPT-U4") == {"new-conv-0004"} and conv_of("CL-U3") == {"cl-new-0003"},
        "history on screen never imported": not any(s in text for s in ("HISTORIA-ANTIGUA", "HISTORIA-B", "CL-HISTORIA")),
        "Claude: user message captured": one("CL-U1") and conv_of("CL-U1") == {"cl-old-0001"},
        "Claude: reply captured once, complete, indentation kept": one("CL-A1") and "    indentado()" in by("CL-A1")[0]["data"]["text"],
        "attachments, images, buttons and screen-reader labels not captured":
            one("CGPT-U5") and not any(s in text for s in ("ADJUNTO-SECRETO", "base64", "Copiar", "Reintentar", "Dijiste", "ChatGPT dijo")),
        "secrets and emails redacted": "sk-abcdefghijklmnop" not in text and "yo@ejemplo.com" not in text and "abc123secreto" not in text,
        "unauthorized domain produces nothing": "EXAMPLE-" not in text,
        "two profiles kept apart": profiles == {("personal", "chatgpt_web"), ("trabajo", "claude_web")} and len(set(installs.values())) == 2,
        "disabled in Barrerapp: nothing stored": "CL-DESACTIVADO" not in text,
        "host unreachable → queued → delivered after reconnecting": one("CL-EN-COLA") and one("CL-DESPUES-DE-RECONECTAR"),
        "Barrerapp closed: spool written, nothing ingested yet": bool(msgs) and not evidence_before,
        "Barrerapp opened: ingested once, idempotent": first["inserted"] >= len(msgs) and second["inserted"] == 0 and st["messages"] == len(msgs),
        "adapter health reported for both sites": {r["src"] for r in rows if r["kind"] == "adapter_health"} == {"chatgpt_web", "claude_web"},
        "ChatGPT 2026 markup: user + reply, once each, reply complete after a slow stream": one("HILO-U1") and one("HILO-A1")
            and by("HILO-U1")[0]["data"]["role"] == "user" and by("HILO-A1")[0]["data"]["role"] == "assistant"
            and by("HILO-A1")[0]["data"]["text"].endswith("despacio") and "HILO-HISTORIA" not in text
            and by("HILO-A1")[0]["data"]["key"].startswith("id:") and by("HILO-U1")[0]["data"]["key"].startswith("h:"),
        "ChatGPT 2026: the «ChatGPT dijo:» label is never stored as a reply": "ChatGPT dijo" not in text,
        "Claude: the «Claude respondió:» label is never stored as a reply": "Claude respondi" not in text,
        "local probe never reaches Barrerapp": "talvt" not in text and "stopButton" not in text,
        "ChatGPT data-turn markup variant captured": one("TURNO-U1") and one("TURNO-A1") and conv_of("TURNO-A1") == {"turn-conv-0001"},
        "changed markup: nothing captured, degraded; structure diagnostic kept only in the browser": "ROTO-" not in text
            and any(r["kind"] == "adapter_health" and r["data"]["state"] == "degraded" for r in rows) and st["state"] == "degraded"
            and "roleAttrs" not in text and "attrs=" not in text
            and "roleAttrs" in (runs["degraded"].get("ext", {}).get("diagnostic") or {}).get("chatgpt_web", []),
        "known conversation reopened slowly / older turns on scroll: history never imported":
            not any(s in text for s in ("HIST-OLD-", "HIST-OLDER-")),
        "known conversation reopened slowly: new exchanges captured once": all(one(x) for x in ("HIST-U1", "HIST-A1", "HIST-U2", "HIST-A2")),
        "spool has no duplicate ids": len({m["id"] for m in msgs}) == len(msgs),
    }
    print(json.dumps({"messages": len(msgs), "conversations": st["conversations"], "profiles": [p["profile"] for p in st["profiles"]],
                      "status": st["label"], "ext_final": runs["reconnect"].get("ext")}, ensure_ascii=False))
    for k, v in checks.items():
        print(("PASA  " if v else "FALLA ") + k)
    print(f"{sum(checks.values())}/{len(checks)}")
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()

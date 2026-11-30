"""Web Conversation Capture: Chrome native messaging host. Standalone, standard library only, no network.

    Chrome extension (only https://chatgpt.com/* and https://claude.ai/*) → chrome.runtime.sendNativeMessage
    → this process (Chrome starts it; Barrerapp does not need to be open) → validate, minimize, redact
    → <data>/web_spool/web-AAAA-MM-DD.jsonl (append-only) → Barrerapp ingests into evidence.db (web.py)

Protocol: one framed message on stdin (4-byte length, native byte order, then UTF-8 JSON), one framed reply on
stdout. Messages: {"type": "ping"}, {"type": "batch", "records": [...]}, {"type": "health", ...}.
Only fields in an allowlist survive; anything else the extension sends (HTML, URLs, attachments) is dropped.
Installed by `py -3 -m pulso web-capture install` next to a copy of claude_shim.py (shared redaction + append).
"""
import hashlib
import json
import os
import re
import struct
import sys
import time

try:
    from . import claude_shim
except ImportError:                                      # installed copy: claude_shim.py sits next to this file
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import claude_shim

HOST_VERSION, SCHEMA_VERSION, REDACTION_VERSION = 1, 1, 1
CONFIG_NAME, SPOOL_NAME = "web_capture.json", "web_spool"
SOURCES = ("chatgpt_web", "claude_web")
ROLES = ("user", "assistant")
HEALTH = ("ok", "degraded", "idle", "no_label")
MAX_MESSAGE, MAX_TEXT, MAX_TITLE, MAX_RECORDS = 8 * 1024 * 1024, 100_000, 200, 200
ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,100}$")
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
KEY_RE = re.compile(r"^[A-Za-z0-9:_-]{1,120}$")
INSTALL_RE = re.compile(r"^[a-f0-9]{8,32}$")


def data_dir(argv):
    if os.environ.get("BARRERAPP_WEB_DATA_DIR"):         # set only by the end-to-end test harness on its Chrome
        return os.environ["BARRERAPP_WEB_DATA_DIR"]
    return argv[argv.index("--data-dir") + 1] if "--data-dir" in argv else "."


def load_config(folder):
    try:
        with open(os.path.join(folder, CONFIG_NAME), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def origin_ok(argv, cfg) -> bool:
    origins = [a for a in argv if a.startswith("chrome-extension://")]
    return bool(origins) and origins[0] in (cfg.get("allowed_origins") or [])


def _text(value, limit):
    if not isinstance(value, str):
        return None
    value = value.replace("\x00", "").replace("\r\n", "\n").strip()
    return value[:limit] if value else None


def _ts(value):
    return value / 1000 if isinstance(value, (int, float)) and 1.5e12 < value < 4.2e12 else time.time()


def message_record(m, profile, install, cfg, now):
    """The only shape that reaches the spool. None = not a valid message (dropped, never «garbage»)."""
    if not isinstance(m, dict):
        return None
    source, role, conv, key = m.get("source"), m.get("role"), m.get("conversation"), m.get("key")
    if source not in SOURCES or not (cfg.get("sources") or {}).get(source, True) or role not in ROLES:
        return None
    if not (isinstance(conv, str) and ID_RE.match(conv)) or not (isinstance(key, str) and KEY_RE.match(key)):
        return None
    text = _text(m.get("text"), MAX_TEXT)
    if not text:
        return None
    text = claude_shim.redact(text)
    title = _text(m.get("title"), MAX_TITLE)
    rid = hashlib.sha256(f"{source}|{install}|{conv}|{key}".encode()).hexdigest()[:32]
    return {"v": SCHEMA_VERSION, "rv": REDACTION_VERSION, "src": source, "ts": _ts(m.get("ts")), "kind": "message",
            "session": conv, "prompt": None, "repo": None, "id": rid,
            "data": {"profile": profile, "install": install, "conversation": conv,
                     "title": claude_shim.redact(title) if title else None, "role": role, "text": text,
                     "chars": len(text), "hash": claude_shim.sha(text), "key": key, "captured_at": now}}


def health_record(m, profile, install, now):
    if m.get("source") not in SOURCES or m.get("state") not in HEALTH:
        return None
    detail = _text(m.get("detail"), 120)                  # a short fixed reason; diagnostics stay in the browser
    detail = re.sub(r"[^A-Za-z0-9 _:=,;|#áéíóúñ-]", "", detail) if detail else None
    version = _text(m.get("version"), 20)
    return {"v": SCHEMA_VERSION, "rv": REDACTION_VERSION, "src": m["source"], "ts": now, "kind": "adapter_health",
            "session": None, "prompt": None, "repo": None,
            "id": hashlib.sha256(f"health|{m['source']}|{install}|{now:.6f}".encode()).hexdigest()[:32],
            "data": {"profile": profile, "install": install, "state": m["state"], "detail": detail, "version": version}}


def handle(msg, argv, folder):
    cfg = load_config(folder)
    if not cfg:
        return {"ok": False, "error": "not_configured"}
    if not origin_ok(argv, cfg):
        return {"ok": False, "error": "origin"}
    state = {"ok": True, "enabled": bool(cfg.get("enabled")), "host": HOST_VERSION,
             "sources": {s: bool((cfg.get("sources") or {}).get(s, True)) for s in SOURCES}}
    kind = msg.get("type") if isinstance(msg, dict) else None
    if kind == "ping":
        return state
    if not cfg.get("enabled"):
        return {**state, "accepted": 0, "disabled": True}
    profile, install = msg.get("profile"), msg.get("install")
    if not (isinstance(profile, str) and LABEL_RE.match(profile)) or not (isinstance(install, str) and INSTALL_RE.match(install)):
        return {**state, "ok": False, "error": "profile"}
    now = time.time()
    if kind == "batch":
        records = msg.get("records") if isinstance(msg.get("records"), list) else []
        out = [r for r in (message_record(m, profile, install, cfg, now) for m in records[:MAX_RECORDS]) if r]
    elif kind == "health":
        out = [r for r in [health_record(msg, profile, install, now)] if r]
    else:
        return {**state, "ok": False, "error": "type"}
    if out:
        lines = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out).encode("utf-8")
        claude_shim.append(cfg.get("spool_dir") or os.path.join(folder, SPOOL_NAME), lines, prefix="web")
    return {**state, "accepted": len(out), "rejected": (len(msg.get("records") or []) if kind == "batch" else 1) - len(out),
            "ids": [r["id"] for r in out if r["kind"] == "message"]}


def read_message(stream):
    head = stream.read(4)
    if len(head) != 4:
        return None
    n = struct.unpack("=I", head)[0]
    if n > MAX_MESSAGE:
        raise ValueError("too large")
    return json.loads(stream.read(n).decode("utf-8"))


def write_message(stream, obj):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("=I", len(body)) + body)
    stream.flush()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    folder = data_dir(argv)
    try:
        msg = read_message(sys.stdin.buffer)
        reply = handle(msg, argv, folder) if msg is not None else {"ok": False, "error": "empty"}
    except Exception as e:                                # never a traceback with content: the error class only
        reply = {"ok": False, "error": type(e).__name__}
        try:
            with open(os.path.join(folder, "web_capture_errors.log"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {type(e).__name__}\n")
        except Exception:
            pass
    try:
        write_message(sys.stdout.buffer, reply)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        main()
    finally:
        os._exit(0)

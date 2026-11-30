"""Official ChatGPT data export (Settings → Data controls → Export data) as a SemanticSource.

Reads conversations.json (or conversations-*.json) from the ZIP. Only user-authored messages
leave this adapter; assistant/tool/system messages are dropped here. Coverage is the moment the
export snapshot was generated (the ZIP entry timestamp), falling back to the newest message.
"""
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime

from .. import timeutil
from . import SemanticRecord, SemanticSource, SourceBatch, SourcePolicy

ADAPTER_VERSION = "export-1"


def _text_parts(content) -> str:
    if not isinstance(content, dict):
        return ""
    parts = content.get("parts") or []
    if not parts and isinstance(content.get("text"), str):
        parts = [content["text"]]
    return "\n".join(p for p in parts if isinstance(p, str))


def parse_conversations(data) -> list[dict]:
    """Normalize the export JSON into [{id, title, messages: [{role, ts, text}]}]."""
    if isinstance(data, dict):
        data = data.get("conversations", [data])
    out = []
    for conv in data or []:
        cid = conv.get("conversation_id") or conv.get("id")
        if not cid:
            continue
        msgs = []
        for node in (conv.get("mapping") or {}).values():
            m = (node or {}).get("message")
            if not m or not m.get("create_time"):
                continue
            role = (m.get("author") or {}).get("role")
            if role not in ("user", "assistant"):
                continue
            text = _text_parts(m.get("content"))
            if text.strip():
                msgs.append({"role": role, "ts": float(m["create_time"]), "text": text})
        msgs.sort(key=lambda x: x["ts"])
        out.append({"id": cid, "title": conv.get("title") or "", "messages": msgs})
    return out


def load_bytes(raw: bytes):
    """(conversations JSON, snapshot timestamp or None)."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos = [i for i in z.infolist() if re.search(r"(^|/)conversations[^/]*\.json$", i.filename)]
            if not infos:
                raise ValueError("El .zip no contiene conversations.json (¿es una exportación de ChatGPT?)")
            merged = []
            for info in sorted(infos, key=lambda i: i.filename):
                part = json.loads(z.read(info).decode("utf-8"))
                merged += part if isinstance(part, list) else part.get("conversations", [])
            snapshot = max(datetime(*i.date_time).timestamp() for i in infos)
            return merged, snapshot
    return json.loads(raw.decode("utf-8-sig")), None


class ChatGPTExportSource(SemanticSource):
    source_id = "chatgpt-export"
    adapter_version = ADAPTER_VERSION
    policy = SourcePolicy(allows_title=True, allows_user_text=True, semantic_authorized=True,
                          description="Exportación oficial de ChatGPT; solo mensajes del usuario y títulos.")

    def __init__(self, data=None, raw: bytes | None = None, origin: str = ""):
        self.raw, self.data, self.origin = raw, data, origin

    def read(self) -> SourceBatch:
        snapshot = None
        data = self.data
        provenance = {"origin": self.origin or "data"}
        if self.raw is not None:
            data, snapshot = load_bytes(self.raw)
            provenance["sha1"] = hashlib.sha1(self.raw).hexdigest()
        records = []
        for conv in parse_conversations(data):
            for m in conv["messages"]:
                if m["role"] != "user":
                    continue  # assistant text never leaves the adapter
                records.append(SemanticRecord(self.source_id, conv["id"], m["ts"], m["text"],
                                              conv["title"], f"https://chatgpt.com/c/{conv['id']}"))
        batch = SourceBatch(self.source_id, self.adapter_version, timeutil.now(), self._check(records),
                            provenance=provenance)
        # A ZIP's entry timestamp tells when OpenAI produced the snapshot; without it, the newest
        # message is the best (conservative) lower bound of coverage.
        batch.coverage_until = snapshot or batch.newest_ts
        return batch

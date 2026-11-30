"""Additional SemanticSources: a fake source for tests and a user-triggered note source.

ManualNoteSource is the only same-day path that needs no new permission: the owner pastes a
short text they wrote (e.g. a ChatGPT end-of-day summary they asked for). It is user-provided,
user-triggered and carries no URL.
"""
import hashlib

from .. import timeutil
from . import SemanticRecord, SemanticSource, SourceBatch, SourcePolicy


class FakeSource(SemanticSource):
    source_id = "fake"
    adapter_version = "fake-1"
    policy = SourcePolicy(True, True, True, "Fuente sintética para tests.")

    def __init__(self, records: list[SemanticRecord], coverage_until=None, policy=None):
        self.records, self.coverage_until = records, coverage_until
        if policy is not None:
            self.policy = policy

    def read(self) -> SourceBatch:
        batch = SourceBatch(self.source_id, self.adapter_version, timeutil.now(), self._check(list(self.records)),
                            provenance={"origin": "test"})
        batch.coverage_until = self.coverage_until or batch.newest_ts
        return batch


class ManualNoteSource(SemanticSource):
    source_id = "chatgpt-note"
    adapter_version = "note-1"
    policy = SourcePolicy(True, True, True, "Nota pegada por el usuario (p. ej. resumen diario de ChatGPT).")

    def __init__(self, text: str, title: str | None = None, at: float | None = None):
        if not (text or "").strip():
            raise ValueError("La nota está vacía")
        self.text, self.title, self.at = text.strip(), title, at

    def read(self) -> SourceBatch:
        at = self.at or timeutil.now()
        cid = "note-" + hashlib.sha1(f"{timeutil.local_day(at)}|{self.text}".encode()).hexdigest()[:16]
        title = self.title or self.text.splitlines()[0][:80]
        rec = SemanticRecord(self.source_id, cid, at, self.text, title, None)
        return SourceBatch(self.source_id, self.adapter_version, timeutil.now(), self._check([rec]),
                           coverage_until=at, provenance={"origin": "manual"})

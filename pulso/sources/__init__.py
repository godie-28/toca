"""Semantic-source abstraction.

Every source of semantic evidence (today: the official ChatGPT export; later possibly a live,
explicitly authorized channel) produces the same normalized `SemanticRecord`s. The domain
(ingest → signals → discovery → pulse) never sees ZIP files, HTML or vendor formats.

Source policy is declared per source and enforced at this boundary: only user-authored text is
passed on, titles only when the source authorizes them, and nothing from non-authorized apps.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SourcePolicy:
    allows_title: bool          # may the conversation title be used?
    allows_user_text: bool      # may user-authored text be analysed?
    semantic_authorized: bool   # is this source covered by the owner's semantic authorization?
    description: str = ""


@dataclass(frozen=True)
class SemanticRecord:
    """One user-authored message (or user-authored note) from an authorized source."""
    source_id: str              # stable id of the source, e.g. "chatgpt-export"
    conversation_id: str        # stable id inside the source (survives re-imports)
    timestamp: float            # when the user wrote it (epoch seconds)
    text: str                   # user-authored content only
    title: str | None = None    # only if the source policy allows titles
    url: str | None = None      # link back to the origin, if any


@dataclass
class SourceBatch:
    source_id: str
    adapter_version: str
    imported_at: float
    records: list[SemanticRecord]
    coverage_until: float | None = None   # the snapshot is believed complete up to here
    provenance: dict = field(default_factory=dict)

    @property
    def newest_ts(self):
        return max((r.timestamp for r in self.records), default=None)

    @property
    def oldest_ts(self):
        return min((r.timestamp for r in self.records), default=None)


class SemanticSource:
    """Interface. Implementations: ChatGPTExportSource, ManualNoteSource, FakeSource."""
    source_id = "abstract"
    adapter_version = "0"
    policy = SourcePolicy(False, False, False)

    def read(self) -> SourceBatch:  # pragma: no cover - interface
        raise NotImplementedError

    def _check(self, records: list[SemanticRecord]) -> list[SemanticRecord]:
        if not self.policy.semantic_authorized or not self.policy.allows_user_text:
            raise PermissionError(f"Source {self.source_id} is not authorized for semantic analysis")
        if not self.policy.allows_title:
            records = [SemanticRecord(r.source_id, r.conversation_id, r.timestamp, r.text, None, r.url)
                       for r in records]
        return records

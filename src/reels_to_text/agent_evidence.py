"""Lossless controller pages, separate from the complete interpretation evidence."""

from uuid import uuid4

from reels_to_text.agent_tools import (
    BoundToolCatalog,
    DescriptionItem,
    EvidencePage,
    FrameItem,
    PageItem,
    ReadEvidenceOutcome,
    TextFragment,
    ToolOutcome,
)
from reels_to_text.models import Evidence

OPERATION = "operation_" + "0" * 32


class EvidenceRegistry:
    def __init__(self, catalog: BoundToolCatalog, max_reply_bytes: int):
        self.catalog = catalog
        self.max_reply_bytes = max_reply_bytes
        self._sets: dict[str, tuple[ToolOutcome, list[PageItem]]] = {}

    def _fits(self, template: ToolOutcome, page: EvidencePage) -> bool:
        replies = (
            template.model_copy(update={"evidence": page}),
            ReadEvidenceOutcome(operation_id=OPERATION, evidence=page),
        )
        return all(
            len(reply.model_dump_json().encode("utf-8")) <= self.max_reply_bytes
            for reply in replies
        )

    def publish(self, template: ToolOutcome, evidence: list[Evidence]) -> ToolOutcome:
        if not evidence:
            return template
        existing = getattr(template, "evidence", None)
        identifier = (
            existing.evidence_set_id if existing is not None else self.catalog.issue_evidence_set()
        )
        items: list[PageItem] = []
        for item in evidence:
            if item.kind == "frame":
                converted: PageItem = FrameItem(
                    id=item.id, timestamp_seconds=item.timestamp_seconds
                )
            elif item.kind == "post_description":
                converted = DescriptionItem(id=item.id, text=item.text)
            else:
                converted = item
            # Use worst-case page numbers so a fragment fits on every later page.
            probe = EvidencePage(
                evidence_set_id=identifier,
                page=9999,
                page_size=100,
                next_page=10000,
                items=[converted],
            )
            if self._fits(template, probe):
                items.append(converted)
                continue
            if isinstance(converted, FrameItem):
                raise ValueError("A frame handle cannot fit the configured tool reply limit.")
            offset = 0
            while offset < len(converted.text):

                def fragment(length: int, converted=converted, offset=offset) -> TextFragment:
                    return TextFragment(
                        id=converted.id,
                        evidence_kind=converted.kind,
                        text=converted.text[offset : offset + length],
                        character_offset=offset,
                        total_characters=len(converted.text),
                        start_seconds=getattr(converted, "start_seconds", None),
                        end_seconds=getattr(converted, "end_seconds", None),
                    )

                low, high = 0, len(converted.text) - offset
                while low < high:
                    middle = (low + high + 1) // 2
                    if self._fits(template, probe.model_copy(update={"items": [fragment(middle)]})):
                        low = middle
                    else:
                        high = middle - 1
                if low == 0:
                    raise ValueError("Evidence metadata cannot fit the configured reply limit.")
                items.append(fragment(low))
                offset += low
        self._sets[identifier] = (template.model_copy(deep=True), items)
        return template.model_copy(update={"evidence": self.page(identifier, 0, 20)})

    def page(self, identifier: str, page_number: int, page_size: int) -> EvidencePage:
        template, items = self._sets[identifier]
        pages: list[list[PageItem]] = [[]]
        for item in items:
            candidate = [*pages[-1], item]
            if len(candidate) > page_size:
                pages.append([item])
                continue
            probe = EvidencePage(
                evidence_set_id=identifier,
                page=9999,
                page_size=page_size,
                next_page=10000,
                items=candidate,
            )
            if not self._fits(template, probe):
                pages.append([item])
            else:
                pages[-1] = candidate
        if len(pages) > 10_001 or page_number >= len(pages):
            raise ValueError("Requested evidence page is outside the retained set.")
        return EvidencePage(
            evidence_set_id=identifier,
            page=page_number,
            page_size=page_size,
            items=[item.model_copy(deep=True) for item in pages[page_number]],
            next_page=page_number + 1 if page_number + 1 < len(pages) else None,
        )

    def read(self, identifier: str, page: int, page_size: int) -> ReadEvidenceOutcome:
        return ReadEvidenceOutcome(
            operation_id=f"operation_{uuid4().hex}",
            evidence=self.page(identifier, page, page_size),
        )

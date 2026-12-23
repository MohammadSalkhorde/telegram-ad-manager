"""Select the relevant, approved, same-dialect knowledge for a text."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select

from core.constants import KnowledgeStatus
from database.session import Database
from language.normalize import normalize, tokens
from language.vocabulary import KINDS, KnowledgeService, index_text

LIMITS = {"correction": 25, "preferred": 30, "word": 30, "sample": 12, "expression": 10,
          "conversation": 5}
MAX_CHARS = 9000


@dataclass
class Knowledge:
    corrections: list = field(default_factory=list)
    preferred: list = field(default_factory=list)
    words: list = field(default_factory=list)
    samples: list = field(default_factory=list)
    expressions: list = field(default_factory=list)
    conversations: list = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {name: len(value) for name, value in vars(self).items()}


class Retriever:
    def __init__(self, db: Database, knowledge: KnowledgeService) -> None:
        self.db, self.knowledge = db, knowledge

    async def _approved(self, kind: str, dialect: str) -> list:
        model = KINDS[kind].model
        async with self.db.session() as s:
            return list(await s.scalars(select(model).where(
                model.dialect == dialect, model.status == KnowledgeStatus.APPROVED,
                model.deleted_at.is_(None)).order_by(model.id.desc())))

    async def _ranked(self, kind: str, dialect: str, query: str, category: str) -> list:
        rows = await self._approved(kind, dialect)
        wanted, haystack = tokens(query), normalize(query)
        matched = await self.knowledge.fts_ids(kind, query)

        def score(row) -> float:
            value = len(wanted & tokens(index_text(kind, row)))
            if row.id in matched:
                value += 1
            exact = ([row.word, row.persian, *(row.alt_spellings or [])] if kind == "word"
                     else [row.wrong] if kind == "correction" else [])
            if any(normalize(e) and f" {normalize(e)} " in f" {haystack} " for e in exact):
                value += 5
            if category and row.category == category:
                value += 1
            if row.context and wanted & tokens(row.context):
                value += 1
            return value

        # sorted() is stable: ties keep newest first.
        return [(row, value) for row, value in
                sorted(((r, score(r)) for r in rows), key=lambda p: -p[1])]

    async def retrieve(self, text: str, dialect: str, category: str = "") -> Knowledge:
        result = Knowledge()
        if not dialect:
            return result
        budget = MAX_CHARS

        def take(rows: list, limit: int) -> list:
            nonlocal budget
            chosen = []
            for row, kind in rows[:limit]:
                size = len(index_text(kind, row))
                if size > budget:
                    continue
                budget -= size
                chosen.append(row)
            return chosen

        # Order below is the priority order for the size budget.
        corrections = await self._ranked("correction", dialect, text, category)
        result.corrections = take([(r, "correction") for r, _ in corrections],
                                  LIMITS["correction"])
        words = await self._ranked("word", dialect, text, category)
        result.preferred = take([(r, "word") for r, _ in words if r.is_preferred],
                                LIMITS["preferred"])
        result.words = take([(r, "word") for r, s in words if not r.is_preferred and s > 0],
                            LIMITS["word"])
        samples = await self._ranked("sample", dialect, text, category)
        # A few unmatched examples still teach sentence structure and tone.
        plain = [(r, s) for r, s in samples if r.category != "expression"]
        relevant = [r for r, s in plain if s > 0] or []
        relevant += [r for r, s in plain if s == 0][:max(0, 4 - len(relevant))]
        result.samples = take([(r, "sample") for r in relevant], LIMITS["sample"])
        result.expressions = take([(r, "sample") for r, s in samples
                                   if r.category == "expression" and s > 0], LIMITS["expression"])
        conversations = await self._ranked("conversation", dialect, text, category)
        result.conversations = take([(r, "conversation") for r, _ in conversations],
                                    LIMITS["conversation"])
        return result

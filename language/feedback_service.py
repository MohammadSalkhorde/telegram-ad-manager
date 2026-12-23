"""Structured human feedback on generated text."""
from __future__ import annotations

from core.constants import Rating
from database.models import LanguageFeedback
from database.session import Database
from language.vocabulary import KnowledgeService


class FeedbackService:
    def __init__(self, db: Database, knowledge: KnowledgeService) -> None:
        self.db, self.knowledge = db, knowledge

    async def submit(self, actor_id: int, rating: Rating, source_text: str, generated_text: str,
                     dialect: str, advertisement_id: int | None = None,
                     corrected_text: str | None = None) -> int:
        async with self.db.session() as s:
            row = LanguageFeedback(rating=Rating(rating), source_text=source_text,
                                   generated_text=generated_text, dialect=dialect,
                                   admin_id=actor_id, advertisement_id=advertisement_id,
                                   corrected_text=corrected_text)
            s.add(row)
        return row.id

    async def save_corrected(self, actor_id: int, feedback_id: int, corrected: str,
                             approve: bool):
        """Attach a human edit and store it as a sample. Raw AI output is never stored."""
        async with self.db.session() as s:
            row = await s.get(LanguageFeedback, feedback_id)
            row.corrected_text = corrected
            source, dialect = row.source_text, row.dialect
        if not dialect:
            return None
        return await self.knowledge.add("sample", actor_id, {
            "achomi": corrected, "persian": source, "dialect": dialect,
            "category": "advertisement", "source": "human_edit"}, approve=approve)

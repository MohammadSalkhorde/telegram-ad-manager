"""Learning from human corrections of generated text."""
from __future__ import annotations

from core.exceptions import ValidationError
from language.vocabulary import KnowledgeService


class CorrectionService:
    def __init__(self, knowledge: KnowledgeService) -> None:
        self.knowledge = knowledge

    async def record(self, actor_id: int, *, wrong: str, correct: str, dialect: str,
                     generated_text: str = "", explanation: str = "",
                     advertisement_id: int | None = None, approve: bool = False):
        """Save a correction pair. Conflicts are flagged, never overwritten."""
        wrong, correct = wrong.strip(), correct.strip()
        if wrong == correct:
            raise ValidationError("عبارت اصلاح‌شده با عبارت نادرست یکسان است.")
        if generated_text and wrong not in generated_text:
            raise ValidationError("عبارت نادرست در متن تولیدشده پیدا نشد؛ دقیقاً همان را بفرستید.")
        return await self.knowledge.add("correction", actor_id, {
            "wrong": wrong, "correct": correct, "explanation": explanation.strip(),
            "dialect": dialect, "context": generated_text[:1000], "source": "ai_correction",
            "advertisement_id": advertisement_id}, approve=approve)

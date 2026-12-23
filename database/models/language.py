"""Achomi / Bastaki knowledge base."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.constants import KnowledgeStatus, Rating
from database.base import Base, IdMixin, enum_check, utcnow


class LanguageProfile(IdMixin, Base):
    __tablename__ = "language_profiles"

    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(40))
    dialect: Mapped[str] = mapped_column(String(40), default="")
    region: Mapped[str] = mapped_column(String(100), default="")
    writing_style: Mapped[str] = mapped_column(String(200), default="")
    tone: Mapped[str] = mapped_column(String(200), default="")
    formality: Mapped[str] = mapped_column(String(40), default="")
    ad_style: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    instructions: Mapped[str] = mapped_column(Text, default="")
    uses_ai: Mapped[bool] = mapped_column(default=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    version: Mapped[int] = mapped_column(default=1)


class KnowledgeMixin(IdMixin):
    dialect: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(16), default=KnowledgeStatus.PENDING, index=True)
    category: Mapped[str] = mapped_column(String(40), default="")
    context: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(40), default="manual")
    created_by: Mapped[int] = mapped_column(BigInteger)
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None]


class LanguageSample(KnowledgeMixin, Base):
    __tablename__ = "language_samples"
    __table_args__ = (enum_check("status", KnowledgeStatus),)

    achomi: Mapped[str] = mapped_column(Text)
    persian: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    tone: Mapped[str] = mapped_column(String(80), default="")


class DictionaryEntry(KnowledgeMixin, Base):
    __tablename__ = "language_dictionary"
    __table_args__ = (enum_check("status", KnowledgeStatus),)

    word: Mapped[str] = mapped_column(String(200), index=True)
    persian: Mapped[str] = mapped_column(String(400))
    english: Mapped[str] = mapped_column(String(400), default="")
    pronunciation: Mapped[str] = mapped_column(String(400), default="")
    examples: Mapped[str] = mapped_column(Text, default="")
    formality: Mapped[str] = mapped_column(String(20), default="")
    alt_spellings: Mapped[list] = mapped_column(JSON, default=list)
    related: Mapped[str] = mapped_column(Text, default="")
    is_preferred: Mapped[bool] = mapped_column(default=False)


class LanguageCorrection(KnowledgeMixin, Base):
    __tablename__ = "language_corrections"
    __table_args__ = (enum_check("status", KnowledgeStatus),)

    wrong: Mapped[str] = mapped_column(Text)
    correct: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text, default="")
    advertisement_id: Mapped[int | None] = mapped_column(
        ForeignKey("advertisements.id", ondelete="SET NULL"))
    conflicts_with_id: Mapped[int | None] = mapped_column(
        ForeignKey("language_corrections.id", ondelete="SET NULL"))


class LanguageConversation(KnowledgeMixin, Base):
    __tablename__ = "language_conversations"
    __table_args__ = (enum_check("status", KnowledgeStatus),)

    line_a: Mapped[str] = mapped_column(Text)
    line_b: Mapped[str] = mapped_column(Text)
    persian: Mapped[str] = mapped_column(Text, default="")


class LanguageHistory(IdMixin, Base):
    __tablename__ = "language_history"

    kind: Mapped[str] = mapped_column(String(16), index=True)
    item_id: Mapped[int] = mapped_column(index=True)
    actor_id: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(24))
    snapshot: Mapped[dict] = mapped_column(JSON)


class LanguageFeedback(IdMixin, Base):
    __tablename__ = "language_feedback"
    __table_args__ = (enum_check("rating", Rating),)

    rating: Mapped[str] = mapped_column(String(20))
    source_text: Mapped[str] = mapped_column(Text)
    generated_text: Mapped[str] = mapped_column(Text)
    corrected_text: Mapped[str | None] = mapped_column(Text)
    dialect: Mapped[str] = mapped_column(String(40), default="")
    admin_id: Mapped[int] = mapped_column(BigInteger)
    advertisement_id: Mapped[int | None] = mapped_column(
        ForeignKey("advertisements.id", ondelete="SET NULL"))


class LanguageTestCase(IdMixin, Base):
    __tablename__ = "language_test_cases"

    source_text: Mapped[str] = mapped_column(Text)
    reference_text: Mapped[str] = mapped_column(Text)
    profile_id: Mapped[int] = mapped_column(ForeignKey("language_profiles.id"))
    is_active: Mapped[bool] = mapped_column(default=True)


class LanguageEvaluation(IdMixin, Base):
    __tablename__ = "language_evaluations"

    run_id: Mapped[str] = mapped_column(String(32), index=True)
    test_case_id: Mapped[int] = mapped_column(
        ForeignKey("language_test_cases.id", ondelete="CASCADE"), index=True)
    output: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str | None] = mapped_column(String(512))
    similarity: Mapped[float | None]  # character similarity to the human reference
    human_rating: Mapped[str | None] = mapped_column(String(20))
    knowledge: Mapped[dict] = mapped_column(JSON, default=dict)

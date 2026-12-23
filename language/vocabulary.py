"""Knowledge management: samples, dictionary, corrections, conversations.

All four kinds share the approval workflow, history, search index and soft delete.
Only approved rows are ever treated as verified linguistic truth.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import select, text

from core.constants import PAGE_SIZE, KnowledgeStatus
from core.exceptions import NotFound, ValidationError
from core.logging import get_logger
from database.base import utcnow
from database.models import (DictionaryEntry, LanguageConversation, LanguageCorrection,
                             LanguageHistory, LanguageSample)
from database.repositories.repos import ActivityRepo
from database.session import Database
from language.normalize import normalize, tokens

log = get_logger("language")


@dataclass(frozen=True)
class Kind:
    model: type
    required: tuple[str, ...]
    fields: tuple[str, ...]
    label: str


_COMMON = ("dialect", "category", "context", "source")
KINDS: dict[str, Kind] = {
    "sample": Kind(LanguageSample, ("achomi",), ("achomi", "persian", "note", "tone", *_COMMON),
                   "نمونه جمله"),
    "word": Kind(DictionaryEntry, ("word", "persian"),
                 ("word", "persian", "english", "pronunciation", "examples", "formality",
                  "alt_spellings", "related", "is_preferred", *_COMMON), "واژه"),
    "correction": Kind(LanguageCorrection, ("wrong", "correct"),
                       ("wrong", "correct", "explanation", "advertisement_id", *_COMMON),
                       "اصلاح"),
    "conversation": Kind(LanguageConversation, ("line_a", "line_b"),
                         ("line_a", "line_b", "persian", *_COMMON), "گفتگو"),
}


def kind_of(name: str) -> Kind:
    if name not in KINDS:
        raise ValidationError("نوع دانش نامعتبر است.")
    return KINDS[name]


def snapshot(item) -> dict:
    return json.loads(json.dumps(
        {c.name: getattr(item, c.name) for c in item.__table__.columns}, default=str))


def index_text(kind: str, item) -> str:
    parts = []
    for name in kind_of(kind).fields:
        value = getattr(item, name)
        if name in ("dialect", "source", "category", "is_preferred", "advertisement_id"):
            continue
        parts.extend(value if isinstance(value, list) else [str(value or "")])
    return normalize(" ".join(parts))


class KnowledgeService:
    def __init__(self, db: Database) -> None:
        self.db = db

    # -- internal helpers ----------------------------------------------------
    async def _index(self, s, kind: str, item) -> None:
        if not self.db.has_fts:
            return
        await s.execute(text("DELETE FROM knowledge_fts WHERE kind=:k AND item_id=:i"),
                        {"k": kind, "i": item.id})
        if item.deleted_at is None:
            await s.execute(text("INSERT INTO knowledge_fts(kind,item_id,body) VALUES(:k,:i,:b)"),
                            {"k": kind, "i": item.id, "b": index_text(kind, item)})

    @staticmethod
    def _history(s, kind: str, item, actor_id: int, action: str) -> None:
        s.add(LanguageHistory(kind=kind, item_id=item.id, actor_id=actor_id, action=action,
                              snapshot=snapshot(item)))

    async def _find_conflict(self, s, kind: str, item):
        """Return the approved row this item contradicts, if any."""
        if kind == "correction":
            rows = await s.scalars(select(LanguageCorrection).where(
                LanguageCorrection.dialect == item.dialect,
                LanguageCorrection.status == KnowledgeStatus.APPROVED,
                LanguageCorrection.deleted_at.is_(None), LanguageCorrection.id != item.id))
            return next((r for r in rows if normalize(r.wrong) == normalize(item.wrong)
                         and normalize(r.correct) != normalize(item.correct)), None)
        if kind == "word" and item.is_preferred:
            rows = await s.scalars(select(DictionaryEntry).where(
                DictionaryEntry.dialect == item.dialect, DictionaryEntry.is_preferred,
                DictionaryEntry.status == KnowledgeStatus.APPROVED,
                DictionaryEntry.deleted_at.is_(None), DictionaryEntry.id != item.id))
            return next((r for r in rows if normalize(r.persian) == normalize(item.persian)
                         and normalize(r.word) != normalize(item.word)), None)
        return None

    async def _apply_status(self, s, kind: str, item, status: str) -> None:
        if status == KnowledgeStatus.APPROVED:
            conflict = await self._find_conflict(s, kind, item)
            if conflict:
                status = KnowledgeStatus.CONFLICT
                if kind == "correction":
                    item.conflicts_with_id = conflict.id
        item.status = status

    # -- operations ----------------------------------------------------------
    async def add(self, kind: str, actor_id: int, data: dict, approve: bool = False):
        """Create knowledge. `approve` must only be set for an owner's own human input."""
        spec = kind_of(kind)
        unknown = set(data) - set(spec.fields)
        if unknown:
            raise ValidationError(f"فیلد نامعتبر: {', '.join(sorted(unknown))}")
        if not data.get("dialect"):
            raise ValidationError("گویش مشخص نشده است.")
        for name in spec.required:
            if not str(data.get(name) or "").strip():
                raise ValidationError(f"فیلد {name} خالی است.")
        async with self.db.session() as s:
            item = spec.model(**data, created_by=actor_id, status=KnowledgeStatus.PENDING)
            s.add(item)
            await s.flush()
            if approve:
                await self._apply_status(s, kind, item, KnowledgeStatus.APPROVED)
                item.reviewed_by = actor_id
                await s.flush()
            await self._index(s, kind, item)
            self._history(s, kind, item, actor_id, "create")
        log.info("knowledge %s#%s added status=%s", kind, item.id, item.status)
        return item

    async def get(self, kind: str, item_id: int):
        async with self.db.session() as s:
            item = await s.get(kind_of(kind).model, item_id)
        if item is None or item.deleted_at:
            raise NotFound()
        return item

    async def _mutate(self, s, kind: str, item_id: int):
        item = await s.get(kind_of(kind).model, item_id)
        if item is None or item.deleted_at:
            raise NotFound()
        return item

    async def review(self, kind: str, actor_id: int, item_id: int, approve: bool):
        async with self.db.session() as s:
            item = await self._mutate(s, kind, item_id)
            self._history(s, kind, item, actor_id, "review")
            await self._apply_status(
                s, kind, item,
                KnowledgeStatus.APPROVED if approve else KnowledgeStatus.REJECTED)
            item.reviewed_by = actor_id
            await ActivityRepo(s).record(actor_id, f"knowledge.{item.status}", f"{kind}#{item_id}")
        return item

    async def resolve_conflict(self, kind: str, actor_id: int, item_id: int, use_new: bool):
        """Owner decision between a conflicting entry and the approved one(s)."""
        async with self.db.session() as s:
            item = await self._mutate(s, kind, item_id)
            if item.status != KnowledgeStatus.CONFLICT:
                raise ValidationError("این مورد در حالت تعارض نیست.")
            self._history(s, kind, item, actor_id, "resolve")
            if use_new:
                while (old := await self._find_conflict(s, kind, item)) is not None:
                    self._history(s, kind, old, actor_id, "superseded")
                    old.status = KnowledgeStatus.REJECTED
                    await s.flush()
                item.status = KnowledgeStatus.APPROVED
            else:
                item.status = KnowledgeStatus.REJECTED
            item.reviewed_by = actor_id
        return item

    async def edit(self, kind: str, actor_id: int, item_id: int, field: str, value):
        spec = kind_of(kind)
        if field not in spec.fields:
            raise ValidationError("این فیلد قابل ویرایش نیست.")
        if field in spec.required and not str(value).strip():
            raise ValidationError("این فیلد نمی‌تواند خالی باشد.")
        async with self.db.session() as s:
            item = await self._mutate(s, kind, item_id)
            self._history(s, kind, item, actor_id, f"edit:{field}")
            setattr(item, field, value)
            item.updated_at = utcnow()
            if item.status == KnowledgeStatus.APPROVED:
                await s.flush()
                await self._apply_status(s, kind, item, KnowledgeStatus.APPROVED)
            await s.flush()
            await self._index(s, kind, item)
        return item

    async def delete(self, kind: str, actor_id: int, item_id: int) -> None:
        async with self.db.session() as s:
            item = await self._mutate(s, kind, item_id)
            self._history(s, kind, item, actor_id, "delete")
            item.deleted_at = utcnow()
            await self._index(s, kind, item)
            await ActivityRepo(s).record(actor_id, "knowledge.delete", f"{kind}#{item_id}")

    async def history(self, kind: str, item_id: int) -> list[LanguageHistory]:
        async with self.db.session() as s:
            return list(await s.scalars(select(LanguageHistory).where(
                LanguageHistory.kind == kind, LanguageHistory.item_id == item_id)
                .order_by(LanguageHistory.id)))

    async def list(self, kind: str, status: str | None = None, page: int = 0,
                   size: int = PAGE_SIZE):
        model = kind_of(kind).model
        where = [model.deleted_at.is_(None)]
        if status:
            where.append(model.status == status)
        from database.repositories.base import Repository

        repo_type = type("_Repo", (Repository,), {"model": model})
        async with self.db.session() as s:
            query = select(model).where(*where).order_by(model.id.desc())
            return await repo_type(s).page(query, page, size)

    async def search(self, query: str, limit: int = 20) -> list[tuple[str, object]]:
        needle = normalize(query)
        if not needle:
            return []
        found: list[tuple[str, object]] = []
        for name, spec in KINDS.items():
            async with self.db.session() as s:
                rows = await s.scalars(select(spec.model).where(spec.model.deleted_at.is_(None))
                                       .order_by(spec.model.id.desc()))
                found += [(name, r) for r in rows if needle in index_text(name, r)]
        return found[:limit]

    async def fts_ids(self, kind: str, query_text: str, limit: int = 100) -> set[int]:
        words = sorted(tokens(query_text))[:60]
        if not (self.db.has_fts and words):
            return set()
        match = " OR ".join(f'"{w}"' for w in words)
        async with self.db.session() as s:
            rows = await s.execute(text(
                "SELECT item_id FROM knowledge_fts WHERE knowledge_fts MATCH :m AND kind=:k "
                "ORDER BY rank LIMIT :l"), {"m": match, "k": kind, "l": limit})
            return {int(r[0]) for r in rows}

    async def export_json(self) -> str:
        data: dict = {"format": "achomi-knowledge", "version": 1}
        for name, spec in KINDS.items():
            async with self.db.session() as s:
                rows = await s.scalars(select(spec.model).where(spec.model.deleted_at.is_(None)))
                data[name] = [{**{f: getattr(r, f) for f in spec.fields
                                  if f != "advertisement_id"}, "status": r.status} for r in rows]
        return json.dumps(data, ensure_ascii=False, indent=2)

    async def import_json(self, actor_id: int, raw: str, dialect: str) -> tuple[int, int]:
        """Import rows as PENDING (never auto-approved). Returns (added, skipped)."""
        try:
            data = json.loads(raw)
            assert isinstance(data, dict)
        except (ValueError, AssertionError) as exc:
            raise ValidationError("فایل JSON معتبر نیست.") from exc
        added = skipped = 0
        for name, spec in KINDS.items():
            async with self.db.session() as s:
                rows = await s.scalars(select(spec.model).where(spec.model.deleted_at.is_(None)))
                existing = {(r.dialect, *(getattr(r, f) for f in spec.required)) for r in rows}
            for row in data.get(name, []):
                if not isinstance(row, dict):
                    skipped += 1
                    continue
                clean = {k: v for k, v in row.items()
                         if k in spec.fields and k != "advertisement_id" and v is not None
                         and isinstance(v, bool if k == "is_preferred" else
                                        list if k == "alt_spellings" else str)}
                clean.setdefault("dialect", dialect)
                clean["source"] = "import"
                marker = (clean["dialect"], *(clean.get(f) for f in spec.required))
                if marker in existing or not all(str(clean.get(f) or "").strip()
                                                 for f in spec.required):
                    skipped += 1
                    continue
                await self.add(name, actor_id, clean)
                existing.add(marker)
                added += 1
        return added, skipped

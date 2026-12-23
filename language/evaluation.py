"""Fixed test sentences compared against human references over time."""
from __future__ import annotations

import uuid
from difflib import SequenceMatcher

from sqlalchemy import select

from core.constants import Rating
from core.exceptions import AppError, NotFound, ValidationError
from database.models import (DictionaryEntry, LanguageCorrection, LanguageEvaluation,
                             LanguageSample, LanguageTestCase)
from database.repositories.base import Repository
from database.session import Database
from language.engine import LanguageEngine
from language.normalize import normalize


def similarity(a: str, b: str) -> float:
    """Character similarity to the reference. NOT a proficiency score."""
    return round(SequenceMatcher(None, normalize(a), normalize(b), autojunk=False).ratio(), 3)


class _CaseRepo(Repository[LanguageTestCase]):
    model = LanguageTestCase


class EvaluationService:
    def __init__(self, db: Database, engine: LanguageEngine) -> None:
        self.db, self.engine = db, engine

    async def add_case(self, source: str, reference: str, profile_id: int) -> int:
        if not source.strip() or not reference.strip():
            raise ValidationError("متن آزمون و پاسخ مرجع نباید خالی باشند.")
        async with self.db.session() as s:
            case = await _CaseRepo(s).add(LanguageTestCase(
                source_text=source, reference_text=reference, profile_id=profile_id))
        return case.id

    async def cases(self) -> list[LanguageTestCase]:
        async with self.db.session() as s:
            return await _CaseRepo(s).all(LanguageTestCase.is_active)

    async def remove_case(self, case_id: int) -> None:
        async with self.db.session() as s:
            (await _CaseRepo(s).require(case_id)).is_active = False

    async def _knowledge_size(self) -> dict[str, int]:
        sizes = {}
        async with self.db.session() as s:
            for name, model in (("samples", LanguageSample), ("words", DictionaryEntry),
                                ("corrections", LanguageCorrection)):
                repo = type("_R", (Repository,), {"model": model})(s)
                sizes[name] = await repo.count(model.status == "approved",
                                               model.deleted_at.is_(None))
        return sizes

    async def run(self) -> str:
        cases = await self.cases()
        if not cases:
            raise ValidationError("ابتدا جمله‌ی آزمون اضافه کنید.")
        run_id, knowledge = uuid.uuid4().hex, await self._knowledge_size()
        for case in cases:
            row = LanguageEvaluation(run_id=run_id, test_case_id=case.id, knowledge=knowledge)
            try:
                row.output = await self.engine.generate_text(case.source_text, case.profile_id)
                row.similarity = similarity(row.output, case.reference_text)
            except AppError as exc:
                row.error = str(exc)[:512]
            async with self.db.session() as s:
                s.add(row)
        return run_id

    async def results(self, run_id: str):
        async with self.db.session() as s:
            rows = await s.execute(
                select(LanguageEvaluation, LanguageTestCase)
                .join(LanguageTestCase, LanguageTestCase.id == LanguageEvaluation.test_case_id)
                .where(LanguageEvaluation.run_id == run_id).order_by(LanguageEvaluation.id))
            return [(e, c) for e, c in rows]

    async def rate(self, evaluation_id: int, rating: Rating) -> None:
        async with self.db.session() as s:
            row = await s.get(LanguageEvaluation, evaluation_id)
            if row is None:
                raise NotFound()
            row.human_rating = Rating(rating)

    async def history(self, limit: int = 10) -> list[dict]:
        """Newest first, with changes relative to the previous run of the same cases."""
        async with self.db.session() as s:
            rows = list(await s.scalars(select(LanguageEvaluation).order_by(LanguageEvaluation.id)))
        runs: dict[str, list[LanguageEvaluation]] = {}
        for row in rows:
            runs.setdefault(row.run_id, []).append(row)
        previous: dict[int, float] = {}
        summaries = []
        for run_id, items in runs.items():
            scored = [i for i in items if i.similarity is not None]
            rated = [i for i in items if i.human_rating]
            good = [i for i in rated if i.human_rating in (Rating.CORRECT, Rating.MOSTLY)]
            summaries.append({
                "run_id": run_id, "at": items[0].created_at, "cases": len(items),
                "errors": len(items) - len(scored),
                "similarity": (sum(i.similarity for i in scored) / len(scored)) if scored else None,
                "rated": len(rated), "approved": len(good),
                "improved": sum(1 for i in scored if i.test_case_id in previous
                                and i.similarity > previous[i.test_case_id] + 0.02),
                "regressed": sum(1 for i in scored if i.test_case_id in previous
                                 and i.similarity < previous[i.test_case_id] - 0.02),
                "knowledge": items[0].knowledge})
            previous.update({i.test_case_id: i.similarity for i in scored})
        return summaries[::-1][:limit]

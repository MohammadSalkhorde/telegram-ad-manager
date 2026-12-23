import json

import pytest

from core.constants import Rating
from core.exceptions import ValidationError
from container import Container
from language.profiles import BASTAKI
from tests.conftest import ADMIN, OWNER, FakeGemini, make_settings

# Placeholder tokens stand in for Achomi text: tests must not invent the language.


async def word(c, value="wordA", persian="خانه", approve=True, **extra):
    return await c.knowledge.add("word", OWNER, {"word": value, "persian": persian,
                                                 "dialect": BASTAKI, **extra}, approve=approve)


async def retrieve(c, query, dialect=BASTAKI):
    return await c.formatter.retriever.retrieve(query, dialect)


async def test_profiles(c):
    profile = await c.profiles.by_code("achomi_bastaki")
    assert (profile.dialect, profile.language) == (BASTAKI, "Achomi")
    assert not (await c.profiles.by_code("original")).uses_ai
    await c.profiles.update(OWNER, profile.id, "tone", "گرم")
    assert (await c.profiles.get(profile.id)).version == 2


async def test_only_approved_same_dialect_knowledge_is_used(c):
    await word(c)
    await word(c, "pendingWord", approve=False)
    await c.knowledge.add("word", OWNER, {"word": "otherWord", "persian": "خانه",
                                          "dialect": "evazi"}, approve=True)
    found = await retrieve(c, "خانه‌ی ما")
    assert [w.word for w in found.words] == ["wordA"]
    assert (await retrieve(c, "خانه", "")).counts()["words"] == 0


async def test_approval_workflow(c):
    item = await word(c, approve=False)
    assert item.status == "pending" and not (await retrieve(c, "خانه")).words
    await c.knowledge.review("word", OWNER, item.id, True)
    assert (await retrieve(c, "خانه")).words
    await c.knowledge.review("word", OWNER, item.id, False)
    assert not (await retrieve(c, "خانه")).words


async def test_examples_corrections_and_prompt(c):
    await c.knowledge.add("sample", OWNER, {"achomi": "sampleLine", "persian": "نان تازه داریم",
                                            "dialect": BASTAKI}, approve=True)
    await c.corrections.record(OWNER, wrong="badForm", correct="goodForm", dialect=BASTAKI,
                               generated_text="x badForm y", approve=True)
    await c.keys.add(OWNER, "k", "z" * 25)
    await c.engine.generate_text("نان تازه", (await c.profiles.by_code("achomi_bastaki")).id)
    call = c.keys.client.calls[-1]
    assert "Bastaki dialect of Achomi" in call["system"]
    assert "sampleLine" in call["prompt"] and "goodForm" in call["prompt"]


async def test_conflicting_corrections_are_not_silently_replaced(c):
    first = await c.corrections.record(OWNER, wrong="bad", correct="one", dialect=BASTAKI,
                                       approve=True)
    second = await c.corrections.record(OWNER, wrong="bad", correct="two", dialect=BASTAKI,
                                        approve=True)
    assert second.status == "conflict" and second.conflicts_with_id == first.id
    assert [x.correct for x in (await retrieve(c, "bad")).corrections] == ["one"]
    await c.knowledge.resolve_conflict("correction", OWNER, second.id, True)
    assert [x.correct for x in (await retrieve(c, "bad")).corrections] == ["two"]
    assert (await c.knowledge.get("correction", first.id)).status == "rejected"
    assert await c.knowledge.history("correction", first.id)
    with pytest.raises(ValidationError):
        await c.corrections.record(OWNER, wrong="missing", correct="x", dialect=BASTAKI,
                                   generated_text="abc")


async def test_knowledge_persists_across_restart_and_search(c):
    item = await word(c, "كلمه‌ي", alt_spellings=["alt1"])
    restarted = Container(make_settings(c.db.path), FakeGemini())
    await restarted.start()
    try:
        assert (await restarted.knowledge.get("word", item.id)).word == "كلمه‌ي"  # untouched
        assert await restarted.knowledge.search("کلمه ی")
        assert (await restarted.formatter.retriever.retrieve("alt1", BASTAKI)).words
    finally:
        await restarted.close()
    await c.knowledge.delete("word", OWNER, item.id)
    assert not await c.knowledge.search("alt1")


async def test_import_is_pending_and_export_roundtrips(c):
    raw = json.dumps({"sample": [{"achomi": "s1"}, {"achomi": ""}, "junk"]})
    assert await c.knowledge.import_json(OWNER, raw, BASTAKI) == (1, 2)
    assert (await c.knowledge.list("sample", "pending"))[1] == 1
    assert json.loads(await c.knowledge.export_json())["sample"][0]["achomi"] == "s1"
    assert await c.knowledge.import_json(OWNER, raw, BASTAKI) == (0, 3)


async def test_feedback_rejected_output_never_becomes_knowledge(c):
    feedback = await c.feedback.submit(ADMIN, Rating.INCORRECT, "src", "bad output", BASTAKI)
    assert (await c.knowledge.list("sample"))[1] == 0
    item = await c.feedback.save_corrected(ADMIN, feedback, "human text", approve=False)
    assert item.status == "pending" and item.achomi == "human text"


async def test_evaluation_history(c):
    await c.keys.add(OWNER, "k", "z" * 25)
    profile = await c.profiles.by_code("achomi_bastaki")
    await c.evaluation.add_case("abc", "✨ abc", profile.id)
    c.keys.client.queue = [json.dumps({"items": [{"index": 0, "text": "zzz"}]})]
    first = await c.evaluation.run()
    await c.evaluation.run()
    history = await c.evaluation.history()
    assert len(history) == 2 and history[0]["improved"] == 1
    await c.evaluation.rate((await c.evaluation.results(first))[0][0].id, Rating.INCORRECT)
    assert (await c.evaluation.history())[1]["rated"] == 1
    assert (await c.reports.learning())["test_cases"] == 1

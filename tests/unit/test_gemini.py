import json

import pytest
from google.genai import errors

from core.exceptions import AIOutputRejected, AIUnavailable
from integrations.gemini.client import ErrorKind, classify_error
from integrations.gemini.schemas import SourceItem, parse_response, preservation_errors
from language.engine import sources_from_ad
from tests.conftest import OWNER, ready_ad

KEYS = ["k" * 25, "l" * 25, "m" * 25]


def api_error(code, message="x", details=None):
    return errors.APIError(code, {"error": {"code": code, "message": message, "status": "S",
                                            "details": details or []}})


async def add_keys(c, groups=("a", "b", "c")):
    return [await c.keys.add(OWNER, f"key{i}", KEYS[i], group, i)
            for i, group in enumerate(groups)]


def test_error_classification():
    assert classify_error(api_error(429)).kind == ErrorKind.RATE_LIMIT
    quota = classify_error(api_error(429, "PerDay quota", [{"retryDelay": "37s"}]))
    assert (quota.kind, quota.retry_after) == (ErrorKind.QUOTA, 37.0)
    assert classify_error(api_error(400, "API key not valid")).kind == ErrorKind.INVALID_KEY
    assert classify_error(api_error(403)).kind == ErrorKind.AUTH
    assert classify_error(api_error(400)).kind == ErrorKind.INVALID_REQUEST
    assert classify_error(api_error(503)).kind == ErrorKind.SERVER
    assert classify_error(TimeoutError()).kind == ErrorKind.NETWORK
    assert classify_error(RuntimeError()).kind == ErrorKind.UNKNOWN


async def test_keys_are_encrypted_and_selected_by_priority(c):
    await add_keys(c)
    stored = await c.keys.list()
    assert KEYS[0] not in stored[0].encrypted_key
    assert (await c.keys.select_key()).name == "key0"


async def test_failover_respects_quota_groups(c):
    await add_keys(c, ("shared", "shared", "other"))
    c.keys.client.queue = [api_error(429), "ok"]
    assert await c.keys.execute("p", "s", {}) == "ok"
    assert [call["key"] for call in c.keys.client.calls] == [KEYS[0], KEYS[2]]
    assert (await c.keys.select_key()).name == "key2"  # key1 shares key0's cooled quota
    stats = await c.reports.gemini()
    assert (stats["requests"], stats["failovers"], stats["quota_errors"]) == (2, 1, 1)


async def test_invalid_request_does_not_switch_keys(c):
    await add_keys(c)
    c.keys.client.queue = [api_error(400)]
    with pytest.raises(AIUnavailable):
        await c.keys.execute("p", "s", {})
    assert len(c.keys.client.calls) == 1


async def test_network_errors_are_bounded(c):
    await add_keys(c)
    c.keys.client.queue = [TimeoutError()] * 5
    with pytest.raises(AIUnavailable):
        await c.keys.execute("p", "s", {})
    assert [call["key"] for call in c.keys.client.calls] == [KEYS[0]] * 3


async def test_invalid_key_is_disabled_and_error_is_masked(c):
    await add_keys(c, ("a",))
    c.keys.client.queue = [api_error(400, f"API key not valid {KEYS[0]}")]
    with pytest.raises(AIUnavailable):
        await c.keys.execute("p", "s", {})
    key = (await c.keys.list())[0]
    assert key.health == "invalid" and KEYS[0] not in key.last_error
    assert await c.keys.select_key() is None


def test_json_validation_and_content_preservation():
    source = [SourceItem(index=1, text="قیمت ۱۲۰۰ تومان https://a.ir/x @shop_ir 0917-123")]
    good = "✨ قیمت 1,200 تومان https://a.ir/x @shop_ir 0917-123"
    assert parse_response(json.dumps({"items": [{"index": 1, "text": good}]}), source)[1] == good
    for bad in (good.replace("1,200", "1100"), good.replace("a.ir/x", "a.ir/y"),
                good + " https://evil.com", good + " 50 درصد تخفیف", good.replace("@shop_ir", "")):
        assert preservation_errors(source[0], bad), bad
    for raw in ("not json", '{"items": []}', '{"items": [{"index": 2, "text": "a"}]}'):
        with pytest.raises(AIOutputRejected):
            parse_response(raw, source)


async def test_generation_keeps_original_until_approved(c):
    await add_keys(c)
    ad = await ready_ad(c)
    profile = await c.profiles.by_code("achomi_bastaki")
    texts = await c.engine.generate_for_ad(ad, profile.id)
    await c.ads.set_generated(ad.id, texts, profile.id)
    message = (await c.ads.get(ad.id)).messages[0]
    assert message.effective_text == message.text and message.generated_text.startswith("✨")
    await c.ads.choose(ad.id, "ai")
    assert (await c.ads.get(ad.id)).messages[0].effective_text.startswith("✨")
    assert sources_from_ad(ad)[0].index == message.id


async def test_ai_disabled(c):
    await c.set_ai_enabled(False)
    with pytest.raises(AIUnavailable):
        await c.engine.generate_text("سلام", (await c.profiles.by_code("fa_formal")).id)

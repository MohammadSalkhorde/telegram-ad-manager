from types import SimpleNamespace

import pytest

from core.constants import AdStatus, Role
from core.exceptions import PermissionDenied, ValidationError
from services.media_service import extract_content, parse_buttons, utf16_len
from tests.conftest import ADMIN, OWNER, STRANGER, Member, add_channel, photo, ready_ad, text
from services.channel_service import ChatInfo


async def test_owner_admin_and_stranger(c):
    assert (await c.admins.require(OWNER, owner=True)).is_owner
    assert not (await c.admins.require(ADMIN)).is_owner
    with pytest.raises(PermissionDenied):
        await c.admins.require(ADMIN, owner=True)
    with pytest.raises(PermissionDenied):
        await c.admins.require(STRANGER)


async def test_role_restrictions(c):
    with pytest.raises(PermissionDenied):
        await c.admins.add(ADMIN, 333)
    with pytest.raises(ValidationError):
        await c.admins.remove(OWNER, OWNER)
    await c.admins.set_role(OWNER, ADMIN, Role.OWNER)
    assert (await c.admins.require(ADMIN, owner=True)).is_owner
    await c.admins.remove(OWNER, ADMIN)
    with pytest.raises(PermissionDenied):
        await c.admins.require(ADMIN)


async def test_multiple_ordered_messages_and_media(c):
    ad = await ready_ad(c, photo(message_id=1), text("دو"), text("سه"))
    assert [m.position for m in ad.messages] == [0, 1, 2]
    assert ad.messages[0].media.file_id == "F1" and ad.messages[0].media.height == 20
    await c.ads.move_message(ad.id, ad.messages[2].id, -2)
    assert [m.text for m in (await c.ads.get(ad.id)).messages] == ["سه", "عکس", "دو"]
    ad = await c.ads.get(ad.id)
    await c.ads.remove_message(ad.id, ad.messages[1].id)
    assert [m.position for m in (await c.ads.get(ad.id)).messages] == [0, 1]


async def test_album_parts_arriving_out_of_order(c):
    ad = await c.ads.create(OWNER, "album")
    await c.ads.add_message(ad.id, photo("b", "g", 11))
    await c.ads.add_message(ad.id, photo("a", "g", 10))
    assert [m.text for m in (await c.ads.get(ad.id)).messages] == ["a", "b"]


async def test_editing_never_overwrites_original(c):
    ad = await ready_ad(c, text("اصلی"))
    await c.ads.set_manual(ad.id, ad.messages[0].id, "دستی")
    message = (await c.ads.get(ad.id)).messages[0]
    assert (message.text, message.effective_text) == ("اصلی", "دستی")


async def test_soft_delete_restore_archive_duplicate_template(c):
    ad = await ready_ad(c)
    await c.ads.soft_delete(OWNER, ad.id)
    assert (await c.ads.search())[1] == 0
    assert (await c.ads.search(deleted=True))[1] == 1
    await c.ads.restore(OWNER, ad.id)
    await c.ads.archive(OWNER, ad.id)
    assert (await c.ads.get(ad.id)).status == AdStatus.ARCHIVED
    await c.ads.restore(OWNER, ad.id)
    assert (await c.ads.get(ad.id)).status == AdStatus.READY
    copy = await c.ads.duplicate(OWNER, ad.id)
    template = await c.ads.save_template(OWNER, ad.id)
    made = await c.ads.from_template(OWNER, template)
    assert copy.messages[0].text == made.messages[0].text == ad.messages[0].text
    assert (await c.ads.search(query="%"))[1] == 0


async def test_channel_permissions_and_untrusted_adder(c):
    good = await add_channel(c, -1001)
    assert good.is_active and good.can_post
    bad, _ = await c.channels.register(ChatInfo(-1002, "x", None, "channel"), Member(), STRANGER)
    assert not bad.is_active
    lost = await add_channel(c, -1001, status="administrator", can_post_messages=False)
    assert not lost.can_post
    removed = await add_channel(c, -1001, status="kicked")
    assert not removed.is_active and await c.channels.eligible() == []
    assert (await add_channel(c, -1001)).is_active


def _message(**fields):
    base = dict(photo=None, animation=None, video=None, audio=None, voice=None, video_note=None,
                document=None, text=None, caption=None, entities=None, caption_entities=None,
                reply_markup=None, media_group_id=None, message_id=5)
    base.update(fields)
    return SimpleNamespace(**base)


def test_media_extraction_and_limits():
    gif = SimpleNamespace(file_id="a", file_unique_id="b")
    assert extract_content(_message(animation=gif, document=gif)).content_type == "animation"
    with pytest.raises(ValidationError):
        extract_content(_message(video=gif, caption="x" * 1025))
    with pytest.raises(ValidationError):
        extract_content(_message(text="😀" * 2100))  # 4200 UTF-16 units
    with pytest.raises(ValidationError):
        extract_content(_message())
    assert utf16_len("😀") == 2
    assert parse_buttons("سایت | https://a.ir")[0][0]["url"] == "https://a.ir"
    with pytest.raises(ValidationError):
        parse_buttons("bad | javascript:alert(1)")

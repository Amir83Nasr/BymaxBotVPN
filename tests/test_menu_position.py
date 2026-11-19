"""Fresh messages must not strand the in-place menu higher up in the chat."""

from __future__ import annotations

from tests.test_bot_flows import _bot, _cb


def _msg(chat_id: int, text: str) -> dict:
    return {
        "message_id": 1,
        "chat": {"id": chat_id},
        "from": {"id": chat_id},
        "text": text,
    }


def _menu(bot, chat_id: int = 100) -> tuple[int, str, dict]:
    bot._dispatch({"message": _msg(chat_id, "/menu")})
    _, message_id, text, keyboard, _ = bot._screens[chat_id]
    return message_id, text, keyboard


def test_menu_navigation_does_not_repost_the_menu():
    bot = _bot()
    menu_id, _, _ = _menu(bot)
    bot._dispatch({"callback_query": _cb("cfgs", message_id=menu_id)})
    assert len(bot.tg.messages) == 1
    assert bot.tg.deleted == []


def test_config_file_delivery_reposts_the_menu_as_the_last_message():
    bot = _bot()
    old_id, menu_text, keyboard = _menu(bot)

    bot._dispatch({"callback_query": _cb("cnx<amir.nasr", message_id=old_id)})

    assert bot.tg.documents[-1] == (100, "amir.nasr.conf")
    assert bot.tg.messages[-1] == (100, menu_text)
    assert bot.tg.last_markup == keyboard
    assert (100, old_id) in bot.tg.deleted
    assert bot._screens[100][1] == bot.tg.sent_ids[100]


def test_qr_delivery_reposts_the_menu_as_the_last_message():
    bot = _bot()
    old_id, menu_text, keyboard = _menu(bot)

    bot._dispatch({"callback_query": _cb("cnq<amir.nasr", message_id=old_id)})

    assert bot.tg.photos[-1][0] == 100
    assert bot.tg.messages[-1] == (100, menu_text)
    assert bot.tg.last_markup == keyboard
    assert (100, old_id) in bot.tg.deleted


def test_admin_add_config_flow_keeps_the_menu_at_the_bottom():
    bot = _bot()
    menu_id, menu_text, _ = _menu(bot, 1)

    bot._dispatch({"callback_query": _cb("acf<amir.nasr", chat_id=1, message_id=menu_id)})
    prompt_id = bot.tg.sent_ids[1]
    assert bot.tg.messages[-1][0] == 1
    assert bot.tg.messages[-1][1] != menu_text  # the prompt stays last
    assert (1, menu_id) not in bot.tg.deleted  # the menu was not refreshed

    bot._dispatch({"message": _msg(1, "newcfg")})
    assert bot.tg.messages[-1] == (1, menu_text)  # menu returns after success
    assert (1, prompt_id) in bot.tg.deleted
    assert len(bot.tg.documents) == 1


def test_admin_queue_cards_stay_below_their_header():
    bot = _bot()
    bot.db.add_config_request(100, "amir.nasr", "امیرحسین")
    menu_id, _, _ = _menu(bot, 1)

    bot._dispatch({"callback_query": _cb("a_joins", chat_id=1, message_id=menu_id)})

    assert bot.tg.messages[-1][0] == 1  # the last message is a request card
    assert bot.tg.messages[-1][1] != bot._screens[1][2]
    assert (1, menu_id) not in bot.tg.deleted  # the header was not re-posted


def test_stale_menu_keyboard_is_cleared_when_delete_fails():
    bot = _bot()
    old_id, _, _ = _menu(bot)
    bot.tg.delete_message = lambda chat_id, message_id: False
    cleared = []
    bot.tg.edit_message_reply_markup = lambda chat_id, message_id, markup: cleared.append(
        (chat_id, message_id, markup)
    )

    bot._dispatch({"callback_query": _cb("cnx<amir.nasr", message_id=old_id)})

    assert cleared == [(100, old_id, {"inline_keyboard": []})]
    assert bot.tg.messages[-1][1] == bot._screens[100][2]


def test_cancel_on_a_prompt_leaves_only_one_menu():
    bot = _bot()
    menu_id, menu_text, _ = _menu(bot, 1)

    bot._dispatch({"callback_query": _cb("a_add", chat_id=1, message_id=menu_id)})
    prompt_id = bot.tg.sent_ids[1]
    assert bot._screens[1][1] == menu_id  # the flow holds the menu in place

    bot._dispatch({"callback_query": _cb("back", chat_id=1, message_id=prompt_id)})

    assert (1, menu_id) in bot.tg.deleted  # old menu removed when screen moves
    assert bot.tg.edits[-1][2] == menu_text  # the prompt was edited into the menu
    assert bot._screens[1][1] == prompt_id  # no extra menu message was needed


def test_invite_bundle_does_not_become_the_tracked_menu():
    bot = _bot()
    menu_id, menu_text, _ = _menu(bot, 1)

    bot._dispatch({"callback_query": _cb("a_add", chat_id=1, message_id=menu_id)})
    bot._dispatch({"message": _msg(1, "newowner")})
    bot._dispatch({"message": _msg(1, "5")})

    assert any("?start=" in text for _, text in bot.tg.messages)
    assert bot.tg.messages[-1] == (1, menu_text)
    assert bot._screens[1][2] == menu_text


def _record_sends(bot) -> list[tuple[int, str, int]]:
    """Capture the id of every fresh message, including re-posted menus."""
    sent: list[tuple[int, str, int]] = []
    original = bot.tg.send_message

    def record(chat_id, text, **kw):
        result = original(chat_id, text, **kw)
        sent.append((chat_id, text, result["message_id"]))
        return result

    bot.tg.send_message = record
    return sent


def _admin_link_from(bot, data: str) -> tuple[int, int, str, dict]:
    """Reach the admin link button from a tracked screen and press it."""
    sent = _record_sends(bot)
    menu_id, _, _ = _menu(bot, 1)
    bot._dispatch({"callback_query": _cb(data, chat_id=1, message_id=menu_id)})
    screen_id, screen_text, screen_keyboard = bot._screens[1][1:4]
    sent.clear()

    bot._dispatch(
        {"callback_query": _cb("a_lp<amir.nasr", chat_id=1, message_id=screen_id)}
    )

    link = [item for item in sent if "?start=" in item[1]]
    assert len(link) == 1  # the invite is a standalone message above the menu
    assert sent[-1][2] != link[0][2]  # a fresh menu was sent after the invite
    assert bot.tg.messages[-1] == (1, screen_text)
    assert bot.tg.last_markup == screen_keyboard
    assert (1, screen_id) in bot.tg.deleted  # the old menu copy is gone
    assert (1, link[0][2]) not in bot.tg.deleted
    assert bot._screens[1][1] == sent[-1][2]
    return link[0][2], screen_id, screen_text, screen_keyboard


def test_admin_link_from_account_detail_reposts_the_detail_menu():
    _admin_link_from(_bot(), "a_ow<amir.nasr")


def test_admin_link_from_config_detail_reposts_the_detail_menu():
    _admin_link_from(_bot(), "ac<amir.nasr")


def test_admin_revoke_replaces_link_text_and_keeps_the_menu_at_the_bottom():
    bot = _bot()
    link_id, screen_id, screen_text, screen_keyboard = _admin_link_from(
        bot, "a_ow<amir.nasr"
    )
    sent = _record_sends(bot)

    bot._dispatch(
        {"callback_query": _cb("a_lr<amir.nasr", chat_id=1, message_id=link_id)}
    )

    revoke_edits = [e for e in bot.tg.edits if e[1] == link_id and "لغو" in e[2]]
    assert len(revoke_edits) == 1  # the link message becomes the revoke notice
    assert revoke_edits[0][3] == {"inline_keyboard": []}  # no buttons on it
    assert sent[-1][1] == screen_text  # a fresh menu was sent below it
    assert bot.tg.last_markup == screen_keyboard
    assert bot._screens[1][1] == sent[-1][2]
    assert (1, screen_id) in bot.tg.deleted  # only the old menu copy is removed
    assert (1, link_id) not in bot.tg.deleted
    assert not any("لغو" in text for _, text in bot.tg.messages)

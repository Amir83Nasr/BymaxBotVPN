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
    assert bot.tg.messages[-1] == (1, menu_text)  # prompt, then menu

    bot._dispatch({"message": _msg(1, "newcfg")})
    assert bot.tg.messages[-1] == (1, menu_text)  # success + file, then menu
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
    prompt_id = menu_id + 1  # the fake allocates ids sequentially
    resurfaced_id = bot._screens[1][1]

    bot._dispatch({"callback_query": _cb("back", chat_id=1, message_id=prompt_id)})

    assert (1, resurfaced_id) in bot.tg.deleted  # old menu removed when screen moved
    assert (1, prompt_id) in bot.tg.deleted  # prompt turned into a menu is replaced
    assert bot.tg.messages[-1] == (1, menu_text)
    assert bot._screens[1][1] == bot.tg.sent_ids[1]


def test_invite_bundle_does_not_become_the_tracked_menu():
    bot = _bot()
    menu_id, menu_text, _ = _menu(bot, 1)

    bot._dispatch({"callback_query": _cb("a_add", chat_id=1, message_id=menu_id)})
    bot._dispatch({"message": _msg(1, "newowner")})
    bot._dispatch({"message": _msg(1, "5")})

    assert any("?start=" in text for _, text in bot.tg.messages)
    assert bot.tg.messages[-1] == (1, menu_text)
    assert bot._screens[1][2] == menu_text

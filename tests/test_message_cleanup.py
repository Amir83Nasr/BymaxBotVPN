"""Multi-step flows keep the menu put until they finish, then clean up."""

from __future__ import annotations

from tests.test_bot_flows import _bot, _cb, _msg


def _menu(bot, chat_id: int = 100) -> tuple[int, str]:
    bot._dispatch({"message": _msg(chat_id, "/menu")})
    _, menu_id, text, _, _ = bot._screens[chat_id]
    return menu_id, text


def _sent_id(bot, chat_id: int) -> int:
    return bot.tg.sent_ids[chat_id]


def test_add_user_flow_does_not_refresh_menu_between_steps():
    bot = _bot()
    menu_id, menu_text = _menu(bot, 1)

    bot._dispatch({"callback_query": _cb("a_add", chat_id=1, message_id=menu_id)})
    name_prompt = _sent_id(bot, 1)
    assert bot._screens[1][1] == menu_id
    assert bot.tg.messages[-1][1] != menu_text

    bot._dispatch({"message": _msg(1, "new.user")})
    cap_prompt = _sent_id(bot, 1)
    assert bot._screens[1][1] == menu_id
    assert bot.tg.messages[-1][1] != menu_text

    bot._dispatch({"message": _msg(1, "5")})
    assert bot.tg.messages[-1] == (1, menu_text)
    assert bot._screens[1][1] != menu_id
    assert (1, name_prompt) in bot.tg.deleted
    assert (1, cap_prompt) in bot.tg.deleted


def test_join_approval_flow_cleans_up_its_prompts():
    bot = _bot()
    bot.db.upsert_join_request(800, "New User", "new.user")
    bot._dispatch({"callback_query": _cb("a_jok<800", chat_id=1, message_id=77)})
    name_prompt = _sent_id(bot, 1)

    bot._dispatch({"message": _msg(1, "new.user")})
    cap_prompt = _sent_id(bot, 1)
    bot._dispatch({"message": _msg(1, "0")})
    result = _sent_id(bot, 1)

    assert (1, name_prompt) in bot.tg.deleted
    assert (1, cap_prompt) in bot.tg.deleted
    assert (1, result) not in bot.tg.deleted
    assert bot.db.get_join_request(800)["status"] == "approved"


def test_next_successful_flow_removes_previous_result():
    bot = _bot()
    bot._begin_add_user(1)
    bot._handle_message(_msg(1, "first.user"))
    bot._handle_message(_msg(1, "0"))
    first_result = _sent_id(bot, 1)

    bot._begin_add_user(1)
    bot._handle_message(_msg(1, "second.user"))
    bot._handle_message(_msg(1, "0"))
    second_result = _sent_id(bot, 1)

    assert (1, first_result) in bot.tg.deleted
    assert (1, second_result) not in bot.tg.deleted


def test_new_config_file_removes_previous_file_and_qr():
    bot = _bot()
    bot._dispatch({"callback_query": _cb("cnx<amir.nasr")})
    old_file = _sent_id(bot, 100)
    bot._dispatch({"callback_query": _cb("cnq<amir.nasr")})
    old_qr = _sent_id(bot, 100)

    bot._dispatch({"callback_query": _cb("cnx<amir.nasr-laptop")})
    new_file = _sent_id(bot, 100)

    assert (100, old_file) in bot.tg.deleted
    assert (100, old_qr) in bot.tg.deleted
    assert (100, new_file) not in bot.tg.deleted


def test_new_qr_keeps_the_config_of_the_same_peer():
    bot = _bot()
    bot._dispatch({"callback_query": _cb("cnx<amir.nasr")})
    config_id = _sent_id(bot, 100)
    bot._dispatch({"callback_query": _cb("cnq<amir.nasr")})
    old_qr = _sent_id(bot, 100)
    bot._dispatch({"callback_query": _cb("cnq<amir.nasr")})
    new_qr = _sent_id(bot, 100)

    assert (100, old_qr) in bot.tg.deleted
    assert (100, config_id) not in bot.tg.deleted
    assert (100, new_qr) not in bot.tg.deleted


def test_undeletable_messages_do_not_break_flow_or_delivery():
    bot = _bot()
    attempts: list[tuple[int, int]] = []

    def cannot_delete(chat_id: int, message_id: int) -> bool:
        attempts.append((chat_id, message_id))
        return False

    bot.tg.delete_message = cannot_delete
    bot._dispatch({"callback_query": _cb("a_add", chat_id=1, message_id=77)})
    bot._dispatch({"message": _msg(1, "new.user")})
    bot._dispatch({"message": _msg(1, "0")})
    assert bot.db.get_peer("new.user") is not None

    bot._dispatch({"callback_query": _cb("cnx<amir.nasr")})
    config_id = _sent_id(bot, 100)
    bot._dispatch({"callback_query": _cb("cnx<amir.nasr-laptop")})
    assert (100, config_id) in attempts
    assert bot.tg.documents[-1] == (100, "amir.nasr-laptop.conf")

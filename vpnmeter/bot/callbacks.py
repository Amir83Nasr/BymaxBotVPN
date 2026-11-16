"""Callback-data prefixes and per-chat conversation states."""

from __future__ import annotations

# Callback prefixes (keep short — 64-byte limit)
# User menu: config / account
_CB_BACK = "back"
_CB_CONNECT = "cnx"  # دریافت کانفیگ
_CB_CONNECT_PEER = "cnx<"  # one profile of several
_CB_CONNECT_QR_PEER = "cnq<"  # دریافت QR برای یک پروفایل
_CB_BILLING = "bill"  # حساب من
_CB_PAY_PREV = "ppv"  # پرداخت کردم (یک مرحله)
# Admin menu: join requests / users / add user
_CB_ADMIN = "adm"
_CB_ADMIN_ADD = "a_add"
_CB_ADMIN_LIST = "a_list"
_CB_ADMIN_PAY_OWNER = "a_pp<"
_CB_ADMIN_CAP_OWNER = "a_cp<"
_CB_ADMIN_LINK_OWNER = "a_lp<"
_CB_ADMIN_LINK_REVOKE = "a_lr<"
_CB_ADMIN_BLOCK_OWNER = "a_bp<"
_CB_ADMIN_RENAME_OWNER = "a_rn<"
_CB_ADMIN_OWNER = "a_ow<"
_CB_JOIN_REQ = "join"
_CB_ADMIN_JOINS = "a_joins"
_CB_ADMIN_JOIN_OK = "a_jok<"
_CB_ADMIN_JOIN_NO = "a_jno<"


# Conversation states (per chat) for text-input flows.
class State:
    NONE = "none"
    ADMIN_ADD_NAME = "add_name"
    ADMIN_ADD_CAP = "add_cap"
    ADMIN_PAY_AMOUNT = "pay_amt"
    ADMIN_CAP_VALUE = "cap_val"
    ADMIN_JOIN_NAME = "join_name"
    ADMIN_JOIN_CAP = "join_cap"
    ADMIN_RENAME = "rename"
    # multi-step memory:
    # state_value[chat_id] = {"state": ..., "peer": ..., "amount": ...}

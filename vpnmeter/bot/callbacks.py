"""Callback-data prefixes and per-chat conversation states."""

from __future__ import annotations

# Callback prefixes (keep short — 64-byte limit)
# User menu: config / account
_CB_BACK = "back"
_CB_CONNECT = "cnx"  # دریافت فایل اتصال
_CB_CONNECT_PEER = "cnx<"  # فایل اتصال حساب
_CB_CONNECT_QR_PEER = "cnq<"  # دریافت QR حساب
_CB_BILLING = "bill"  # حساب من
_CB_USAGE_HISTORY = "uh"  # تاریخچه مصرف کاربر
_CB_PAY_PREV = "ppv"  # پرداخت کردم (یک مرحله)
# Admin menu: join requests / users / add user
_CB_ADMIN = "adm"
_CB_ADMIN_ADD = "a_add"
_CB_ADMIN_LIST = "a_list"
_CB_ADMIN_CAP_OWNER = "a_cp<"
_CB_ADMIN_LINK_OWNER = "a_lp<"
_CB_ADMIN_LINK_REVOKE = "a_lr<"
_CB_ADMIN_BLOCK_OWNER = "a_bp<"
_CB_ADMIN_USAGE_HISTORY = "a_uh<"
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
    ADMIN_CAP_VALUE = "cap_val"
    ADMIN_JOIN_NAME = "join_name"
    ADMIN_JOIN_CAP = "join_cap"
    # multi-step memory:
    # state_value[chat_id] = {"state": ..., "peer": ..., "amount": ...}

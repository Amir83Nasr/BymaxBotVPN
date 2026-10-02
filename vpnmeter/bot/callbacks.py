"""Callback-data prefixes and per-chat conversation states."""

from __future__ import annotations

# Callback prefixes (keep short — 64-byte limit)
_CB_BACK = "back"
_CB_USER = "usr"
_CB_STATUS = "st"
_CB_CONFIG = "cf"
_CB_QR = "qr"
_CB_USAGE = "us"
_CB_INVOICE = "inv"
_CB_SUPPORT = "sup"
_CB_PROFILES = "prfs"
_CB_PROFILE_OPEN = "pro<"
_CB_PROFILE_STATUS = "prs<"
_CB_PROFILE_USAGE = "pru<"
_CB_PROFILE_INVOICE = "pri<"
_CB_PROFILE_CONFIG = "prc<"
_CB_PROFILE_RENAME = "prr<"
_CB_PAY_PREV = "ppv"
_CB_PAY_PREV_2 = "ppv2"
_CB_ADMIN = "adm"
_CB_ADMIN_ADD = "a_add"
_CB_ADMIN_ADD_PROFILE = "a_apf"
_CB_ADMIN_ADD_PROFILE_OWNER = "a_apo<"
_CB_ADMIN_LIST = "a_list"
_CB_ADMIN_REPORT = "a_rep"
_CB_ADMIN_LINK = "a_lnk"
_CB_ADMIN_CAP = "a_cap"
_CB_ADMIN_PAY = "a_pay"
_CB_ADMIN_BLOCK = "a_blk"
_CB_ADMIN_RELOAD = "a_rld"
_CB_ADMIN_PAY_OWNER = "a_pp<"
_CB_ADMIN_CAP_OWNER = "a_cp<"
_CB_ADMIN_LINK_OWNER = "a_lp<"
_CB_ADMIN_BLOCK_OWNER = "a_bp<"
_CB_ADMIN_OWNER = "a_ow<"
_CB_ADMIN_SEND_CONFIG = "a_cfg<"
_CB_ADMIN_LINK_MSG = "a_lms<"


# Conversation states (per chat) for text-input flows.
class State:
    NONE = "none"
    ADMIN_ADD_NAME = "add_name"
    ADMIN_ADD_CAP = "add_cap"
    USER_RENAME = "user_rename"
    ADMIN_PAY_AMOUNT = "pay_amt"
    ADMIN_PAY_GB = "pay_gb"
    ADMIN_BROADCAST = "bcast"
    ADMIN_CAP_VALUE = "cap_val"
    # multi-step memory:
    # state_value[chat_id] = {"state": ..., "peer": ..., "amount": ...}

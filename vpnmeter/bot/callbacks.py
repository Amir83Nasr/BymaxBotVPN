"""Callback-data prefixes and per-chat conversation states."""

from __future__ import annotations

# Callback prefixes (keep short — 64-byte limit)
# Nav v3 (active user): connect / billing / profiles / support
_CB_BACK = "back"
_CB_CONNECT = "cnx"  # اتصال من
_CB_CONNECT_PEER = "cnx<"  # connection actions for one peer
_CB_BILLING = "bill"  # مصرف و حساب
_CB_PAY_HISTORY = "payh"  # سابقه پرداخت
_CB_SUPPORT = "sup"
_CB_PROFILES = "prfs"
_CB_PROFILE_OPEN = "pro<"
_CB_PROFILE_USAGE = "pru<"
_CB_PROFILE_CONFIG = "prc<"
_CB_PROFILE_RENAME = "prr<"
_CB_PROFILE_QR = "prq<"
_CB_PAY_PREV = "ppv"
_CB_PAY_PREV_2 = "ppv2"
_CB_PAY_PREV_3 = "ppv3"
_CB_ADMIN = "adm"
_CB_ADMIN_ADD = "a_add"
_CB_ADMIN_ADD_PROFILE_OWNER = "a_apo<"
_CB_ADMIN_LIST = "a_list"
_CB_ADMIN_REPORT = "a_rep"
_CB_ADMIN_RELOAD = "a_rld"
_CB_ADMIN_BROADCAST = "a_bcast"
_CB_ADMIN_PAY_OWNER = "a_pp<"
_CB_ADMIN_CAP_OWNER = "a_cp<"
_CB_ADMIN_LINK_OWNER = "a_lp<"
_CB_ADMIN_BLOCK_OWNER = "a_bp<"
_CB_ADMIN_OWNER = "a_ow<"
_CB_ADMIN_SEND_CONFIG = "a_cfg<"
_CB_ADMIN_LIST_PAGE = "a_lp@"
_CB_ADMIN_SEARCH = "a_q"
_CB_ADMIN_BCAST_OK = "a_bc_ok"
_CB_ADMIN_BCAST_NO = "a_bc_no"
_CB_ADMIN_CFG_ONE = "a_c1<"
_CB_ADMIN_TOOLS_LINKS = "a_tlinks"
_CB_JOIN_REQ = "join"
_CB_ADMIN_JOINS = "a_joins"
_CB_ADMIN_JOIN_OK = "a_jok<"
_CB_ADMIN_JOIN_NO = "a_jno<"


# Conversation states (per chat) for text-input flows.
class State:
    NONE = "none"
    ADMIN_ADD_NAME = "add_name"
    ADMIN_ADD_CAP = "add_cap"
    USER_RENAME = "user_rename"
    ADMIN_PAY_AMOUNT = "pay_amt"
    ADMIN_PAY_GB = "pay_gb"
    ADMIN_BROADCAST = "bcast"
    ADMIN_BROADCAST_CONFIRM = "bcast_ok"
    ADMIN_CAP_VALUE = "cap_val"
    ADMIN_LIST_SEARCH = "list_q"
    ADMIN_ADD_PROFILE_LABEL = "add_pro_label"
    USER_JOIN_NAME = "join_name"
    # multi-step memory:
    # state_value[chat_id] = {"state": ..., "peer": ..., "amount": ...}

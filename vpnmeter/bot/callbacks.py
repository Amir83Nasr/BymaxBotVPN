"""Callback-data prefixes and per-chat conversation states."""

from __future__ import annotations

# Callback prefixes (keep short — 64-byte limit)
_CB_BACK = "back"
# User menu: configurations / account
_CB_CONFIGS = "cfgs"  # Configurations section (list of the account's configs)
_CB_CONFIG_SELECT = "cf<"  # select one configuration of the account
_CB_CONFIG_HISTORY = "cfh<"  # usage history of one configuration
_CB_CONFIG_REPORT = "cfr<"  # usage report of one configuration
_CB_CONFIG_REQUEST = "cqr"  # ask an admin for another configuration
_CB_CONNECT = "cnx"  # receive configuration file
_CB_CONNECT_PEER = "cnx<"  # file of a specific configuration
_CB_CONNECT_QR_PEER = "cnq<"  # QR of a specific configuration
_CB_BILLING = "bill"  # account view
_CB_USAGE_HISTORY = "uh"  # history of the selected configuration
_CB_PAY_PREV = "ppv"  # one-step payment confirmation
# Admin menu: join requests / accounts / add account
_CB_ADMIN = "adm"
_CB_ADMIN_ADD = "a_add"
_CB_ADMIN_LIST = "a_list"
_CB_ADMIN_ADD_CONFIG = "acf<"  # add a configuration to an account
_CB_ADMIN_CONFIG = "ac<"  # admin: one configuration detail
_CB_ADMIN_CAP_OWNER = "a_cp<"  # admin: cap of one configuration
_CB_ADMIN_LINK_OWNER = "a_lp<"  # admin: invite link for an account
_CB_ADMIN_LINK_REVOKE = "a_lr<"  # admin: revoke account links
_CB_ADMIN_BLOCK_OWNER = "a_bp<"  # admin: block one configuration
_CB_ADMIN_USAGE_HISTORY = "a_uh<"  # admin: history of one configuration
_CB_ADMIN_OWNER = "a_ow<"  # admin: account detail
_CB_JOIN_REQ = "join"
_CB_ADMIN_JOINS = "a_joins"
_CB_ADMIN_JOIN_OK = "a_jok<"
_CB_ADMIN_JOIN_NO = "a_jno<"
_CB_ADMIN_CONFIG_REQ_OK = "a_cok<"
_CB_ADMIN_CONFIG_REQ_NO = "a_cno<"


# Conversation states (per chat) for text-input flows.
class State:
    NONE = "none"
    ADMIN_ADD_NAME = "add_name"
    ADMIN_ADD_CAP = "add_cap"
    ADMIN_ADD_CONFIG_NAME = "add_cfg_name"
    ADMIN_CAP_VALUE = "cap_val"
    ADMIN_JOIN_NAME = "join_name"
    ADMIN_JOIN_CAP = "join_cap"
    # multi-step memory:
    # state_value[chat_id] = {"state": ..., "peer": ..., "account": ...}

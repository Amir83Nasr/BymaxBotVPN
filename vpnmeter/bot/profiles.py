"""Deliver a user's own WireGuard config and optional QR."""

from __future__ import annotations

import io

from .. import i18n
from ..pivpn import PivpnError
from .callbacks import _CB_CONNECT_QR_PEER


class ProfilesMixin:
    # ── OWNERSHIP GUARD ──────────────────────────────────────
    def _owner_peer(self, user, peer_name: str):
        """Return the Peer if it belongs to the user's account, else None."""
        if not user:
            return None
        peer = self.db.get_peer(peer_name)
        if peer is None or peer.owner_id != user.account_id:
            return None
        return peer

    def _config_action_kb(self, peer_name: str):
        return self.tg.keyboard(
            [
                [
                    self.tg.btn(
                        i18n.t("config_btn_qr"), _CB_CONNECT_QR_PEER + peer_name[:50]
                    ),
                ],
            ]
        )

    # ── CONFIG ───────────────────────────────────────────────
    def _send_profile_config(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(
                chat_id,
                i18n.t("not_authorized", admin=self._admin_contact_label(chat_id)),
            )
            return
        try:
            cfg_text = self.pivpn.read_client_config(peer.name)
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("config_missing") + f"\n{e}")
            return
        sender = self._sender_for(chat_id)
        assert sender is not None  # chat_id came in on this process's transport
        caption = i18n.t(
            "config_caption", account=user.account_id, config=peer.name
        )
        result = sender.send_document(
            chat_id,
            cfg_text.encode("utf-8"),
            filename=f"{peer.name}.conf",
            caption=caption,
            reply_markup=self._config_action_kb(peer.name),
        )
        self._replace_delivery(chat_id, peer.name, "config", result, sender=sender)

    def _send_profile_qr(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(
                chat_id,
                i18n.t("not_authorized", admin=self._admin_contact_label(chat_id)),
            )
            return
        try:
            cfg_text = self.pivpn.read_client_config(peer.name)
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("config_missing") + f"\n{e}")
            return
        sender = self._sender_for(chat_id)
        assert sender is not None
        caption = i18n.t("qr_caption", account=user.account_id, config=peer.name)
        try:
            import segno

            qr = segno.make(cfg_text, error="m")
            buf = io.BytesIO()
            qr.save(buf, kind="png", scale=8, border=2)
            result = sender.send_photo(
                chat_id,
                buf.getvalue(),
                caption=caption,
            )
        except ImportError:
            result = sender.send_message(chat_id, caption)
        self._replace_delivery(chat_id, peer.name, "qr", result, sender=sender)

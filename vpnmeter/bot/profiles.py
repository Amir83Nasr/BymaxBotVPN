"""Per-profile user views (no owner-level billing here)."""

from __future__ import annotations

import io

from .. import i18n, timeutil
from ..pivpn import PivpnError
from .callbacks import (
    _CB_BACK,
    _CB_CONNECT_PEER,
    _CB_PROFILE_OPEN,
    _CB_PROFILE_RENAME,
    _CB_PROFILE_USAGE,
    _CB_PROFILES,
    State,
)


class ProfilesMixin:
    # ── OWNERSHIP GUARD ──────────────────────────────────────
    def _owner_peer(self, user, peer_name: str):
        """Return the Peer if it belongs to this user's owner account, else None."""
        if not user:
            return None
        peer = self.db.get_peer(peer_name)
        if peer is None or peer.owner_id != user.peer_name:
            return None
        return peer

    # ── PROFILE LIST ─────────────────────────────────────────
    def _show_profiles(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        peers = self.db.list_peers_for_owner(user.peer_name)
        if not peers:
            self.tg.send_message(chat_id, i18n.t("profile_no_data"))
            return
        period = timeutil.current_period()
        rows = []
        for p in peers:
            mrow = self.db.get_month(p.name, period)
            total = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
            gb = total / (1024**3)
            label = p.display_name or p.name
            usage = i18n.t(
                "profile_usage_row", used=timeutil.to_fa_digits(f"{gb:.1f}")
            )
            rows.append([self.tg.btn(f"{label} — {usage}", _CB_PROFILE_OPEN + p.name)])
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        self.tg.send_message(
            chat_id, i18n.t("profiles_title"), reply_markup=self.tg.keyboard(rows)
        )

    # ── PROFILE DETAIL ───────────────────────────────────────
    def _show_profile_menu(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        mrow = self.db.get_month(peer.name, period)
        total = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
        cap = mrow.cap_gb if mrow else 0
        name = peer.display_name or peer.name
        lines = [
            i18n.t("profile_menu_title", name=name),
            i18n.t("profile_status_blocked")
            if peer.disabled
            else i18n.t("profile_status_active"),
            "",
            i18n.t("home_usage_title"),
        ]
        used_gb = total / (1024**3)
        used_fa = timeutil.to_fa_digits(f"{used_gb:.1f}")
        if cap > 0:
            lines.append(
                i18n.t(
                    "home_usage_with_cap",
                    used=used_fa,
                    cap=timeutil.to_fa_digits(str(cap)),
                )
            )
        else:
            lines.append(i18n.t("home_usage_no_cap", used=used_fa))
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(
                        i18n.t("profile_connect_btn"), _CB_CONNECT_PEER + peer.name
                    ),
                    self.tg.btn(
                        i18n.t("profile_usage_btn"), _CB_PROFILE_USAGE + peer.name
                    ),
                ],
                [
                    self.tg.btn(
                        i18n.t("profile_rename_btn"), _CB_PROFILE_RENAME + peer.name
                    )
                ],
                [self.tg.btn(i18n.t("back"), _CB_PROFILES)],
            ]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    # ── PROFILE USAGE HISTORY ────────────────────────────────
    def _show_profile_usage(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        months = self.db.list_months(peer.name)
        if not months:
            self.tg.send_message(chat_id, i18n.t("profile_no_data"))
            return
        lines = [
            i18n.t("profile_history_title", name=peer.display_name or peer.name)
        ]
        for m in months[:12]:
            gb = (m.rx_bytes + m.tx_bytes) / (1024**3)
            lines.append(
                f"• {timeutil.period_label_fa(m.period)}: "
                f"{timeutil.to_fa_digits(f'{gb:.1f}')} GB"
            )
        kb = self.tg.keyboard(
            [[self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name)]]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    # ── CONFIG / QR (per-peer) ───────────────────────────────
    def _send_profile_config(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        try:
            cfg_text = self.pivpn.read_client_config(peer.name)
        except PivpnError as e:
            self.tg.send_message(
                chat_id, i18n.t("config_missing") + f"\n{peer.name}: {e}"
            )
            return
        self.tg.send_document(
            chat_id,
            cfg_text.encode("utf-8"),
            filename=f"{peer.name}.conf",
            caption=f"{i18n.t('config_caption')}\n{peer.display_name or peer.name}",
        )
        self._show_connect_peer(chat_id, user, peer.name)

    def _send_profile_qr(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        try:
            import segno

            cfg_text = self.pivpn.read_client_config(peer.name)
            qr = segno.make(cfg_text, error="m")
            buf = io.BytesIO()
            qr.save(buf, kind="png", scale=8, border=2)
            self.tg.send_photo(
                chat_id,
                buf.getvalue(),
                caption=f"QR — {peer.display_name or peer.name}",
            )
        except ImportError:
            self.tg.send_message(chat_id, i18n.t("qr_missing_module"))
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("config_missing") + f"\n{e}")
        self._show_connect_peer(chat_id, user, peer.name)

    # ── RENAME ───────────────────────────────────────────────
    def _begin_profile_rename(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        self._state[chat_id] = {"state": State.USER_RENAME, "peer": peer.name}
        self.tg.send_message(
            chat_id,
            i18n.t("profile_rename_prompt"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

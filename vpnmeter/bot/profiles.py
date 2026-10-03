"""Per-profile user views."""

from __future__ import annotations

from .. import i18n, timeutil
from ..pivpn import PivpnError
from .callbacks import (
    _CB_BACK,
    _CB_PROFILE_CONFIG,
    _CB_PROFILE_INVOICE,
    _CB_PROFILE_OPEN,
    _CB_PROFILE_QR,
    _CB_PROFILE_RENAME,
    _CB_PROFILE_STATUS,
    _CB_PROFILE_USAGE,
    _CB_PROFILES,
    State,
)


class ProfilesMixin:
    # ── PROFILES ──────────────────────────────────────────────
    def _owner_peer(self, user, peer_name: str):
        """Return the Peer if it belongs to this user's owner account, else None."""
        if not user:
            return None
        peer = self.db.get_peer(peer_name)
        if peer is None or peer.owner_id != user.peer_name:
            return None
        return peer

    def _show_profiles(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        peers = self.db.list_peers_for_owner(user.peer_name)
        if not peers:
            self.tg.send_message(chat_id, i18n.t("profile_no_data"))
            return
        rows = [
            [
                self.tg.btn(
                    i18n.t("profile_open", name=p.display_name or p.name),
                    _CB_PROFILE_OPEN + p.name,
                )
            ]
            for p in peers
        ]
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        self.tg.send_message(
            chat_id, i18n.t("profiles_title"), reply_markup=self.tg.keyboard(rows)
        )

    def _show_profile_menu(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        mrow = self.db.get_month(peer.name, period)
        total = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
        lines = [
            i18n.t("profile_actions_title", name=peer.display_name or peer.name),
            i18n.t("status_total", total=timeutil.format_bytes_fa(total)),
            "🟢 فعال" if not peer.disabled else "🔴 مسدود",
        ]
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(
                        i18n.t("profile_status_btn"), _CB_PROFILE_STATUS + peer.name
                    ),
                    self.tg.btn(
                        i18n.t("profile_usage_btn"), _CB_PROFILE_USAGE + peer.name
                    ),
                ],
                [
                    self.tg.btn(
                        i18n.t("profile_invoice_btn"), _CB_PROFILE_INVOICE + peer.name
                    ),
                    self.tg.btn(
                        i18n.t("profile_config_btn"), _CB_PROFILE_CONFIG + peer.name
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

    def _show_profile_status(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        mrow = self.db.get_month(peer.name, period)
        rx = mrow.rx_bytes if mrow else 0
        tx = mrow.tx_bytes if mrow else 0
        cap = mrow.cap_gb if mrow else 0
        lines = [
            i18n.t("status_title"),
            f"📱 پروفایل: `{peer.display_name or peer.name}`",
        ]
        lines.append(i18n.t("status_period", period=timeutil.period_label_fa(period)))
        lines.append(
            i18n.t(
                "status_used",
                rx=timeutil.format_bytes_fa(rx),
                tx=timeutil.format_bytes_fa(tx),
            )
        )
        lines.append(i18n.t("status_total", total=timeutil.format_bytes_fa(rx + tx)))
        if cap > 0:
            rem = max(0, cap - (rx + tx) / (1024**3))
            lines.append(i18n.t("status_cap", cap=f"{cap} گیگ"))
            lines.append(
                i18n.t(
                    "status_remaining", rem=timeutil.to_fa_digits(f"{rem:.2f}") + " گیگ"
                )
            )
        else:
            lines.append(i18n.t("status_cap", cap=i18n.t("status_unlimited")))
        lines.append(
            i18n.t("status_blocked") if peer.disabled else i18n.t("status_active")
        )
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
                ]
            ]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _show_profile_usage(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        months = self.db.list_months(peer.name)
        if not months:
            self.tg.send_message(chat_id, i18n.t("profile_no_data"))
            return
        lines = [f"📈 تاریخچه `{peer.display_name or peer.name}`"]
        for m in months[:12]:
            lines.append(
                f"• {timeutil.period_label_fa(m.period)}: "
                f"{timeutil.format_bytes_fa(m.rx_bytes + m.tx_bytes)}"
            )
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
                ]
            ]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _show_profile_invoice(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        mrow = self.db.get_month(peer.name, period)
        total = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
        gb = (total + 1024**3 - 1) // (1024**3) if total > 0 else 0
        gross = gb * self.cfg.price_per_gb_toman
        orx, otx, _cap = self.db.get_owner_month_total(user.peer_name, period)
        ototal = orx + otx
        share = (total / ototal * 100) if ototal > 0 else 0
        lifetime_due = self._lifetime_due(user.peer_name)
        lines = [
            i18n.t("invoice_title", period=timeutil.period_label_fa(period)),
            f"📱 پروفایل: `{peer.display_name or peer.name}`",
            i18n.t("invoice_used_gb", gb=timeutil.to_fa_digits(str(gb))),
            i18n.t(
                "invoice_unit_price",
                price=timeutil.to_fa_digits(str(self.cfg.price_per_gb_toman)),
            ),
            i18n.t("invoice_total", total=timeutil.to_fa_digits(str(gross))),
            f"📊 سهم از مصرف کل: {timeutil.to_fa_digits(f'{share:.0f}')}٪",
        ]
        lines.append("💡 پرداخت روی کل حساب انجام می‌شود."
            + f" بدهی کل: {timeutil.to_fa_digits(str(lifetime_due))} تومان.")
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
                ]
            ]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _send_profile_config(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        try:
            cfg_text = self.pivpn.read_client_config(peer.name)
        except PivpnError as e:
            self.tg.send_message(
                chat_id, i18n.t("config_missing") + f"\n`{peer.name}`: `{e}`"
            )
            return
        self.tg.send_document(
            chat_id,
            cfg_text.encode("utf-8"),
            filename=f"{peer.name}.conf",
            caption=f"{i18n.t('config_caption')}\n`{peer.display_name or peer.name}`",
        )
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn("QR Code", _CB_PROFILE_QR + peer.name),
                    self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
                ]
            ]
        )
        self.tg.send_message(chat_id, i18n.t("config_qr"), reply_markup=kb)

    def _send_profile_qr(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        try:
            import io

            import segno

            cfg_text = self.pivpn.read_client_config(peer.name)
            qr = segno.make(cfg_text, error="m")
            buf = io.BytesIO()
            qr.save(buf, kind="png", scale=8, border=2)
            self.tg.send_photo(
                chat_id,
                buf.getvalue(),
                caption=f"📱 QR — `{peer.display_name or peer.name}`",
            )
        except ImportError:
            self.tg.send_message(chat_id, "🔴 ماژول QR نصب نیست (segno).")
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("config_missing") + f"\n`{e}`")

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

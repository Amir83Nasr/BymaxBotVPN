"""User views: account home, configurations, per-config delivery and billing."""

from __future__ import annotations

import logging
import os

from .. import i18n, timeutil
from .callbacks import (
    _CB_BACK,
    _CB_BILLING,
    _CB_CONFIG_HISTORY,
    _CB_CONFIG_REPORT,
    _CB_CONFIG_REQUEST,
    _CB_CONFIG_SELECT,
    _CB_CONFIGS,
    _CB_CONNECT_PEER,
    _CB_CONNECT_QR_PEER,
    _CB_PAY_PREV,
)

log = logging.getLogger(__name__)


class UserMixin:
    # ── HOME (main menu) ─────────────────────────────────────
    def _send_home(self, chat_id: int, user) -> None:
        """Active-user home: account summary and the two menu buttons."""
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        text = self._home_summary(user)
        kb = self._user_menu_kb()
        path = getattr(self.cfg, "brand_logo_path", "")
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    self.tg.send_photo(
                        chat_id, f.read(), caption=text, reply_markup=kb
                    )
                return
            except Exception:
                log.warning("event=brand-logo-error fallback=text")
        self.tg.send_message(chat_id, text, reply_markup=kb)

    def _user_menu_rows(self):
        return [
            [
                self.tg.btn(i18n.t("menu_configs"), _CB_CONFIGS),
                self.tg.btn(i18n.t("menu_account"), _CB_BILLING),
            ]
        ]

    def _user_menu_kb(self):
        return self.tg.keyboard(self._user_menu_rows())

    def _home_summary(self, user) -> str:
        """Account-level summary across all of the user's configurations."""
        period = timeutil.current_period()
        account = user.account_id
        rx, tx, cap_gb = self.db.get_owner_month_total(account, period)
        configs = self.db.list_peers_for_owner(account)
        blocked = any(p.disabled for p in configs)
        lines = [i18n.t("home_greeting", name=account)]
        lines.append(
            i18n.t("home_status_blocked") if blocked else i18n.t("home_status_active")
        )

        used_gb = (rx + tx) / (1024**3)
        used_fa = timeutil.to_fa_digits(f"{used_gb:.1f}")
        lines.append("")
        if cap_gb > 0:
            if used_gb >= cap_gb:
                lines.append(i18n.t("home_usage_over"))
            elif used_gb >= cap_gb * 0.9:
                lines.append(i18n.t("home_usage_warn"))
            else:
                lines.append(i18n.t("home_usage_title"))
            lines.append(
                i18n.t(
                    "home_usage_with_cap",
                    used=used_fa,
                    cap=timeutil.to_fa_digits(str(cap_gb)),
                )
            )
            lines.append(timeutil.usage_bar(used_gb / cap_gb))
        else:
            lines.append(i18n.t("home_usage_title"))
            lines.append(i18n.t("home_usage_no_cap", used=used_fa))

        debt = self._owner_debt_breakdown(account)
        lines.append("")
        lines.append(i18n.t("home_debt_title"))
        if debt["due"] > 0:
            lines.append(
                i18n.t("home_debt_amount", amount=timeutil.format_toman_fa(debt["due"]))
            )
        else:
            lines.append(i18n.t("home_account_settled"))
        lines.append("")
        lines.append(
            i18n.t(
                "debt_formula",
                gb=timeutil.to_fa_digits(str(debt["gb"])),
                price=timeutil.format_toman_fa(debt["price"]),
                paid=timeutil.format_toman_fa(debt["paid"]),
            )
        )
        if debt["last"]:
            lines.append("")
            lines.append(i18n.t("home_last_payment"))
            lines.append(
                i18n.t(
                    "home_last_payment_row",
                    date=timeutil.day_label_fa(debt["last"]["recorded_at"]),
                    amount=timeutil.format_toman_fa(debt["last"]["amount_toman"]),
                )
            )
        lines.append("")
        lines.append(i18n.t("configs_count", n=timeutil.to_fa_digits(str(len(configs)))))
        lines.append("")
        lines.append(i18n.t("home_support", handle="@" + self.cfg.telegram_support_handle))
        return "\n".join(lines)

    # ── CONFIGURATIONS (account -> many configurations) ──────
    def _user_configs(self, user):
        return self.db.list_peers_for_owner(user.account_id) if user else []

    def _selected_config(self, user):
        """Selected configuration of the account, falling back to the first."""
        if not user:
            return None
        peer = self.db.get_peer(user.selected_peer)
        if peer is not None and peer.owner_id == user.account_id:
            return peer
        configs = self._user_configs(user)
        if not configs:
            return None
        self.db.set_selected_peer(user.telegram_id, configs[0].name)
        return configs[0]

    def _show_configs(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        configs = self._user_configs(user)
        if not configs:
            self.tg.send_message(
                chat_id, i18n.t("configs_empty"), reply_markup=self._configs_kb()
            )
            return
        selected = self._selected_config(user)
        lines = [
            i18n.t("configs_title", account=user.account_id),
            "",
            i18n.t("configs_count", n=timeutil.to_fa_digits(str(len(configs)))),
        ]
        self.tg.send_message(
            chat_id,
            i18n.with_header("\n".join(lines)),
            reply_markup=self._configs_kb(user, configs, selected),
        )

    def _configs_kb(self, user=None, configs=None, selected=None):
        rows = []
        for peer in configs or []:
            label = f"{'✅ ' if selected and peer.name == selected.name else ''}{peer.display_name}"
            rows.append(
                [self.tg.btn(label, _CB_CONFIG_SELECT + peer.name[:50])]
            )
        if user is not None:
            rows.append(
                [
                    self.tg.btn(
                        i18n.t("config_request_btn"), _CB_CONFIG_REQUEST
                    )
                ]
            )
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        return self.tg.keyboard(rows)

    def _show_config(self, chat_id: int, user, peer_name: str) -> None:
        """Select a configuration and show its own actions and statistics."""
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        peer = self.db.get_peer(peer_name)
        if peer is None or peer.owner_id != user.account_id:
            self.tg.send_message(
                chat_id,
                i18n.t("not_authorized", admin=self._admin_contact_label(chat_id)),
            )
            return
        if user.selected_peer != peer.name:
            self.db.set_selected_peer(user.telegram_id, peer.name)
        rx, tx, cap_gb = self.db.get_peer_month_total(
            peer.name, timeutil.current_period()
        )
        used = timeutil.to_fa_digits(timeutil.format_gb_fa(rx + tx))
        if cap_gb > 0:
            usage = i18n.t(
                "config_usage_cap",
                used=used,
                cap=timeutil.to_fa_digits(str(cap_gb)),
            )
        else:
            usage = i18n.t("config_usage", used=used)
        lines = [
            i18n.t("config_title", name=peer.display_name, account=user.account_id),
            i18n.t("home_status_blocked")
            if peer.disabled
            else i18n.t("home_status_active"),
            "",
            usage,
        ]
        rows = [
            [
                self.tg.btn(
                    i18n.t("config_btn_file"), _CB_CONNECT_PEER + peer.name[:50]
                ),
                self.tg.btn(
                    i18n.t("config_btn_qr"), _CB_CONNECT_QR_PEER + peer.name[:50]
                ),
            ],
            [
                self.tg.btn(
                    i18n.t("config_btn_history"), _CB_CONFIG_HISTORY + peer.name[:50]
                ),
                self.tg.btn(
                    i18n.t("config_btn_report"), _CB_CONFIG_REPORT + peer.name[:50]
                ),
            ],
            [self.tg.btn(i18n.t("back"), _CB_CONFIGS)],
        ]
        self.tg.send_message(
            chat_id,
            i18n.with_header("\n".join(lines)),
            reply_markup=self.tg.keyboard(rows),
        )

    def _show_connect(self, chat_id: int, user) -> None:
        """The /config command opens the account's Configurations section."""
        self._show_configs(chat_id, user)

    # ── BILLING (one configuration at a time) ────────────────
    def _billing_lines(self, peer_name: str, *, title: str) -> list[str]:
        return [
            title,
            "",
            i18n.t("billing_title"),
            *self._account_report(peer_name, include_due=False),
        ]

    def _show_billing(self, chat_id: int, user, peer_name: str | None = None) -> None:
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        peer = self.db.get_peer(peer_name) if peer_name else self._selected_config(user)
        if peer is None or peer.owner_id != user.account_id:
            self.tg.send_message(chat_id, i18n.t("config_missing"))
            return
        if user.selected_peer != peer.name:
            self.db.set_selected_peer(user.telegram_id, peer.name)
        debt = self._debt_breakdown(peer.name)
        if debt["due"] > 0:
            due_line = i18n.t(
                "billing_current_due", amount=timeutil.format_toman_fa(debt["due"])
            )
        else:
            due_line = i18n.t("billing_settled")
        lines = [
            i18n.t("billing_account_name", name=user.account_id),
            f"⚙️ {peer.display_name}",
            due_line,
            "",
            i18n.t("billing_title"),
            *self._account_report(peer.name, include_due=False),
        ]
        rows = []
        if debt["due"] > 0:
            rows.append([self.tg.btn(i18n.t("billing_pay_btn"), _CB_PAY_PREV)])
        rows.append([self.tg.btn(i18n.t("menu_configs"), _CB_CONFIGS)])
        self.tg.send_message(
            chat_id, i18n.with_header("\n".join(lines)), reply_markup=self.tg.keyboard(rows)
        )

    def _show_config_report(self, chat_id: int, user, peer_name: str) -> None:
        """Individual usage report of one configuration."""
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        peer = self.db.get_peer(peer_name)
        if peer is None or peer.owner_id != user.account_id:
            self.tg.send_message(
                chat_id,
                i18n.t("not_authorized", admin=self._admin_contact_label(chat_id)),
            )
            return
        lines = self._billing_lines(
            peer.name,
            title=i18n.t("config_report_title", name=peer.display_name),
        )
        rows = [[self.tg.btn(i18n.t("back"), _CB_CONFIG_SELECT + peer.name[:50])]]
        self.tg.send_message(
            chat_id,
            i18n.with_header("\n".join(lines)),
            reply_markup=self.tg.keyboard(rows),
        )

    def _show_usage_history(self, chat_id: int, user, peer_name: str | None = None) -> None:
        """Monthly usage history of one configuration (selected by default)."""
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        peer = self.db.get_peer(peer_name) if peer_name else self._selected_config(user)
        if peer is None or peer.owner_id != user.account_id:
            self.tg.send_message(
                chat_id,
                i18n.t("not_authorized", admin=self._admin_contact_label(chat_id)),
            )
            return
        lines = [
            i18n.t("config_history_title", name=peer.display_name),
            "",
            *self._usage_history_lines(peer.name),
        ]
        rows = [[self.tg.btn(i18n.t("back"), _CB_CONFIG_SELECT + peer.name[:50])]]
        self.tg.send_message(
            chat_id,
            i18n.with_header("\n".join(lines)),
            reply_markup=self.tg.keyboard(rows),
        )

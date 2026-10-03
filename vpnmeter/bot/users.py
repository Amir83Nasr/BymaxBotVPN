"""User views: status, config, QR, usage history, invoice."""

from __future__ import annotations

import io

from .. import i18n, timeutil
from ..pivpn import PivpnError
from .callbacks import (
    _CB_BACK,
    _CB_PAY_PREV,
    _CB_PROFILES,
    _CB_QR,
)


class UserMixin:
    # ── USER / VIEWS ──────────────────────────────────────────
    def _show_status(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        used_rx, used_tx, cap_gb = self.db.get_owner_month_total(user.peer_name, period)
        total = used_rx + used_tx
        due = self._lifetime_due(user.peer_name)
        paid = self.db.total_paid_owner_all(user.peer_name)
        peers = self.db.list_peers_for_owner(user.peer_name)
        blocked = any(peer.disabled for peer in peers)
        lines = [i18n.t("status_title"), f"👤 حساب: `{user.peer_name}`"]
        lines.append(
            "📱 پروفایل‌ها: "
            + ("، ".join(f"`{p.display_name or p.name}`" for p in peers) if peers else "—")
        )
        if len(peers) > 1:
            for p in peers:
                mrow = self.db.get_month(p.name, period)
                ptotal = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
                lines.append(
                    i18n.t(
                        "status_per_profile",
                        label=p.display_name or p.name,
                        total=timeutil.format_bytes_fa(ptotal),
                    )
                )
        lines.append(i18n.t("status_period", period=timeutil.period_label_fa(period)))
        lines.append(
            i18n.t(
                "status_used",
                rx=timeutil.format_bytes_fa(used_rx),
                tx=timeutil.format_bytes_fa(used_tx),
            )
        )
        lines.append(i18n.t("status_total", total=timeutil.format_bytes_fa(total)))
        if cap_gb > 0:
            rem = max(0, cap_gb - total / (1024**3))
            lines.append(i18n.t("status_cap", cap=f"{cap_gb} گیگ"))
            lines.append(
                i18n.t(
                    "status_remaining", rem=timeutil.to_fa_digits(f"{rem:.2f}") + " گیگ"
                )
            )
        else:
            lines.append(i18n.t("status_cap", cap=i18n.t("status_unlimited")))
        lines.append(i18n.t("status_due", due=timeutil.to_fa_digits(str(due))))
        lines.append(i18n.t("status_paid", paid=timeutil.to_fa_digits(str(paid))))
        lines.append(i18n.t("status_blocked") if blocked else i18n.t("status_active"))
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES),
                    self.tg.btn(i18n.t("back"), _CB_BACK),
                ]
            ]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _send_config(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        sent = 0
        for peer in self.db.list_peers_for_owner(user.peer_name):
            try:
                cfg_text = self.pivpn.read_client_config(peer.name)
            except PivpnError as e:
                self.tg.send_message(
                    chat_id, i18n.t("config_missing") + f"\n`{peer.name}`: `{e}`"
                )
                continue
            self.tg.send_document(
                chat_id,
                cfg_text.encode("utf-8"),
                filename=f"{peer.name}.conf",
                caption=f"{i18n.t('config_caption')}\n`{peer.display_name or peer.name}`",
            )
            sent += 1
        if sent == 0:
            return
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn("QR Code", _CB_QR),
                    self.tg.btn(i18n.t("back"), _CB_BACK),
                ]
            ]
        )
        self.tg.send_message(chat_id, i18n.t("config_qr"), reply_markup=kb)

    def _send_qr(self, chat_id: int, user) -> None:
        if not user:
            return
        try:
            import segno

            for peer in self.db.list_peers_for_owner(user.peer_name):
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

    def _show_usage_history(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        months = self.db.list_owner_months(user.peer_name)
        if not months:
            self.tg.send_message(chat_id, "🔴 هنوز داده‌ای ثبت نشده است.")
            return
        price = self.cfg.price_per_gb_toman
        lines = [f"📈 تاریخچه مصرف `{user.peer_name}`"]
        for period, rx, tx, _cap in months[:12]:
            total = rx + tx
            gb = (total + 1024**3 - 1) // (1024**3) if total > 0 else 0
            gross = gb * price
            paid = self.db.total_paid_owner(user.peer_name, period)
            due = max(0, gross - paid)
            lines.append(
                f"• {timeutil.period_label_fa(period)}: "
                f"{timeutil.format_bytes_fa(total)} — "
                f"{timeutil.to_fa_digits(str(gross))} تومان"
                + (
                    f" (بدهی: {timeutil.to_fa_digits(str(due))})"
                    if due > 0
                    else " (تسویه ✅)"
                )
            )
        peers = self.db.list_peers_for_owner(user.peer_name)
        rows = [[self.tg.btn(i18n.t("back"), _CB_BACK)]]
        if len(peers) > 1:
            rows.insert(0, [self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES)])
        kb = self.tg.keyboard(rows)
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _show_invoice(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        rx, tx, _cap = self.db.get_owner_month_total(user.peer_name, period)
        total = rx + tx
        gb = (total + 1024**3 - 1) // (1024**3) if total > 0 else 0
        gross = gb * self.cfg.price_per_gb_toman
        month_paid = self.db.total_paid_owner(user.peer_name, period)
        month_due = max(0, gross - month_paid)
        lifetime_due = self._lifetime_due(user.peer_name)
        lifetime_paid = self.db.total_paid_owner_all(user.peer_name)
        all_rx, all_tx = self.db.owner_lifetime_usage(user.peer_name)
        lines = [i18n.t("invoice_title", period=timeutil.period_label_fa(period))]
        lines.append(i18n.t("invoice_month_section"))
        lines.append(i18n.t("invoice_used_gb", gb=timeutil.to_fa_digits(str(gb))))
        lines.append(
            i18n.t(
                "invoice_unit_price",
                price=timeutil.to_fa_digits(str(self.cfg.price_per_gb_toman)),
            )
        )
        lines.append(i18n.t("invoice_total", total=timeutil.to_fa_digits(str(gross))))
        lines.append(
            i18n.t(
                "invoice_month_paid", paid=timeutil.to_fa_digits(str(month_paid))
            )
        )
        lines.append(
            i18n.t("invoice_month_due", due=timeutil.to_fa_digits(str(month_due)))
        )
        lines.append(i18n.t("invoice_lifetime_section"))
        lines.append(
            "📚 مجموع مصرف کل: " + timeutil.format_bytes_fa(all_rx + all_tx)
        )
        lines.append(
            i18n.t("invoice_paid", paid=timeutil.to_fa_digits(str(lifetime_paid)))
        )
        if lifetime_due == 0:
            lines.append(i18n.t("invoice_settled"))
        else:
            lines.append(
                i18n.t("invoice_due", due=timeutil.to_fa_digits(str(lifetime_due)))
            )
        payments = self.db.list_owner_payments(user.peer_name)
        lines.append(i18n.t("invoice_payments_title"))
        if payments:
            for pay in payments[:10]:
                lines.append(
                    i18n.t(
                        "invoice_payment_row",
                        amount=timeutil.to_fa_digits(str(pay["amount_toman"])),
                        gb=timeutil.to_fa_digits(str(pay["gb_paid"])),
                        date=timeutil.period_label_fa(pay["period"]),
                    )
                )
            if len(payments) > 10:
                lines.append(f"… و {timeutil.to_fa_digits(str(len(payments) - 10))} پرداخت دیگر")
        else:
            lines.append(i18n.t("invoice_no_payments"))
        rows = [[self.tg.btn(i18n.t("back"), _CB_BACK)]]
        if lifetime_due > 0:
            rows.insert(0, [self.tg.btn(i18n.t("pay_confirm_btn1"), _CB_PAY_PREV)])
        kb = self.tg.keyboard(rows)
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

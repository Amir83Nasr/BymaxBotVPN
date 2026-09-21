"""Telegram bot facade: one Bot class composed from focused mixins."""

from __future__ import annotations

from .admin import AdminMixin
from .callbacks import State
from .core import CoreMixin
from .flows import FlowsMixin
from .helpers import HelpersMixin
from .payments import PaymentsMixin
from .profiles import ProfilesMixin
from .users import UserMixin

__all__ = ["Bot", "State"]


class Bot(
    CoreMixin,
    UserMixin,
    ProfilesMixin,
    PaymentsMixin,
    AdminMixin,
    FlowsMixin,
    HelpersMixin,
):
    """One process: polling loop + metering thread; Telegram UI over WireGuard peers."""

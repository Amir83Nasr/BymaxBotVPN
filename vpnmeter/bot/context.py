"""Per-update navigation context for in-place menu rendering."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ScreenCtx:
    """State for one update: which message to edit and what to toast.

    Callback contexts ack/toast; command contexts only reuse the chat's last
    screen. A plain ``None`` context (direct calls, flows, forced refreshes)
    always sends a fresh message. Contexts are never shared between updates.
    """

    chat_id: int
    message_id: int | None
    callback_id: str
    tg: Any
    toast_parts: list[str] = field(default_factory=list)
    last_text: str | None = None
    is_callback: bool = True

    @property
    def can_edit(self) -> bool:
        return self.message_id is not None

    def toast(self, text: str) -> None:
        if text:
            self.toast_parts.append(text)

    def ack_text(self) -> str:
        # answerCallbackQuery has a 200-character limit on `text`.
        return "\n".join(self.toast_parts)[:200]

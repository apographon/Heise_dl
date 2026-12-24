from __future__ import annotations

import logging
from typing import Any

from .base import Notifier


class LogNotifier(Notifier):
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger

    def send(self, payload: dict[str, Any]) -> bool:
        self.logger.info(
            "Notify[log] %s: %s",
            payload.get("title", "Heise Download"),
            payload.get("message", ""),
        )
        return True

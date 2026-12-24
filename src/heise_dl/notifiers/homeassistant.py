from __future__ import annotations

import logging

from .webhook import WebhookNotifier


class HomeAssistantNotifier(WebhookNotifier):
    def __init__(self, webhook_url: str, timeout: int, logger: logging.Logger) -> None:
        super().__init__(webhook_url, timeout, logger, label="homeassistant")

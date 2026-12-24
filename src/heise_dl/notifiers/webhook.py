from __future__ import annotations

import logging
from typing import Any

import requests

from .base import Notifier


class WebhookNotifier(Notifier):
    def __init__(self, url: str, timeout: int, logger: logging.Logger, label: str = "webhook") -> None:
        self.url = url
        self.timeout = timeout
        self.logger = logger
        self.label = label

    def send(self, payload: dict[str, Any]) -> bool:
        if not self.url:
            self.logger.info("Notify[%s] ohne URL, übersprungen.", self.label)
            return True
        try:
            response = requests.post(self.url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            self.logger.info("Notify[%s] gesendet.", self.label)
            return True
        except requests.RequestException as exc:
            self.logger.error("Notify[%s] fehlgeschlagen: %s", self.label, exc)
            return False

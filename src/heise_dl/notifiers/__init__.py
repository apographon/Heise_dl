from __future__ import annotations

import logging
from typing import Any

from .base import Notifier, NotifyError
from .homeassistant import HomeAssistantNotifier
from .log import LogNotifier
from .smtp import SmtpNotifier
from .webhook import WebhookNotifier


def create_notifiers(
    backends: list[str],
    options: dict[str, Any],
    secrets: dict[str, str],
    timeout: int,
    logger: logging.Logger,
) -> list[Notifier]:
    notifiers: list[Notifier] = []
    for backend in backends:
        name = backend.strip().lower()
        cfg = options.get(name, {}) if isinstance(options.get(name, {}), dict) else {}
        if name == "log":
            notifiers.append(LogNotifier(logger))
        elif name == "homeassistant":
            url = secrets.get("HA_WEBHOOK_URL") or str(cfg.get("webhook_url", ""))
            notifiers.append(HomeAssistantNotifier(url, timeout, logger))
        elif name == "webhook":
            url = secrets.get("NOTIFY_WEBHOOK_URL") or str(cfg.get("url", ""))
            notifiers.append(WebhookNotifier(url, timeout, logger))
        elif name == "smtp":
            notifiers.append(
                SmtpNotifier(
                    host=str(cfg.get("host", "")),
                    port=int(cfg.get("port", 587)),
                    username=str(cfg.get("username") or secrets.get("SMTP_USERNAME", "")),
                    password=str(secrets.get("SMTP_PASSWORD") or ""),
                    mail_from=str(cfg.get("mail_from", "")),
                    mail_to=str(cfg.get("mail_to", "")),
                    use_tls=bool(cfg.get("tls", True)),
                    logger=logger,
                )
            )
        else:
            raise NotifyError(
                f"Unbekanntes Notify-Modul '{backend}'. "
                "Verfügbar: homeassistant, webhook, smtp, log."
            )
    if not notifiers:
        notifiers.append(LogNotifier(logger))
    return notifiers


def send_all(notifiers: list[Notifier], payload: dict[str, Any]) -> bool:
    results = [notifier.send(payload) for notifier in notifiers]
    return all(results)


__all__ = ["Notifier", "NotifyError", "create_notifiers", "send_all"]

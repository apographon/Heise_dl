from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Any

from .base import Notifier


class SmtpNotifier(Notifier):
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        mail_from: str,
        mail_to: str,
        use_tls: bool,
        logger: logging.Logger,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.mail_from = mail_from
        self.mail_to = mail_to
        self.use_tls = use_tls
        self.logger = logger

    def send(self, payload: dict[str, Any]) -> bool:
        if not self.host or not self.mail_to:
            self.logger.error("Notify[smtp] braucht host und mail_to.")
            return False
        message = EmailMessage()
        message["Subject"] = str(payload.get("title") or "Heise Download")
        message["From"] = self.mail_from
        message["To"] = self.mail_to
        message.set_content(str(payload.get("message") or ""))
        try:
            with smtplib.SMTP(self.host, self.port, timeout=30) as smtp:
                if self.use_tls:
                    smtp.starttls()
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(message)
            self.logger.info("Notify[smtp] gesendet.")
            return True
        except (OSError, smtplib.SMTPException) as exc:
            self.logger.error("Notify[smtp] fehlgeschlagen: %s", exc)
            return False

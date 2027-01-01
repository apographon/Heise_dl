from __future__ import annotations

import logging
import signal
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import requests
import urllib3.util.connection as urllib3_connection


LOGIN_PAGE = "https://www.heise.de/sso/login?forward=%2Fselect"
LOGIN_JS = "https://www.heise.de/sso/login/login/js"
LOGIN_NOJS = "https://www.heise.de/sso/login/login/nojs"
LOGIN_URLS = "https://www.heise.de/sso/login/urls"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class LoginError(RuntimeError):
    pass


@contextmanager
def hard_timeout(seconds: int) -> Iterator[None]:
    if seconds <= 0:
        yield
        return

    def _raise(_signum: int, _frame: object) -> None:
        raise TimeoutError(f"Harte Zeitüberschreitung nach {seconds}s")

    previous = signal.signal(signal.SIGALRM, _raise)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def build_session() -> requests.Session:
    urllib3_connection.allowed_gai_family = lambda: socket.AF_INET
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
            "Connection": "close",
        }
    )
    return session


def _post_login(
    session: requests.Session,
    url: str,
    username: str,
    password: str,
    timeout: int,
) -> dict[str, Any]:
    response = session.post(
        url,
        data={
            "username": username,
            "password": password,
            "forward": "/select",
            "ajax": "1",
        },
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": "https://www.heise.de",
            "Referer": LOGIN_PAGE,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise LoginError("Heise-Login lieferte keine JSON-Antwort.") from exc
    if not isinstance(payload, dict):
        raise LoginError("Heise-Login lieferte ein unerwartetes Format.")
    return payload


def _perform_remote_logins(
    session: requests.Session,
    remote_login_urls: Any,
    timeout: int,
    logger: logging.Logger,
) -> None:
    if not remote_login_urls:
        return
    if not isinstance(remote_login_urls, list):
        raise LoginError("Heise-Login lieferte ungültige Remote-Login-Daten.")
    for item in remote_login_urls:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        data = item.get("data") or {}
        if not url:
            continue
        logger.debug("SSO-Remote-Login: %s", url)
        response = session.post(url, data=data, timeout=timeout)
        response.raise_for_status()


def login(
    session: requests.Session,
    username: str,
    password: str,
    timeout: int,
    logger: logging.Logger,
) -> None:
    if not username or not password:
        raise LoginError("HEISE_USERNAME oder HEISE_PASSWORD fehlt in secrets/heise.env.")

    session.get(LOGIN_PAGE, timeout=timeout)
    payload: dict[str, Any] | None = None
    last_error: Exception | None = None
    for url in (LOGIN_JS, LOGIN_NOJS):
        try:
            payload = _post_login(session, url, username, password, timeout)
            break
        except (requests.RequestException, LoginError) as exc:
            last_error = exc
            logger.debug("Login über %s fehlgeschlagen: %s", url, exc)

    if payload is None:
        raise LoginError(f"Heise-Login fehlgeschlagen: {last_error}")
    if payload.get("error"):
        raise LoginError(f"Heise-Login abgelehnt: {payload['error']}")

    _perform_remote_logins(session, payload.get("remote_login_urls"), timeout, logger)

    status = session.get(LOGIN_URLS, timeout=timeout)
    status.raise_for_status()
    try:
        info = status.json()
    except ValueError as exc:
        raise LoginError("Login-Status konnte nicht gelesen werden.") from exc
    if not info.get("logged_in") and not info.get("sso_logged_in"):
        raise LoginError("Heise-Login wurde nicht bestätigt. Bitte Zugangsdaten prüfen.")
    logger.info("Bei heise.de angemeldet.")

from __future__ import annotations

import logging
import re
import time
from urllib.parse import urlparse

import requests

from .archive import Issue
from .catalog import Catalog
from .config import Settings
from .http import HttpError, curl_get
from .storage import is_valid_pdf_bytes, issue_relpath
from .stores.local import LocalStore


WAIT_RE = re.compile(r"wait_sec=(\d+)")


class DownloadError(RuntimeError):
    pass


def _looks_like_login(url: str) -> bool:
    path = urlparse(url).path.lower()
    return "/sso/login" in path or path.endswith("/login")


def fetch_pdf(
    session: requests.Session,
    issue: Issue,
    settings: Settings,
    logger: logging.Logger,
) -> bytes:
    wait_cycles = 0
    while wait_cycles <= settings.max_wait_cycles:
        response = curl_get(
            session,
            issue.download_url,
            settings.request_timeout_sec,
            max_time_sec=settings.request_timeout_sec + 90,
        )
        wait_match = WAIT_RE.search(response.url) or WAIT_RE.search(
            response.headers.get("location", "")
        )
        if wait_match:
            wait_cycles += 1
            wait_seconds = int(wait_match.group(1)) + 10
            logger.info(
                "[%s] Serverpause %s Sekunden (%s/%s)",
                issue.title,
                wait_seconds,
                wait_cycles,
                settings.max_wait_cycles,
            )
            time.sleep(wait_seconds)
            continue

        if response.status_code in {401, 403}:
            raise DownloadError(
                f"Keine Berechtigung für {issue.title} (HTTP {response.status_code})."
            )
        if response.status_code >= 400:
            raise DownloadError(
                f"{issue.title} fehlgeschlagen (HTTP {response.status_code})."
            )

        if _looks_like_login(response.url):
            raise DownloadError(f"Download von {issue.title} leitete zur Anmeldung um.")

        content = response.content
        if is_valid_pdf_bytes(content, settings.min_pdf_bytes):
            return content

        snippet = content[:80].decode("utf-8", errors="replace").replace("\n", " ")
        raise DownloadError(
            f"{issue.title} ist kein gültiges PDF ({len(content)} Bytes): {snippet}"
        )

    raise DownloadError(f"Zu viele Serverpausen bei {issue.title}.")


def download_issue(
    session: requests.Session,
    issue: Issue,
    settings: Settings,
    cache: LocalStore,
    catalog: Catalog,
    logger: logging.Logger,
) -> str:
    relpath = issue_relpath(issue)
    target = cache.describe(relpath)
    if not catalog.needs_download(issue, cache, settings.min_pdf_bytes):
        logger.info("[SKIP] %s", target)
        return "skipped"

    last_error: Exception | None = None
    for attempt in range(1, settings.max_tries + 1):
        try:
            logger.info("[GET] %s Versuch %s/%s", issue.title, attempt, settings.max_tries)
            content = fetch_pdf(session, issue, settings, logger)
            cache.write_pdf(relpath, content)
            if not cache.exists_valid_pdf(relpath, settings.min_pdf_bytes):
                raise DownloadError(f"Gespeicherte Datei für {issue.title} ist ungültig.")
            catalog.mark_downloaded(issue, len(content))
            logger.info("[OK] %s (%s MB)", target, len(content) // 1024 // 1024)
            return "downloaded"
        except (requests.RequestException, DownloadError, HttpError, OSError, TimeoutError) as exc:
            last_error = exc
            if isinstance(exc, DownloadError) and (
                "Keine Berechtigung" in str(exc) or "HTTP 500" in str(exc)
            ):
                break
            logger.warning("[RETRY] %s: %s", issue.title, exc)
            if attempt < settings.max_tries:
                time.sleep(max(settings.pause_between_downloads_sec, 5) * attempt)

    raise DownloadError(f"{issue.title} fehlgeschlagen: {last_error}")

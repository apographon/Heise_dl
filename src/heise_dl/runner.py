from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Iterable

import requests

from .archive import Issue, assign_filenames, parse_issues, parse_years
from .catalog import Catalog
from .config import Magazine, Settings
from .download import DownloadError, download_issue
from .login import LoginError, build_session, login
from .notify import write_last_run
from .notifiers import NotifyError, create_notifiers, send_all
from .storage import issue_relpath
from .stores import StoreError, create_store
from .stores.local import LocalStore
from .transfer import TransferError, store_pending


ARCHIVE_URL = "https://www.heise.de/select/{slug}/archiv"
YEAR_URL = "https://www.heise.de/select/{slug}/archiv/{year}"


def setup_logger(log_dir, verbose: bool) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("heise_dl")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    logger.addHandler(stream)

    file_handler = logging.FileHandler(log_dir / "heise_dl.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    return logger


def _get_html(session: requests.Session, url: str, timeout: int) -> str:
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    return response.text


def list_issues(
    session: requests.Session,
    magazine: Magazine,
    settings: Settings,
    logger: logging.Logger,
    year: int | None = None,
) -> list[Issue]:
    overview = _get_html(
        session,
        ARCHIVE_URL.format(slug=magazine.slug),
        settings.request_timeout_sec,
    )
    years = parse_years(overview, magazine)
    if year is not None:
        years = [item for item in years if item == year]
        if not years:
            years = [year]
    else:
        years = [item for item in years if item >= magazine.start_year]

    issues: list[Issue] = []
    for item_year in years:
        page = _get_html(
            session,
            YEAR_URL.format(slug=magazine.slug, year=item_year),
            settings.request_timeout_sec,
        )
        year_issues = parse_issues(page, magazine, item_year)
        logger.info("%s %s: %s Hefte gefunden", magazine.name, item_year, len(year_issues))
        issues.extend(year_issues)
    issues = assign_filenames(issues)
    issues.sort(key=lambda item: (item.year, item.issue, item.archive_slug))
    return issues


def _select_magazines(settings: Settings, slugs: Iterable[str] | None) -> tuple[Magazine, ...]:
    if not slugs:
        return settings.magazines
    wanted = {slug.lower() for slug in slugs}
    selected = tuple(
        item
        for item in settings.magazines
        if item.slug in wanted or any(alias in wanted for alias in item.aliases)
    )
    missing = wanted - {slug for item in selected for slug in item.slugs}
    if missing:
        raise ValueError(f"Unbekannte Zeitschrift: {', '.join(sorted(missing))}")
    return selected


def _build_message(
    downloaded: list[str],
    stored: list[str],
    skipped: int,
    failed: list[str],
) -> tuple[str, str, str]:
    if failed:
        title = "Heise Download mit Fehlern"
        status = "error"
    elif downloaded or stored:
        title = "Heise Download erfolgreich"
        status = "success"
    else:
        title = "Heise Download: nichts Neues"
        status = "success"

    parts = [
        f"{len(downloaded)} neu geladen",
        f"{len(stored)} abgelegt",
        f"{skipped} übersprungen",
        f"{len(failed)} fehlgeschlagen",
    ]
    message = ", ".join(parts) + "."
    if downloaded:
        preview = ", ".join(downloaded[:8])
        extra = "" if len(downloaded) <= 8 else f" und {len(downloaded) - 8} weitere"
        message += f" Neu: {preview}{extra}."
    if failed:
        preview = "; ".join(failed[:5])
        extra = "" if len(failed) <= 5 else f" und {len(failed) - 5} weitere"
        message += f" Fehler: {preview}{extra}."
    return status, title, message


def run(
    settings: Settings,
    *,
    year: int | None = None,
    magazines: Iterable[str] | None = None,
    dry_run: bool = False,
    download_only: bool = False,
    store_only: bool = False,
    verbose: bool = False,
) -> int:
    if download_only and store_only:
        raise ValueError("--download-only und --store-only schließen sich aus.")

    logger = setup_logger(settings.log_dir, verbose)
    started = datetime.now(timezone.utc).isoformat()
    selected = _select_magazines(settings, magazines)
    session = build_session()
    notifiers = create_notifiers(
        list(settings.notify_backends),
        settings.notify_options,
        settings.secrets,
        settings.request_timeout_sec,
        logger,
    )
    cache = LocalStore(settings.download_root)
    catalog = Catalog(settings.state_dir / "catalog.json")

    downloaded: list[str] = []
    stored: list[str] = []
    failed: list[str] = []
    skipped = 0
    store = None

    try:
        logger.info("Ablage-Modul: %s", settings.storage_backend)
        logger.info("Notify-Module: %s", ", ".join(settings.notify_backends))
        logger.info("Katalog: %s", catalog.path)

        do_download = not store_only
        do_store = not download_only

        if dry_run:
            logger.info("Probelauf ohne Anmeldung und ohne PDF-Download.")
        elif do_download:
            login(
                session,
                settings.username,
                settings.password,
                settings.request_timeout_sec,
                logger,
            )

        if do_download:
            for magazine in selected:
                issues = list_issues(session, magazine, settings, logger, year=year)
                if dry_run:
                    for issue in issues:
                        logger.info(
                            "[DRY] %s -> %s",
                            issue.title,
                            cache.describe(issue_relpath(issue)),
                        )
                    continue

                for issue in issues:
                    if not catalog.needs_download(issue, cache, settings.min_pdf_bytes):
                        skipped += 1
                        logger.info("[SKIP] %s", cache.describe(issue_relpath(issue)))
                        continue
                    try:
                        result = download_issue(
                            session, issue, settings, cache, catalog, logger
                        )
                        if result == "downloaded":
                            downloaded.append(issue.title)
                        else:
                            skipped += 1
                        time.sleep(settings.pause_between_downloads_sec)
                    except (DownloadError, requests.RequestException, OSError) as exc:
                        failed.append(f"{issue.title}: {exc}")
                        logger.error("%s", failed[-1])

        if dry_run:
            logger.info("Probelauf beendet.")
            return 0

        if do_store:
            store = create_store(
                settings.storage_backend,
                settings.storage_options,
                settings.secrets,
                settings.download_root,
            )
            stored, store_failed, store_skipped = store_pending(
                settings, cache, store, catalog, logger
            )
            failed.extend(store_failed)
            skipped += store_skipped

        status, title, message = _build_message(downloaded, stored, skipped, failed)
        payload = {
            "status": status,
            "title": title,
            "message": message,
            "downloaded": downloaded,
            "stored": stored,
            "skipped": skipped,
            "failed": failed,
            "started_at": started,
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
        write_last_run(settings.state_dir, payload)
        notify_ok = send_all(notifiers, payload)
        if failed:
            return 1
        if not notify_ok:
            return 1
        return 0

    except (LoginError, ValueError, StoreError, NotifyError, TransferError, requests.RequestException) as exc:
        logger.error("%s", exc)
        payload = {
            "status": "error",
            "title": "Heise Download fehlgeschlagen",
            "message": str(exc),
            "downloaded": downloaded,
            "stored": stored,
            "skipped": skipped,
            "failed": failed + [str(exc)],
            "started_at": started,
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
        write_last_run(settings.state_dir, payload)
        send_all(notifiers, payload)
        return 1
    finally:
        cache.close()
        if store is not None:
            store.close()

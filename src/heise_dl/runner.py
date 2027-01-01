from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import requests

from .archive import Issue, assign_filenames, parse_issues, parse_years
from .catalog import Catalog, issue_key
from .config import Magazine, Settings
from .download import DownloadError, download_issue
from .http import HttpError, curl_get_html
from .login import LoginError, build_session, login
from .notify import write_last_run
from .notifiers import NotifyError, create_notifiers, send_all
from .overview import AccessCache, page_is_downloadable, parse_year_notices
from .purchases import list_purchased_issues
from .storage import issue_relpath
from .stores import StoreError, create_store
from .stores.local import LocalStore
from .transfer import TransferError, store_pending


ARCHIVE_URL = "https://www.heise.de/select/{slug}/archiv"
YEAR_URL = "https://www.heise.de/select/{slug}/archiv/{year}"
RUN_LOG_KEEP = 10
RUN_LOG_GLOB = "heise_dl-*.log"


def prune_run_logs(log_dir, keep: int = RUN_LOG_KEEP) -> list:
    log_dir = Path(log_dir)
    logs = sorted(path for path in log_dir.glob(RUN_LOG_GLOB) if path.is_file())
    removed = []
    extra = logs[:-keep] if keep > 0 and len(logs) > keep else []
    for path in extra:
        path.unlink(missing_ok=True)
        removed.append(path)
    return removed


def setup_logger(log_dir, verbose: bool) -> logging.Logger:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("heise_dl")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    for handler in list(logger.handlers):
        handler.close()
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    logger.addHandler(stream)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    log_path = log_dir / f"heise_dl-{stamp}.log"
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    prune_run_logs(log_dir)
    logger.info("Lauf-Log: %s", log_path)
    return logger


def _get_html(session: requests.Session, url: str, timeout: int) -> str:
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            return curl_get_html(session, url, timeout)
        except (HttpError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < 3:
                time.sleep(5 * attempt)
    raise HttpError(f"{url} fehlgeschlagen: {last_error}")


def list_issues(
    session: requests.Session,
    magazine: Magazine,
    settings: Settings,
    logger: logging.Logger,
    year: int | None = None,
) -> tuple[list[Issue], set[tuple[str, int, int]]]:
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
    blocked: set[tuple[str, int, int]] = set()
    for item_year in years:
        page = _get_html(
            session,
            YEAR_URL.format(slug=magazine.slug, year=item_year),
            settings.request_timeout_sec,
        )
        year_issues = parse_issues(page, magazine, item_year)
        blocked.update(parse_year_notices(page, magazine, item_year))
        logger.info("%s %s: %s Hefte gefunden", magazine.name, item_year, len(year_issues))
        issues.extend(year_issues)
    issues = assign_filenames(issues)
    issues.sort(key=lambda item: (item.year, item.issue, item.archive_slug))
    return issues, blocked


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
    access = AccessCache(settings.state_dir / "access.json")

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
            logger.info("Probelauf ohne PDF-Download.")
        elif do_download:
            login(
                session,
                settings.username,
                settings.password,
                settings.request_timeout_sec,
                logger,
            )

        seen_keys: set[str] = set()
        extra_magazines: list[Magazine] = []
        purchases: list[Issue] = []
        purchased_keys: set[str] = set()

        def _remember(issue: Issue) -> None:
            seen_keys.add(issue_key(issue))
            if not any(item.matches_slug(issue.magazine.slug) for item in settings.magazines):
                if not any(item.slug == issue.magazine.slug for item in extra_magazines):
                    extra_magazines.append(issue.magazine)

        def _probe_downloadable(issue: Issue) -> bool:
            page = _get_html(session, issue.page_url, settings.request_timeout_sec)
            available = page_is_downloadable(page)
            access.set(issue_key(issue), available)
            return available

        def _unavailable(issue: Issue, blocked: set[tuple[str, int, int]]) -> bool:
            key = issue_key(issue)
            if key in purchased_keys:
                return False
            if (issue.archive_slug, issue.year, issue.issue) in blocked:
                return True
            cached = access.get(key)
            if cached is False:
                return True
            if cached is True:
                return False
            return not _probe_downloadable(issue)

        def _skip_unavailable(issue: Issue, reason: str) -> None:
            nonlocal skipped
            skipped += 1
            access.set(issue_key(issue), False)
            logger.info("[SKIP] %s nicht downloadbar%s", issue.title, reason)

        def _download_issues(
            issues: list[Issue],
            label: str,
            blocked: set[tuple[str, int, int]] | None = None,
        ) -> None:
            nonlocal skipped
            blocked = blocked or set()
            for issue in issues:
                _remember(issue)
                key = issue_key(issue)
                purchased = key in purchased_keys
                if dry_run:
                    known_blocked = (
                        key not in purchased_keys
                        and (
                            (issue.archive_slug, issue.year, issue.issue) in blocked
                            or access.get(key) is False
                        )
                    )
                    status = "nicht downloadbar" if known_blocked else "downloadbar/prüfen"
                    logger.info(
                        "[DRY] %s %s -> %s (%s)",
                        label,
                        issue.title,
                        cache.describe(issue_relpath(issue)),
                        status,
                    )
                    continue
                if not catalog.needs_download(issue, cache, settings.min_pdf_bytes):
                    skipped += 1
                    logger.info("[SKIP] %s", cache.describe(issue_relpath(issue)))
                    continue
                try:
                    if not purchased and _unavailable(issue, blocked):
                        _skip_unavailable(issue, "")
                        continue
                    result = download_issue(
                        session, issue, settings, cache, catalog, logger
                    )
                    if result == "downloaded":
                        downloaded.append(issue.title)
                        access.set(key, True)
                    else:
                        skipped += 1
                    time.sleep(settings.pause_between_downloads_sec)
                except (DownloadError, HttpError, requests.RequestException, OSError, TimeoutError) as exc:
                    message = str(exc)
                    if "Keine Berechtigung" in message:
                        _skip_unavailable(issue, f": {exc}")
                    elif "HTTP 500" in message and not purchased:
                        try:
                            if not _probe_downloadable(issue):
                                _skip_unavailable(issue, " (HTTP 500 ohne Download-Link)")
                                continue
                        except (HttpError, TimeoutError, OSError) as probe_exc:
                            failed.append(f"{issue.title}: {exc}; Prüfung fehlgeschlagen: {probe_exc}")
                            logger.error("%s", failed[-1])
                            continue
                        failed.append(f"{issue.title}: {exc}")
                        logger.error("%s", failed[-1])
                    else:
                        failed.append(f"{issue.title}: {exc}")
                        logger.error("%s", failed[-1])
                if len(access.entries) % 25 == 0:
                    access.save()

        if do_download:
            if dry_run and settings.username and settings.password:
                try:
                    login(
                        session,
                        settings.username,
                        settings.password,
                        settings.request_timeout_sec,
                        logger,
                    )
                except LoginError as exc:
                    logger.warning("Digitalkäufe ohne Login nicht prüfbar: %s", exc)
            if (not dry_run) or (settings.username and settings.password):
                purchases = list_purchased_issues(
                    session, settings, logger, settings.magazines
                )
                purchased_keys = {issue_key(issue) for issue in purchases}

            for magazine in selected:
                issues, blocked = list_issues(session, magazine, settings, logger, year=year)
                _download_issues(issues, magazine.name, blocked)

            if purchases:
                wanted_slugs = {slug for magazine in selected for slug in magazine.slugs}
                filtered: list[Issue] = []
                for issue in purchases:
                    if magazines and issue.archive_slug not in wanted_slugs and issue.magazine.slug not in wanted_slugs:
                        continue
                    if year is not None and issue.year != year:
                        continue
                    if issue_key(issue) in seen_keys:
                        logger.info("[PURCHASE-SKIP] %s bereits im Archivlauf", issue.title)
                        continue
                    filtered.append(issue)
                if filtered:
                    logger.info("%s zusätzliche Digitalkäufe", len(filtered))
                _download_issues(filtered, "Kauf")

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
                settings,
                cache,
                store,
                catalog,
                logger,
                magazines=tuple(settings.magazines) + tuple(extra_magazines),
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

    except (
        LoginError,
        ValueError,
        StoreError,
        NotifyError,
        TransferError,
        HttpError,
        requests.RequestException,
        TimeoutError,
    ) as exc:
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
        access.save()
        cache.close()
        if store is not None:
            store.close()

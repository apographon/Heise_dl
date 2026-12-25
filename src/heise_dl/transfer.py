from __future__ import annotations

import logging
from pathlib import Path

from .archive import Issue
from .catalog import Catalog, CatalogEntry
from .config import Settings
from .storage import issue_relpath
from .stores.base import Store
from .stores.local import LocalStore


class TransferError(RuntimeError):
    pass


def _issue_from_entry(entry: CatalogEntry, magazines) -> Issue | None:
    magazine = next(
        (
            item
            for item in magazines
            if item.slug == entry.slug or item.matches_slug(entry.slug)
        ),
        None,
    )
    if magazine is None:
        return None
    from .archive import Issue as IssueType

    filename = Path(entry.path).name if entry.path else ""
    return IssueType(
        magazine=magazine,
        year=entry.year,
        issue=entry.issue,
        title=entry.title,
        archive_slug=entry.archive_slug or entry.slug,
        filename=filename,
    )


def store_issue(
    issue: Issue,
    settings: Settings,
    cache: LocalStore,
    store: Store,
    catalog: Catalog,
    logger: logging.Logger,
) -> str:
    relpath = issue_relpath(issue)
    if not cache.exists_valid_pdf(relpath, settings.min_pdf_bytes):
        raise TransferError(f"Lokale PDF fehlt für {issue.title}: {cache.describe(relpath)}")

    same_local_target = (
        settings.storage_backend == "local"
        and isinstance(store, LocalStore)
        and store.local_path(relpath) == cache.local_path(relpath)
    )
    if same_local_target:
        catalog.mark_stored(issue, settings.storage_backend)
        logger.info("[STORE] %s bleibt lokal unter %s", issue.title, store.describe(relpath))
        return "stored"

    if store.exists_valid_pdf(relpath, settings.min_pdf_bytes) and not catalog.needs_store(
        issue, settings.storage_backend
    ):
        logger.info("[STORE-SKIP] %s", store.describe(relpath))
        return "skipped"

    content = cache.read_pdf(relpath)
    store.write_pdf(relpath, content)
    if not store.exists_valid_pdf(relpath, settings.min_pdf_bytes):
        raise TransferError(f"Ablage von {issue.title} ist ungültig: {store.describe(relpath)}")
    catalog.mark_stored(issue, settings.storage_backend)
    logger.info("[STORE] %s -> %s", issue.title, store.describe(relpath))
    return "stored"


def store_pending(
    settings: Settings,
    cache: LocalStore,
    store: Store,
    catalog: Catalog,
    logger: logging.Logger,
    magazines=None,
) -> tuple[list[str], list[str], int]:
    stored: list[str] = []
    failed: list[str] = []
    skipped = 0
    lookup = magazines if magazines is not None else settings.magazines
    for entry in catalog.pending_store(settings.storage_backend):
        issue = _issue_from_entry(entry, lookup)
        if issue is None:
            failed.append(f"{entry.title}: Zeitschrift {entry.slug} ist nicht konfiguriert.")
            continue
        try:
            result = store_issue(issue, settings, cache, store, catalog, logger)
            if result == "stored":
                stored.append(issue.title)
            else:
                skipped += 1
        except (TransferError, OSError) as exc:
            failed.append(f"{issue.title}: {exc}")
            logger.error("%s", failed[-1])
    return stored, failed, skipped

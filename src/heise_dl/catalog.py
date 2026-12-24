from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .archive import Issue
from .storage import issue_relpath
from .stores.local import LocalStore


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def issue_key(issue: Issue) -> str:
    slug = issue.archive_slug or issue.magazine.slug
    return f"{slug}/{issue.year}/{issue.issue}"


@dataclass
class CatalogEntry:
    key: str
    slug: str
    magazine: str
    year: int
    issue: int
    title: str
    path: str
    bytes: int
    archive_slug: str = ""
    downloaded_at: str | None = None
    stored_at: str | None = None
    store: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "archive_slug": self.archive_slug or self.slug,
            "magazine": self.magazine,
            "year": self.year,
            "issue": self.issue,
            "title": self.title,
            "path": self.path,
            "bytes": self.bytes,
            "downloaded_at": self.downloaded_at,
            "stored_at": self.stored_at,
            "store": self.store,
        }

    @classmethod
    def from_dict(cls, key: str, raw: dict[str, Any]) -> "CatalogEntry":
        slug = str(raw.get("slug", ""))
        return cls(
            key=key,
            slug=slug,
            magazine=str(raw.get("magazine", "")),
            year=int(raw.get("year", 0)),
            issue=int(raw.get("issue", 0)),
            title=str(raw.get("title", "")),
            path=str(raw.get("path", "")),
            bytes=int(raw.get("bytes", 0)),
            archive_slug=str(raw.get("archive_slug") or slug),
            downloaded_at=raw.get("downloaded_at"),
            stored_at=raw.get("stored_at"),
            store=raw.get("store"),
        )


class Catalog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: dict[str, CatalogEntry] = {}
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            self.entries = {}
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        issues = raw.get("issues", raw if isinstance(raw, dict) else {})
        self.entries = {
            key: CatalogEntry.from_dict(key, value)
            for key, value in issues.items()
            if isinstance(value, dict)
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "updated_at": utc_now(),
            "issues": {key: entry.to_dict() for key, entry in sorted(self.entries.items())},
        }
        tmp_path = self.path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp_path.replace(self.path)

    def get(self, issue: Issue) -> CatalogEntry | None:
        return self.entries.get(issue_key(issue))

    def mark_downloaded(self, issue: Issue, size: int) -> CatalogEntry:
        key = issue_key(issue)
        entry = self.entries.get(key) or CatalogEntry(
            key=key,
            slug=issue.magazine.slug,
            magazine=issue.magazine.name,
            year=issue.year,
            issue=issue.issue,
            title=issue.title,
            path=issue_relpath(issue),
            bytes=size,
            archive_slug=issue.archive_slug or issue.magazine.slug,
        )
        entry.archive_slug = issue.archive_slug or issue.magazine.slug
        entry.title = issue.title
        entry.path = issue_relpath(issue)
        entry.bytes = size
        entry.downloaded_at = entry.downloaded_at or utc_now()
        self.entries[key] = entry
        self.save()
        return entry

    def mark_stored(self, issue: Issue, backend: str) -> CatalogEntry:
        entry = self.get(issue)
        if entry is None:
            raise KeyError(f"Kein Katalogeintrag für {issue.title}")
        entry.stored_at = utc_now()
        entry.store = backend
        self.save()
        return entry

    def needs_download(self, issue: Issue, cache: LocalStore, min_pdf_bytes: int) -> bool:
        relpath = issue_relpath(issue)
        entry = self.get(issue)
        if entry and entry.downloaded_at:
            return False
        if cache.exists_valid_pdf(relpath, min_pdf_bytes):
            size = cache.file_size(relpath)
            self.mark_downloaded(issue, size)
            return False
        return True

    def needs_store(self, issue: Issue, backend: str) -> bool:
        entry = self.get(issue)
        if entry is None or not entry.downloaded_at:
            return False
        return not (entry.stored_at and entry.store == backend)

    def pending_store(self, backend: str) -> list[CatalogEntry]:
        return [
            entry
            for entry in self.entries.values()
            if entry.downloaded_at and not (entry.stored_at and entry.store == backend)
        ]

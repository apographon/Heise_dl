from __future__ import annotations

import html
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests

from .archive import Issue, assign_filenames, parse_issues, parse_years
from .catalog import Catalog, issue_key
from .config import Magazine, Settings
from .purchases import list_purchased_issues
from .storage import issue_relpath
from .stores.local import LocalStore


ARCHIVE_URL = "https://www.heise.de/select/{slug}/archiv"
YEAR_URL = "https://www.heise.de/select/{slug}/archiv/{year}"
NOTICE_MARK = "nicht Teil der Abonnements"
ACCESS_WORKERS = 5


@dataclass
class OverviewIssue:
    issue: Issue
    downloadable: bool
    downloaded: bool
    stored: bool
    purchased: bool
    path: str


def _get_html(session: requests.Session, url: str, timeout: int) -> str:
    import time

    from .http import HttpError, curl_get_html

    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            return curl_get_html(session, url, timeout)
        except (HttpError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < 3:
                time.sleep(5 * attempt)
    raise HttpError(f"{url} fehlgeschlagen: {last_error}")


def parse_year_notices(page_html: str, magazine: Magazine, year: int) -> set[tuple[str, int, int]]:
    blocked: set[tuple[str, int, int]] = set()
    issues = parse_issues(page_html, magazine, year)
    for issue in issues:
        marker = f'/select/{issue.archive_slug}/archiv/{issue.year}/{issue.issue}"'
        start = page_html.find(marker)
        if start < 0:
            continue
        window = page_html[start : start + 1800]
        if NOTICE_MARK in window:
            blocked.add((issue.archive_slug, issue.year, issue.issue))
    return blocked


def page_is_downloadable(page_html: str) -> bool:
    return "issue-download-link" in page_html


class AccessCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: dict[str, bool] = {}
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.entries = {str(key): bool(value) for key, value in raw.items()}

    def get(self, key: str) -> bool | None:
        if key not in self.entries:
            return None
        return self.entries[key]

    def set(self, key: str, value: bool) -> None:
        self.entries[key] = value

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.entries, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


def collect_overview(
    session: requests.Session,
    settings: Settings,
    logger: logging.Logger,
    magazines: tuple[Magazine, ...] | None = None,
    year: int | None = None,
) -> list[OverviewIssue]:
    magazines = magazines or settings.magazines
    cache = LocalStore(settings.download_root)
    catalog = Catalog(settings.state_dir / "catalog.json")
    access = AccessCache(settings.state_dir / "access.json")
    purchases = {
        issue_key(issue): issue
        for issue in list_purchased_issues(session, settings, logger, magazines)
    }

    rows: list[OverviewIssue] = []
    try:
        for magazine in magazines:
            overview = _get_html(
                session,
                ARCHIVE_URL.format(slug=magazine.slug),
                settings.request_timeout_sec,
            )
            years = parse_years(overview, magazine)
            if year is not None:
                years = [item for item in years if item == year] or [year]
            else:
                years = [item for item in years if item >= magazine.start_year]

            magazine_issues: list[Issue] = []
            blocked: set[tuple[str, int, int]] = set()
            for item_year in years:
                page = _get_html(
                    session,
                    YEAR_URL.format(slug=magazine.slug, year=item_year),
                    settings.request_timeout_sec,
                )
                year_issues = parse_issues(page, magazine, item_year)
                blocked.update(parse_year_notices(page, magazine, item_year))
                magazine_issues.extend(year_issues)
                logger.info("%s %s: %s Hefte", magazine.name, item_year, len(year_issues))

            magazine_issues = assign_filenames(magazine_issues)
            pending: list[Issue] = []
            magazine_rows: list[OverviewIssue] = []
            for issue in magazine_issues:
                key = issue_key(issue)
                path = issue_relpath(issue)
                entry = catalog.get(issue)
                downloaded = bool(entry and entry.downloaded_at) or cache.exists_valid_pdf(
                    path, settings.min_pdf_bytes
                )
                stored = bool(entry and entry.stored_at) or (
                    settings.storage_backend == "local"
                    and cache.exists_valid_pdf(path, settings.min_pdf_bytes)
                )
                purchased = key in purchases
                blocked_issue = (issue.archive_slug, issue.year, issue.issue) in blocked
                downloadable, needs_check = _known_downloadable(
                    access,
                    issue,
                    downloaded=downloaded,
                    purchased=purchased,
                    blocked=blocked_issue,
                )
                if needs_check:
                    pending.append(issue)
                magazine_rows.append(
                    OverviewIssue(
                        issue=issue,
                        downloadable=downloadable,
                        downloaded=downloaded,
                        stored=stored,
                        purchased=purchased,
                        path=path,
                    )
                )
            if pending:
                logger.info("%s: prüfe Zugriff für %s Hefte", magazine.name, len(pending))
                _fill_access(session, settings, access, pending, logger)
                magazine_rows = [
                    OverviewIssue(
                        issue=row.issue,
                        downloadable=row.downloadable
                        or bool(access.get(issue_key(row.issue))),
                        downloaded=row.downloaded,
                        stored=row.stored,
                        purchased=row.purchased,
                        path=row.path,
                    )
                    if not row.downloadable and not row.downloaded and not row.purchased
                    else row
                    for row in magazine_rows
                ]
            rows.extend(magazine_rows)

        known = {issue_key(row.issue) for row in rows}
        extra = [issue for key, issue in purchases.items() if key not in known]
        if extra:
            extra = assign_filenames(extra)
            for issue in extra:
                path = issue_relpath(issue)
                entry = catalog.get(issue)
                downloaded = bool(entry and entry.downloaded_at) or cache.exists_valid_pdf(
                    path, settings.min_pdf_bytes
                )
                stored = bool(entry and entry.stored_at) or (
                    settings.storage_backend == "local"
                    and cache.exists_valid_pdf(path, settings.min_pdf_bytes)
                )
                rows.append(
                    OverviewIssue(
                        issue=issue,
                        downloadable=True,
                        downloaded=downloaded,
                        stored=stored,
                        purchased=True,
                        path=path,
                    )
                )
    finally:
        access.save()
        cache.close()
    return rows


def _known_downloadable(
    access: AccessCache,
    issue: Issue,
    *,
    downloaded: bool,
    purchased: bool,
    blocked: bool,
) -> tuple[bool, bool]:
    if downloaded or purchased:
        return True, False
    if blocked:
        return False, False
    cached = access.get(issue_key(issue))
    if cached is not None:
        return cached, False
    return False, True


def _fill_access(
    session: requests.Session,
    settings: Settings,
    access: AccessCache,
    issues: list[Issue],
    logger: logging.Logger,
) -> None:
    lock = threading.Lock()
    checked = 0

    def _check(issue: Issue) -> tuple[str, bool | None]:
        try:
            page = _get_html(session, issue.page_url, settings.request_timeout_sec)
            return issue_key(issue), page_is_downloadable(page)
        except (requests.RequestException, TimeoutError, OSError) as exc:
            logger.warning("Zugriff für %s unbekannt: %s", issue.title, exc)
            return issue_key(issue), None

    with ThreadPoolExecutor(max_workers=ACCESS_WORKERS) as pool:
        futures = [pool.submit(_check, issue) for issue in issues]
        for future in as_completed(futures):
            key, value = future.result()
            if value is None:
                continue
            with lock:
                access.set(key, value)
                checked += 1
                if checked % 25 == 0:
                    access.save()
                    logger.info("Zugriffsstand: %s Hefte geprüft", len(access.entries))
    access.save()


def render_overview_html(rows: list[OverviewIssue], generated_at: str | None = None) -> str:
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    magazines: dict[str, dict[int, list[OverviewIssue]]] = {}
    for row in rows:
        magazines.setdefault(row.issue.magazine.name, {}).setdefault(row.issue.year, []).append(row)

    total = len(rows)
    downloadable = sum(1 for row in rows if row.downloadable)
    downloaded = sum(1 for row in rows if row.downloaded)
    stored = sum(1 for row in rows if row.stored)

    parts = [
        "<!DOCTYPE html>",
        '<html lang="de">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>Heise Heftübersicht</title>",
        "<style>",
        _CSS,
        "</style>",
        "</head>",
        "<body>",
        "<header>",
        "<h1>Heise Heftübersicht</h1>",
        f"<p class='meta'>Stand {html.escape(generated_at)}</p>",
        "<ul class='stats'>",
        f"<li><strong>{total}</strong> Hefte</li>",
        f"<li><strong>{downloadable}</strong> downloadbar</li>",
        f"<li><strong>{downloaded}</strong> heruntergeladen</li>",
        f"<li><strong>{stored}</strong> hochgeladen</li>",
        "</ul>",
        "<div class='toolbar'>",
        "<button type='button' data-expand='all'>Alles aufklappen</button>",
        "<button type='button' data-expand='none'>Alles zuklappen</button>",
        "<label><input type='checkbox' data-filter='downloadable'> nur downloadbar</label>",
        "<label><input type='checkbox' data-filter='missing'> nur fehlende Downloads</label>",
        "</div>",
        "</header>",
        "<main>",
    ]

    for magazine_name, years in magazines.items():
        mag_rows = [row for year_rows in years.values() for row in year_rows]
        parts.append("<details class='mag' open>")
        parts.append(
            "<summary>"
            f"{html.escape(magazine_name)}"
            f"<span class='count'>{_counts(mag_rows)}</span>"
            "</summary>"
        )
        for year_value in sorted(years, reverse=True):
            year_rows = sorted(
                years[year_value],
                key=lambda item: (item.issue.issue, item.issue.archive_slug),
            )
            parts.append("<details class='year'>")
            parts.append(
                "<summary>"
                f"{year_value}"
                f"<span class='count'>{_counts(year_rows)}</span>"
                "</summary>"
            )
            parts.append("<ul class='issues'>")
            for row in year_rows:
                parts.append(_issue_html(row))
            parts.append("</ul>")
            parts.append("</details>")
        parts.append("</details>")

    parts.extend(["</main>", "<script>", _JS, "</script>", "</body>", "</html>"])
    return "\n".join(parts) + "\n"


def _counts(rows: list[OverviewIssue]) -> str:
    return (
        f"{sum(1 for row in rows if row.downloadable)} downloadbar · "
        f"{sum(1 for row in rows if row.downloaded)} geladen · "
        f"{sum(1 for row in rows if row.stored)} abgelegt"
    )


def _issue_html(row: OverviewIssue) -> str:
    flags = [
        ("downloadable", row.downloadable, "downloadbar", "nicht downloadbar"),
        ("downloaded", row.downloaded, "heruntergeladen", "nicht geladen"),
        ("stored", row.stored, "hochgeladen", "nicht hochgeladen"),
    ]
    badges = []
    for key, ok, yes, no in flags:
        badges.append(
            f"<span class='badge {'ok' if ok else 'no'}' data-flag='{key}'>"
            f"{yes if ok else no}</span>"
        )
    if row.purchased:
        badges.append("<span class='badge buy'>gekauft</span>")
    classes = ["issue"]
    if row.downloadable:
        classes.append("is-downloadable")
    if row.downloadable and not row.downloaded:
        classes.append("is-missing")
    return (
        f"<li class='{' '.join(classes)}'>"
        f"<a href='{html.escape(row.issue.page_url)}'>{html.escape(row.issue.title)}</a>"
        f"<span class='path'>{html.escape(row.path)}</span>"
        f"<span class='badges'>{''.join(badges)}</span>"
        "</li>"
    )


def write_overview(path: Path, rows: list[OverviewIssue]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_overview_html(rows), encoding="utf-8")
    return path


_CSS = """
:root { color-scheme: light; font-family: "Source Sans 3", "Segoe UI", sans-serif; }
body { margin: 0; background: #f4f6f8; color: #1d2430; }
header, main { max-width: 1100px; margin: 0 auto; padding: 1.2rem; }
h1 { margin: 0 0 .3rem; }
.meta, .count, .path { color: #5b6775; }
.stats { display: flex; gap: 1rem; padding: 0; list-style: none; }
.toolbar { display: flex; flex-wrap: wrap; gap: .8rem; align-items: center; margin: 1rem 0; }
button { border: 1px solid #c5ced8; background: white; border-radius: 6px; padding: .35rem .7rem; }
details { background: white; border: 1px solid #d7dee6; border-radius: 8px; margin: .6rem 0; padding: .4rem .7rem; }
summary { cursor: pointer; font-weight: 650; display: flex; justify-content: space-between; gap: 1rem; }
.year { margin-left: .6rem; }
.issues { list-style: none; padding: .4rem 0 .2rem; margin: 0; }
.issue { display: grid; grid-template-columns: minmax(160px, 1.1fr) minmax(180px, 1.3fr) minmax(280px, 1.4fr); gap: .45rem .8rem; padding: .35rem 0; border-top: 1px solid #eef2f5; align-items: center; }
.issue a { color: #14315b; text-decoration: none; }
.badges { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .25rem; }
.badge { display: inline-block; border-radius: 999px; padding: .1rem .5rem; font-size: .82rem; }
.badge.ok { background: #e5f6ea; color: #176b34; }
.badge.no { background: #f3f4f6; color: #6b7280; }
.badge.buy { background: #e8f0fe; color: #1d4f91; }
.issue.hidden { display: none; }
@media (max-width: 800px) {
  .issue { grid-template-columns: 1fr; }
  .badges { justify-content: flex-start; }
}
""".strip()

_JS = """
const details = () => [...document.querySelectorAll("details")];
document.querySelector("[data-expand=all]").onclick = () => details().forEach(el => el.open = true);
document.querySelector("[data-expand=none]").onclick = () => details().forEach(el => el.open = false);
function applyFilters() {
  const onlyDl = document.querySelector("[data-filter=downloadable]").checked;
  const onlyMissing = document.querySelector("[data-filter=missing]").checked;
  document.querySelectorAll(".issue").forEach(el => {
    const downloadable = el.classList.contains("is-downloadable");
    const missing = el.classList.contains("is-missing");
    el.classList.toggle("hidden", (onlyDl && !downloadable) || (onlyMissing && !missing));
  });
}
document.querySelectorAll("[data-filter]").forEach(el => el.onchange = applyFilters);
""".strip()

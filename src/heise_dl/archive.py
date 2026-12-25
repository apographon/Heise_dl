from __future__ import annotations

import html
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from .config import Magazine


ISSUE_LINK_RE = re.compile(
    r'href="/select/(?P<slug>[^"/]+)/archiv/(?P<year>\d{4})/(?P<issue>\d+)"'
    r'[^>]*class="archive__year__link">\s*(?P<title>[^<]+)',
    re.IGNORECASE,
)
YEAR_LINK_RE = re.compile(
    r'href="/select/(?P<slug>[^"/]+)/archiv/(?P<year>\d{4})(?:/\d+)?"',
    re.IGNORECASE,
)
REGULAR_TITLE_RE = re.compile(
    r"^(?P<name>.+?)\s+(?P<number>\d+)\s*/\s*(?P<year>\d{4})$"
)


@dataclass(frozen=True)
class Issue:
    magazine: Magazine
    year: int
    issue: int
    title: str
    archive_slug: str = ""
    filename: str = ""
    download_url_override: str = ""

    def __post_init__(self) -> None:
        if not self.archive_slug:
            object.__setattr__(self, "archive_slug", self.magazine.slug)

    @property
    def download_url(self) -> str:
        if self.download_url_override:
            return self.download_url_override
        return (
            f"https://www.heise.de/select/{self.archive_slug}"
            f"/archiv/{self.year}/{self.issue}/download"
        )

    @property
    def page_url(self) -> str:
        return (
            f"https://www.heise.de/select/{self.archive_slug}"
            f"/archiv/{self.year}/{self.issue}"
        )


def parse_years(page_html: str, slug: str | Magazine) -> list[int]:
    slugs = set(slug.slugs) if isinstance(slug, Magazine) else {slug}
    years = {
        int(match.group("year"))
        for match in YEAR_LINK_RE.finditer(page_html)
        if match.group("slug") in slugs
    }
    return sorted(years)


def parse_issues(page_html: str, magazine: Magazine, year: int | None = None) -> list[Issue]:
    issues: dict[tuple[str, int, int], Issue] = {}
    for match in ISSUE_LINK_RE.finditer(page_html):
        archive_slug = match.group("slug")
        if not magazine.matches_slug(archive_slug):
            continue
        issue_year = int(match.group("year"))
        if year is not None and issue_year != year:
            continue
        issue_no = int(match.group("issue"))
        title = html.unescape(match.group("title")).strip()
        issues[(archive_slug, issue_year, issue_no)] = Issue(
            magazine=magazine,
            year=issue_year,
            issue=issue_no,
            title=title or f"{magazine.name} {issue_no}/{issue_year}",
            archive_slug=archive_slug,
        )
    return [issues[key] for key in sorted(issues)]


def assign_filenames(issues: list[Issue]) -> list[Issue]:
    from .storage import default_issue_filename

    by_year: dict[int, list[Issue]] = defaultdict(list)
    for issue in issues:
        by_year[issue.year].append(issue)

    assigned: list[Issue] = []
    for year_issues in by_year.values():
        bases = [default_issue_filename(issue) for issue in year_issues]
        counts = Counter(bases)
        used: set[str] = set()
        for issue, base in zip(year_issues, bases):
            name = base
            if counts[base] > 1:
                stem = base[:-4] if base.endswith(".pdf") else base
                name = f"{stem} ({issue.issue}).pdf"
            if name in used:
                stem = name[:-4] if name.endswith(".pdf") else name
                name = f"{stem} ({issue.archive_slug}).pdf"
            used.add(name)
            assigned.append(replace(issue, filename=name))
    assigned.sort(key=lambda item: (item.year, item.issue, item.archive_slug))
    return assigned


def is_regular_issue(issue: Issue) -> bool:
    match = REGULAR_TITLE_RE.match(issue.title)
    if not match:
        return False
    return int(match.group("year")) == issue.year

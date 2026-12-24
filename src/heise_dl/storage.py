from __future__ import annotations

import re

from .archive import Issue, REGULAR_TITLE_RE


UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|]+')


def sanitize_filename(name: str) -> str:
    cleaned = UNSAFE_CHARS.sub("-", name).strip(" .")
    return cleaned or "ausgabe"


def default_issue_filename(issue: Issue) -> str:
    match = REGULAR_TITLE_RE.match(issue.title)
    if match and int(match.group("year")) == issue.year:
        number = int(match.group("number"))
        return f"{issue.magazine.name} {issue.year}-{number:02d}.pdf"
    return f"{sanitize_filename(issue.title)}.pdf"


def issue_filename(issue: Issue) -> str:
    return issue.filename or default_issue_filename(issue)


def issue_relpath(issue: Issue) -> str:
    return f"{issue.magazine.name}/{issue.year}/{issue_filename(issue)}"


def is_valid_pdf_bytes(content: bytes, min_pdf_bytes: int) -> bool:
    return content.startswith(b"%PDF-") and len(content) >= min_pdf_bytes

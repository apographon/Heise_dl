from __future__ import annotations

import html
import logging
import re
from urllib.parse import urljoin, urlparse

import requests

from .archive import Issue
from .config import Magazine, Settings


SHOP_ORDER_URL = "https://shop.heise.de/account/order"
SELECT_PURCHASES_URL = "https://www.heise.de/select/meine-gekauften-hefte"

LINE_ITEM_LABEL_RE = re.compile(
    r'<a href="(?P<href>[^"]+)"\s+class="line-item-label"[^>]*>\s*(?P<title>[^<]+?)\s*</a>',
    re.IGNORECASE,
)
FORMAT_RE = re.compile(
    r"Format:\s*<span class=\"line-item-details-characteristics-option\">\s*(?P<fmt>[^<]+)",
    re.IGNORECASE,
)
DOWNLOAD_BTN_RE = re.compile(
    r'class="line-item-download-btn"[\s\S]*?<a href="(?P<href>[^"]+)"',
    re.IGNORECASE,
)
SELECT_ISSUE_RE = re.compile(
    r"(?:https://www\.heise\.de)?/select/(?P<slug>[^\"/?]+)/(?:archiv/)?(?P<year>\d{4})/(?P<issue>\d+)",
    re.IGNORECASE,
)
SELECT_PURCHASE_RE = re.compile(
    r'href="(?P<href>/select/(?P<slug>[^"/]+)/archiv/(?P<year>\d{4})/(?P<issue>\d+))"'
    r'[^>]*class="purchase__issue__button"',
    re.IGNORECASE,
)
SELECT_PURCHASE_TITLE_RE = re.compile(
    r'<p class="purchase__issue__title">\s*(?P<title>[^<]+?)\s*</p>',
    re.IGNORECASE,
)
SHOP_PAGE_RE = re.compile(r'href="(?P<href>[^"]*account/order\?[^"]*p=\d+[^"]*)"', re.IGNORECASE)
DIGITAL_FORMATS = {"pdf", "epub", "epub3", "emagazin", "e-magazin"}
PRINT_MARKERS = ("/print", "/print/")


def magazine_for_slug(slug: str, magazines: tuple[Magazine, ...], year: int) -> Magazine:
    for magazine in magazines:
        if magazine.matches_slug(slug):
            return magazine
    return Magazine(slug=slug, name=slug, start_year=year)


def _issue_from_select_url(
    url: str,
    title: str,
    magazines: tuple[Magazine, ...],
    download_url_override: str = "",
) -> Issue | None:
    match = SELECT_ISSUE_RE.search(url)
    if not match:
        return None
    year = int(match.group("year"))
    issue_no = int(match.group("issue"))
    archive_slug = match.group("slug")
    magazine = magazine_for_slug(archive_slug, magazines, year)
    return Issue(
        magazine=magazine,
        year=year,
        issue=issue_no,
        title=html.unescape(title).strip() or f"{magazine.name} {issue_no}/{year}",
        archive_slug=archive_slug,
        download_url_override=download_url_override,
    )


def parse_shop_orders(page_html: str, magazines: tuple[Magazine, ...]) -> list[Issue]:
    labels = list(LINE_ITEM_LABEL_RE.finditer(page_html))
    issues: dict[tuple[str, int, int], Issue] = {}
    for index, match in enumerate(labels):
        start = match.start()
        end = labels[index + 1].start() if index + 1 < len(labels) else len(page_html)
        block = page_html[start:end]
        product_href = html.unescape(match.group("href"))
        title = html.unescape(match.group("title")).strip()
        fmt_match = FORMAT_RE.search(block)
        fmt = fmt_match.group("fmt").strip().lower() if fmt_match else ""
        download_match = DOWNLOAD_BTN_RE.search(block)
        download_href = html.unescape(download_match.group("href")).strip() if download_match else ""

        product_path = urlparse(product_href).path.lower()
        if any(marker in product_path for marker in PRINT_MARKERS) or fmt == "print":
            continue
        is_digital = bool(download_href) or fmt in DIGITAL_FORMATS or product_path.endswith("/pdf")
        if not is_digital:
            continue

        issue = None
        if download_href:
            issue = _issue_from_select_url(download_href, title, magazines)
            if issue is None and download_href.lower().endswith(".pdf"):
                # Shop-only PDF without a Select archive URL.
                synthetic = _issue_from_select_url(product_href, title, magazines)
                if synthetic is None:
                    continue
                issue = Issue(
                    magazine=synthetic.magazine,
                    year=synthetic.year,
                    issue=synthetic.issue,
                    title=synthetic.title,
                    archive_slug=synthetic.archive_slug,
                    download_url_override=download_href,
                )
        if issue is None:
            issue = _issue_from_select_url(product_href, title, magazines)
        if issue is None:
            continue
        issues[(issue.archive_slug, issue.year, issue.issue)] = issue
    return [issues[key] for key in sorted(issues)]


def parse_select_purchases(page_html: str, magazines: tuple[Magazine, ...]) -> list[Issue]:
    issues: dict[tuple[str, int, int], Issue] = {}
    blocks = re.split(r'<li class="purchase__issue">', page_html)[1:]
    for block in blocks:
        link = SELECT_PURCHASE_RE.search(block)
        if not link:
            continue
        title_match = SELECT_PURCHASE_TITLE_RE.search(block)
        title = title_match.group("title") if title_match else ""
        issue = _issue_from_select_url(link.group("href"), title, magazines)
        if issue is None:
            continue
        issues[(issue.archive_slug, issue.year, issue.issue)] = issue
    return [issues[key] for key in sorted(issues)]


def _get_html(session: requests.Session, url: str, timeout: int) -> str:
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    return response.text


def list_shop_order_pages(session: requests.Session, timeout: int) -> list[str]:
    first = _get_html(session, SHOP_ORDER_URL, timeout)
    pages = [first]
    seen = {SHOP_ORDER_URL}
    for match in SHOP_PAGE_RE.finditer(first):
        url = urljoin(SHOP_ORDER_URL, html.unescape(match.group("href")))
        if url in seen:
            continue
        seen.add(url)
        pages.append(_get_html(session, url, timeout))
    return pages


def list_purchased_issues(
    session: requests.Session,
    settings: Settings,
    logger: logging.Logger,
    magazines: tuple[Magazine, ...] | None = None,
) -> list[Issue]:
    magazines = magazines or settings.magazines
    found: dict[tuple[str, int, int], Issue] = {}

    try:
        select_html = _get_html(session, SELECT_PURCHASES_URL, settings.request_timeout_sec)
        for issue in parse_select_purchases(select_html, magazines):
            found[(issue.archive_slug, issue.year, issue.issue)] = issue
    except requests.RequestException as exc:
        logger.warning("Select-Einzelkäufe konnten nicht gelesen werden: %s", exc)

    try:
        for page in list_shop_order_pages(session, settings.request_timeout_sec):
            for issue in parse_shop_orders(page, magazines):
                found[(issue.archive_slug, issue.year, issue.issue)] = issue
    except requests.RequestException as exc:
        logger.warning("Shop-Bestellhistorie konnte nicht gelesen werden: %s", exc)

    issues = [found[key] for key in sorted(found)]
    logger.info("%s Digitalkäufe gefunden", len(issues))
    return issues

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from heise_dl.archive import assign_filenames, parse_issues, parse_years
from heise_dl.catalog import Catalog, issue_key
from heise_dl.config import Magazine, load_settings
from heise_dl.notifiers import create_notifiers
from heise_dl.overview import OverviewIssue, page_is_downloadable, render_overview_html
from heise_dl.purchases import parse_select_purchases, parse_shop_orders
from heise_dl.archive import Issue
from heise_dl.runner import prune_run_logs, setup_logger
from heise_dl.storage import issue_filename, issue_relpath
from heise_dl.stores import create_store
from heise_dl.stores.local import LocalStore


CT = Magazine(slug="ct", name="c't", start_year=1990)
MAC = Magazine(slug="mac-and-i", name="Mac & i", start_year=2011)
CT_SPECIAL = Magazine(
    slug="ct-wissen",
    name="c't Special",
    start_year=2002,
    aliases=("ct-special",),
)
FOTO = Magazine(slug="ct-foto", name="c't Fotografie", start_year=2010)
FIXTURES = Path(__file__).parent / "fixtures"


class ArchiveParserTests(unittest.TestCase):
    def test_ct_overview_contains_years(self) -> None:
        html = (FIXTURES / "ct-archiv.html").read_text(encoding="utf-8")
        years = parse_years(html, "ct")
        self.assertIn(1990, years)
        self.assertIn(2026, years)
        self.assertIn(2027, years)

    def test_ct_2022_includes_jahresrueckblick(self) -> None:
        html = (FIXTURES / "ct-2022.html").read_text(encoding="utf-8")
        issues = parse_issues(html, CT, 2022)
        titles = {issue.issue: issue.title for issue in issues}
        self.assertEqual(titles[26], "c't 26/2022")
        self.assertEqual(titles[27], "c't Jahresrückblick 2022")
        self.assertEqual(len(issues), 27)

    def test_mac_2023_includes_extra(self) -> None:
        html = (FIXTURES / "mac-and-i-2023.html").read_text(encoding="utf-8")
        issues = parse_issues(html, MAC, 2023)
        titles = {issue.issue: issue.title for issue in issues}
        self.assertEqual(titles[6], "Mac & i 6/2023")
        self.assertEqual(titles[7], "Mac & i extra Winter 2023/2024")

    def test_ct_special_keeps_alias_slugs_and_duplicate_numbers(self) -> None:
        html = """
        <a href="/select/ct-wissen/archiv/2017/4" class="archive__year__link">c't wissen Smart Home 2017</a>
        <a href="/select/ct-special/archiv/2017/4" class="archive__year__link">c't Hardware-Guide 2018</a>
        <a href="/select/ct/archiv/2017/4" class="archive__year__link">c't 4/2017</a>
        """
        issues = parse_issues(html, CT_SPECIAL, 2017)
        self.assertEqual(len(issues), 2)
        by_slug = {issue.archive_slug: issue for issue in issues}
        self.assertEqual(by_slug["ct-wissen"].title, "c't wissen Smart Home 2017")
        self.assertEqual(by_slug["ct-special"].title, "c't Hardware-Guide 2018")
        self.assertEqual(
            by_slug["ct-special"].download_url,
            "https://www.heise.de/select/ct-special/archiv/2017/4/download",
        )
        self.assertEqual(issue_key(by_slug["ct-wissen"]), "ct-wissen/2017/4")
        self.assertEqual(issue_key(by_slug["ct-special"]), "ct-special/2017/4")
        years = parse_years(
            '<a href="/select/ct-special/archiv/2002/1">2002</a>',
            CT_SPECIAL,
        )
        self.assertEqual(years, [2002])

    def test_ct_parser_ignores_special_links_on_regular_year_page(self) -> None:
        html = """
        <a href="/select/ct/archiv/2002/1" class="archive__year__link">c't 1/2002</a>
        <a href="/select/ct-special/archiv/2002/1" class="archive__year__link">c't special Digitale Fotografie</a>
        """
        issues = parse_issues(html, CT, 2002)
        self.assertEqual([issue.title for issue in issues], ["c't 1/2002"])

    def test_duplicate_special_titles_get_unique_filenames(self) -> None:
        html = """
        <a href="/select/ct-foto/archiv/2018/16" class="archive__year__link">c't Digitale Fotografie Spezial 2018</a>
        <a href="/select/ct-foto/archiv/2018/14" class="archive__year__link">c't Digitale Fotografie Spezial 2018</a>
        <a href="/select/ct-foto/archiv/2018/6" class="archive__year__link">c't Fotografie 6/2018</a>
        """
        issues = assign_filenames(parse_issues(html, FOTO, 2018))
        names = {issue.issue: issue_filename(issue) for issue in issues}
        self.assertEqual(names[6], "c't Fotografie 2018-06.pdf")
        self.assertEqual(names[16], "c't Digitale Fotografie Spezial 2018 (16).pdf")
        self.assertEqual(names[14], "c't Digitale Fotografie Spezial 2018 (14).pdf")


class StorageTests(unittest.TestCase):
    def test_regular_and_special_filenames(self) -> None:
        html = (FIXTURES / "ct-2022.html").read_text(encoding="utf-8")
        issues = {issue.issue: issue for issue in parse_issues(html, CT, 2022)}
        self.assertEqual(issue_filename(issues[26]), "c't 2022-26.pdf")
        self.assertEqual(issue_filename(issues[27]), "c't Jahresrückblick 2022.pdf")
        self.assertEqual(issue_relpath(issues[26]), "c't/2022/c't 2022-26.pdf")

        mac_html = (FIXTURES / "mac-and-i-2023.html").read_text(encoding="utf-8")
        mac_issues = {issue.issue: issue for issue in parse_issues(mac_html, MAC, 2023)}
        self.assertEqual(issue_filename(mac_issues[6]), "Mac & i 2023-06.pdf")
        self.assertEqual(
            issue_filename(mac_issues[7]),
            "Mac & i extra Winter 2023-2024.pdf",
        )

    def test_local_store_skip_and_reject_html(self) -> None:
        html = (FIXTURES / "ct-2026.html").read_text(encoding="utf-8")
        issue = parse_issues(html, CT, 2026)[0]
        relpath = issue_relpath(issue)
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalStore(Path(tmp))
            store.write_pdf(relpath, b"%PDF-1.4\n" + b"x" * 200000)
            self.assertTrue(store.exists_valid_pdf(relpath, 200000))
            store.write_pdf(relpath, b"<html>login</html>")
            self.assertFalse(store.exists_valid_pdf(relpath, 200000))

    def test_store_factory_defaults_to_local(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = create_store("local", {"root": tmp}, {}, Path(tmp))
            self.assertIsInstance(store, LocalStore)
            store.close()


class CatalogTests(unittest.TestCase):
    def test_download_index_skips_existing_cache_file(self) -> None:
        html = (FIXTURES / "ct-2026.html").read_text(encoding="utf-8")
        issue = parse_issues(html, CT, 2026)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = LocalStore(root / "downloads")
            catalog = Catalog(root / "catalog.json")
            relpath = issue_relpath(issue)
            cache.write_pdf(relpath, b"%PDF-1.4\n" + b"x" * 200000)
            self.assertFalse(catalog.needs_download(issue, cache, 200000))
            entry = catalog.get(issue)
            self.assertIsNotNone(entry)
            self.assertTrue(catalog.needs_store(issue, "smb"))
            catalog.mark_stored(issue, "smb")
            self.assertFalse(catalog.needs_store(issue, "smb"))
            self.assertTrue((root / "catalog.json").is_file())


class ConfigTests(unittest.TestCase):
    def test_config_lists_all_select_magazines(self) -> None:
        settings = load_settings(
            ROOT / "config.yaml",
            ROOT / "secrets" / "heise.env.example",
        )
        slugs = [item.slug for item in settings.magazines]
        self.assertEqual(
            slugs,
            [
                "ct",
                "tr",
                "ix",
                "ct-foto",
                "mac-and-i",
                "make",
                "ct-wissen",
                "ix-special",
                "heise-online-sonderhefte",
                "wissen",
            ],
        )
        special = next(item for item in settings.magazines if item.slug == "ct-wissen")
        self.assertEqual(special.aliases, ("ct-special",))
        self.assertEqual(special.start_year, 2002)


class PurchaseParserTests(unittest.TestCase):
    def test_shop_orders_keep_pdf_and_ignore_print_and_abo(self) -> None:
        html = (FIXTURES / "shop-orders.html").read_text(encoding="utf-8")
        issues = parse_shop_orders(html, (CT,))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].title, "c't 06/2021")
        self.assertEqual(issues[0].archive_slug, "ct")
        self.assertEqual(issues[0].year, 2021)
        self.assertEqual(issues[0].issue, 6)
        self.assertEqual(
            issues[0].download_url,
            "https://www.heise.de/select/ct/archiv/2021/6/download",
        )

    def test_select_purchases_read_download_button(self) -> None:
        html = (FIXTURES / "select-purchases.html").read_text(encoding="utf-8")
        issues = parse_select_purchases(html, (CT,))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].title, "c't 6/2021")
        self.assertEqual(issue_key(issues[0]), "ct/2021/6")


class AccessProbeTests(unittest.TestCase):
    def test_issue_page_needs_download_link(self) -> None:
        self.assertFalse(page_is_downloadable("<html><body>c't 1/1990</body></html>"))
        self.assertTrue(
            page_is_downloadable('<a class="issue-download-link" href="/download">PDF</a>')
        )


class OverviewHtmlTests(unittest.TestCase):
    def test_tree_contains_status_badges(self) -> None:
        issue = Issue(magazine=CT, year=2026, issue=26, title="c't 26/2026")
        html = render_overview_html(
            [
                OverviewIssue(
                    issue=issue,
                    downloadable=True,
                    downloaded=True,
                    stored=False,
                    purchased=False,
                    path="c't/2026/c't 2026-26.pdf",
                )
            ],
            generated_at="2026-12-24 15:00 UTC",
        )
        self.assertIn("<details class='mag' open>", html)
        self.assertIn("c&#x27;t 26/2026", html)
        self.assertIn("downloadbar", html)
        self.assertIn("heruntergeladen", html)
        self.assertIn("nicht hochgeladen", html)
        self.assertIn("<span class='badges'>", html)


class RunLogTests(unittest.TestCase):
    def test_keeps_one_log_per_run_and_only_ten_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            (log_dir / "heise_dl.log").write_text("alt\n", encoding="utf-8")
            created = []
            for index in range(12):
                path = log_dir / f"heise_dl-20270101-1200{index:02d}-000000.log"
                path.write_text(f"lauf {index}\n", encoding="utf-8")
                created.append(path)
            removed = prune_run_logs(log_dir, keep=10)
            remaining = sorted(log_dir.glob("heise_dl-*.log"))
            self.assertEqual(len(removed), 2)
            self.assertEqual(len(remaining), 10)
            self.assertEqual(remaining[0].name, created[2].name)
            self.assertTrue((log_dir / "heise_dl.log").is_file())

            logger = setup_logger(log_dir, verbose=False)
            logger.info("neuer lauf")
            run_logs = sorted(log_dir.glob("heise_dl-*.log"))
            self.assertEqual(len(run_logs), 10)
            self.assertTrue(any("neuer lauf" in path.read_text(encoding="utf-8") for path in run_logs))


class NotifyFactoryTests(unittest.TestCase):
    def test_log_notifier_is_default_fallback(self) -> None:
        import logging

        logger = logging.getLogger("test")
        notifiers = create_notifiers([], {}, {}, 5, logger)
        self.assertEqual(len(notifiers), 1)
        self.assertTrue(notifiers[0].send({"title": "t", "message": "m"}))


if __name__ == "__main__":
    unittest.main()

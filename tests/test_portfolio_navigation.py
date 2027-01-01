"""Offline link checks for the public portfolio source and demo entry points."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
REPO_PREFIX = "/Eyosi47/gpu-cluster-health-lab"
REPO_URL = "https://github.com" + REPO_PREFIX


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])


def heading_slugs(path):
    # The demo-linked headings are plain Markdown ATX headings. This covers
    # their GitHub anchors without depending on the network or a Markdown library.
    headings = re.findall(r"^#{1,6}\s+(.+?)\s*$", path.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}


def local_repo_path(url):
    """Resolve only links to the current repository's main branch."""
    parsed = urlsplit(url)
    if parsed.netloc != "github.com":
        return None
    if parsed.path.rstrip("/") == REPO_PREFIX:
        return ROOT / "README.md"
    for kind in ("blob", "tree"):
        prefix = REPO_PREFIX + "/" + kind + "/main/"
        if parsed.path.startswith(prefix):
            path = (ROOT / unquote(parsed.path[len(prefix):])).resolve()
            if not path.is_relative_to(ROOT):
                raise ValueError("repository path escapes root")
            return path / "README.md" if path.is_dir() else path
    if parsed.path.startswith(REPO_PREFIX + "/"):
        raise ValueError("unexpected current-repository link")
    return None


class PortfolioNavigationTests(unittest.TestCase):
    def setUp(self):
        self.page = Page()
        self.page.feed((ROOT / "index.html").read_text(encoding="utf-8"))

    def test_internal_anchors_resolve_and_ids_are_unique(self):
        self.assertEqual([value for value, count in Counter(self.page.ids).items() if count > 1], [])
        for href in self.page.links:
            if href.startswith("#"):
                with self.subTest(href=href):
                    self.assertIn(href[1:], self.page.ids)

    def test_project_links_and_markdown_anchors_resolve(self):
        count = 0
        for href in self.page.links:
            path = local_repo_path(href)
            if path is None:
                continue
            count += 1
            with self.subTest(href=href):
                self.assertTrue(path.is_file(), str(path))
                fragment = urlsplit(href).fragment
                if fragment:
                    self.assertEqual(path.suffix, ".md")
                    self.assertIn(fragment, heading_slugs(path))
        self.assertGreaterEqual(count, 10)

    def test_recruiter_links_include_recent_existing_demos(self):
        expected = {
            REPO_URL + "#verify-the-existing-labs",
            REPO_URL + "/blob/main/monitoring/README.md#walk-through-four-states",
            REPO_URL + "/blob/main/monitoring/README.md#detect-a-missing-scrape-target",
            REPO_URL + "/blob/main/monitoring/README.md#read-the-signals-first",
            REPO_URL + "/tree/main/network-ipam#check-overlaps-before-connecting-routing-scopes",
            REPO_URL + "/tree/main/network-ipam#validate-transit-route-intent",
            REPO_URL + "/tree/main/recovery-handoff#check-the-approved-backup-not-just-consistent-evidence",
            REPO_URL + "/tree/main/infrastructure-telemetry#when-event-identities-disagree",
            "https://github.com/Eyosi47/cloud-security-lab/tree/main/security-group-review#review-a-proposed-change",
        }
        self.assertTrue(expected.issubset(self.page.links), expected.difference(self.page.links))

    def test_runbook_entry_points_resolve(self):
        runbook = ROOT / "monitoring/README.md"
        headings = heading_slugs(runbook)
        for anchor in ("read-the-signals-first", "walk-through-four-states", "detect-a-missing-scrape-target"):
            self.assertIn(anchor, headings)
        self.assertIn("verify-the-existing-labs", heading_slugs(ROOT / "README.md"))
        self.assertIn("../README.md#verify-the-existing-labs", runbook.read_text(encoding="utf-8"))

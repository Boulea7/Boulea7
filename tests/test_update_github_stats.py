import io
import json
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from scripts import profile_stats as api
from scripts import update_github_stats as stats


LOGIN = "Boulea7"
START = date(2026, 1, 1)
END = date(2026, 1, 2)
BASE = "https://raw.githubusercontent.com/Boulea7/Boulea7/main/assets/github-stats"
IMAGE = (f'<source srcset="{BASE}-dark.svg"><source srcset="{BASE}-light.svg">'
         f'<img src="{BASE}-light.svg" alt="GitHub stats" width="420" />')


def repositories(ids, total, cursor=None):
    return {"user": {"repositories": {
        "nodes": [{"id": i, "stargazerCount": 3} for i in ids], "totalCount": total,
        "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor},
    }}}


class OverviewTests(unittest.TestCase):
    @patch.object(stats, "supplement", return_value=dict(stars=4, commits=320, prs=25, issues=43))
    @patch.object(stats, "public_commits", return_value=2)
    def test_public_search_and_star_pagination(self, commits, supplement):
        pages = [{"prs": {"issueCount": 1620}, "issues": {"issueCount": 0}},
                 repositories(["a"], 2, "more"), repositories(["b"], 2)]
        with patch.object(stats, "run_query", side_effect=[{"data": d} for d in pages]) as query:
            self.assertEqual(stats.fetch_statistics(LOGIN, "test", END),
                             stats.GitHubStats(10, 322, 1645, 43))
        filters = query.call_args_list[0].args[1]
        self.assertEqual(filters["prs"], "author:Boulea7 is:public is:pr")
        self.assertEqual(filters["issues"], "author:Boulea7 is:public is:issue")
        self.assertIn("privacy:PUBLIC, isFork:false, ownerAffiliations:[OWNER]", api.REPOSITORIES)
        self.assertEqual(query.call_args_list[2].args[1]["after"], "more")

    def test_missing_duplicate_or_unstable_repositories_are_rejected(self):
        for pages in ([repositories(["a"], 2)], [repositories(["a", "a"], 2)],
                      [repositories(["a"], 2, "next"), repositories(["b"], 3)],
                      [repositories(["a"], 3, "next"), repositories(["b"], 3, "next")]):
            with self.assertRaises(stats.StatisticsError):
                api.original_repositories(Mock(side_effect=pages), LOGIN)

    @patch.object(api.time, "sleep")
    @patch.object(api.urllib.request, "urlopen")
    def test_use_public_author_date_totals_only_after_complete_search(self, urlopen, sleep):
        def response(incomplete):
            return io.BytesIO(json.dumps({"incomplete_results": incomplete, "total_count": 67}).encode())
        urlopen.side_effect = [response(True), response(False)]
        self.assertEqual(api.public_commits("test", LOGIN, 2026), 67)
        self.assertIn("author-date%3A2026-01-01..2026-12-31", urlopen.call_args.args[0].full_url)
        self.assertIn("is%3Apublic", urlopen.call_args.args[0].full_url)
        urlopen.side_effect = [response(True) for _ in range(3)]
        with self.assertRaises(api.StatisticsError):
            api.public_commits("test", LOGIN, 2026)

    def test_incomplete_data_cannot_change_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            readme = root / "README.md"
            readme.write_text(IMAGE)
            with patch.object(stats, "run_query", return_value={"errors": [{"type": "INTERNAL"}]}):
                with self.assertRaises(stats.StatisticsError):
                    stats.update_profile(root, LOGIN, "test")
            self.assertEqual(readme.read_text(), IMAGE)
            self.assertEqual(list((root / "assets").iterdir()), [])

    @patch.object(stats, "fetch_statistics", return_value=stats.GitHubStats(100, 42826, 8206, 534))
    def test_rendering_is_repeatable_and_changes_year(self, fetch):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            readme = root / "README.md"
            readme.write_text(IMAGE)
            for day in (START, START, date(2027, 1, 1)):
                result = stats.update_profile(root, LOGIN, "test", snapshot_date=day)
                description = stats.description(result, day)
                unversioned, count = re.subn(r"\?v=[0-9a-f]{12}", "", readme.read_text())
                self.assertEqual(count, 3)
                self.assertEqual(unversioned, IMAGE.replace("GitHub stats", description))
                for theme, color in (("light", "#0969DA"), ("dark", "#58A6FF")):
                    svg = (root / f"assets/github-stats-{theme}.svg").read_text()
                    ElementTree.fromstring(svg)
                    for value in (description, color, "42,826", f"Commits in {day.year}"):
                        self.assertIn(value, svg)
            readme.write_text(IMAGE * 2)
            with self.assertRaises(stats.StatisticsError):
                stats.update_profile(root, LOGIN, "test")


if __name__ == "__main__":
    unittest.main()

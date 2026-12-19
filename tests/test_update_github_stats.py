import os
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


def commits(*visibilities, expected=None):
    return {"user": {"contributionsCollection": {
        "totalRepositoriesWithContributedCommits": len(visibilities) if expected is None else expected,
        "totalCommitContributions": len(visibilities) * 2,
        "groups": [{
            "repository": {"id": str(i), "visibility": visibility},
            "contributions": {"nodes": [{"commitCount": 2}], "pageInfo": {"hasNextPage": False}},
        } for i, visibility in enumerate(visibilities)],
    }}}


class OverviewTests(unittest.TestCase):
    def test_public_search_and_star_pagination(self):
        pages = [{"prs": {"issueCount": 1620}, "issues": {"issueCount": 0}},
                 repositories(["a"], 2, "more"), repositories(["b"], 2),
                 commits("PUBLIC", "PRIVATE", "INTERNAL")]
        with patch.object(stats, "run_query", side_effect=[{"data": d} for d in pages]) as query:
            self.assertEqual(stats.fetch_statistics(LOGIN, "test", END),
                             stats.GitHubStats(6, 2, 1620, 0))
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

    def test_large_or_expensive_commit_windows_split_without_overlap(self):
        for first in (commits(expected=101), stats.QueryLimitError("expensive")):
            fetch = Mock(side_effect=[first, commits("PUBLIC"), commits("PUBLIC", "PUBLIC")])
            self.assertEqual(stats.commit_count(fetch, LOGIN, START, END), 6)
            self.assertEqual(fetch.call_args_list[1].kwargs["to"], "2026-01-01T23:59:59Z")
            self.assertEqual(fetch.call_args_list[2].kwargs["from"], "2026-01-02T00:00:00Z")

    @patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_REPOSITORY="Boulea7/Boulea7")
    def test_only_public_profile_actions_can_use_ungrouped_totals(self):
        overflow = commits(*(["PUBLIC"] * 100), expected=102)
        overflow["user"]["contributionsCollection"]["totalCommitContributions"] = 210
        context = {"viewer": {"login": "github-actions[bot]"}, "repository": {"visibility": "PUBLIC"}}
        fetch = Mock(side_effect=[overflow, context])
        self.assertEqual(stats.commit_count(fetch, LOGIN, START, START), 210)
        context["viewer"]["login"] = LOGIN
        with self.assertRaises(stats.StatisticsError):
            stats.commit_count(Mock(side_effect=[overflow, context]), LOGIN, START, START)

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
        with self.assertRaises(stats.StatisticsError):
            stats.commit_count(Mock(return_value=commits("PUBLIC", expected=2)), LOGIN, START, END)

    @patch.object(stats, "fetch_statistics", return_value=stats.GitHubStats(100, 4602, 1606, 234))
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
                    for value in (description, color, "4,602", f"Commits in {day.year}"):
                        self.assertIn(value, svg)
            readme.write_text(IMAGE * 2)
            with self.assertRaises(stats.StatisticsError):
                stats.update_profile(root, LOGIN, "test")


if __name__ == "__main__":
    unittest.main()

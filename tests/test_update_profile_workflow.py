import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import update_annual_contributions as stats


ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
START = date(2026, 1, 1)
END = date(2026, 1, 2)


def render(content, year, n, lower=False):
    return stats.render_readme(content, year, n, lower, calendar=48999, private_date=f"{year}-01-01")


def repo(i, visibility="PUBLIC"):
    return {"id": str(i), "visibility": visibility}


def groups(repos, total=None):
    return {"total": len(repos) if total is None else total,
            "groups": [{"repository": item} for item in repos]}


def issues_page(repos, cursor=None, total=None):
    return {"issueContributions": {
        "totalCount": len(repos) if total is None else total,
        "nodes": [{"issue": {"repository": item}} for item in repos],
        "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}}


class AnnualWorkflowTests(unittest.TestCase):
    def test_truncated_year_recovers_repositories_and_counts_public_ids_once(self):
        first = [repo(i) for i in range(100)]
        last = [repo(99), repo(100)]
        fetch = Mock(side_effect=[
            groups(first, total=101), groups(first), groups(last),
            groups([repo(0), repo("private", "PRIVATE"), repo("internal", "INTERNAL")]),
            groups([]), groups([]),
        ])
        self.assertEqual(stats.public_repository_count(fetch, END, {"100", "new"}), (102, False))
        self.assertEqual([call.args[:2] for call in fetch.call_args_list[:3]],
                         [(START, END), (START, START), (END, END)])

    def test_originals_use_public_non_fork_listing_and_utc_creation_dates(self):
        rows = [
            {"id": "old", "createdAt": "2025-12-31T23:59:59Z"},
            {"id": "new", "createdAt": "2026-01-01T00:00:00Z"},
        ]
        page = {"totalCount": 2, "nodes": rows, "pageInfo": {"hasNextPage": False}}
        with patch.object(stats, "run_query", return_value={
                "data": {"user": {"repositories": page}}}) as query:
            self.assertEqual(stats.new_originals("test", "Boulea7", END), {"new"})
        self.assertIn("privacy:PUBLIC, isFork:false", query.call_args.kwargs["query"])

    def test_partial_subranges_cannot_publish_an_undercount(self):
        first = [repo(i) for i in range(100)]
        fetch = Mock(side_effect=[groups(first, total=101), groups(first), groups(first)])
        with self.assertRaisesRegex(stats.StatisticsError, "Incomplete"):
            stats.grouped_repositories(fetch, stats.GROUPS[0], START, END)

    def test_daily_commit_limit_is_explicit_and_can_recover_across_windows(self):
        first = [repo(i) for i in range(100)]
        end = date(2026, 2, 26)
        total = stats.GROUPS[0][0]

        def fetch(start, stop, fields, **kwargs):
            if fields == total:
                return {total: 101}
            if total in fields:
                return groups(first, 101) if start == end else groups([repo(previous)])
            return groups([])

        for previous, expected in [(0, (100, True)), (100, (101, False))]:
            self.assertEqual(stats.public_repository_count(fetch, end), expected)
        updated = render(README, 2026, 100, True)
        self.assertIn("Active in at least <strong>100 repositories", updated)
        self.assertNotIn("at least", render(updated, 2026, 101))

    def test_truncated_below_cap_is_an_error(self):
        fetch = Mock(return_value=groups([repo(i) for i in range(99)], total=101))
        with self.assertRaisesRegex(stats.StatisticsError, "Incomplete"):
            stats.grouped_repositories(fetch, stats.GROUPS[0], START, START)

    def test_resource_limit_splits_dates_or_halves_page_size(self):
        fetch = Mock(side_effect=[stats.QueryLimitError(), groups([repo(1)]), groups([repo(2)])])
        result, capped = stats.grouped_repositories(fetch, stats.GROUPS[0], START, END)
        self.assertEqual(set(result), {"1", "2"})
        self.assertFalse(capped)
        fetch = Mock(side_effect=[issues_page([repo(1)], "next", 2), stats.QueryLimitError(),
                                  issues_page([repo(2)], total=2)])
        self.assertEqual(len(stats.paged_repositories(fetch, "issueContributions", START, END)), 2)
        self.assertIn("first:50", fetch.call_args.args[2])
        self.assertEqual(fetch.call_args.kwargs["variables"], {"after": "next"})

    def test_single_day_290_pr_repositories(self):
        repos = [repo(i) for i in range(290)]
        records = repos + repos[:100]
        pages = [{"pullRequestContributions": {
            "totalCount": len(records),
            "nodes": [{"pullRequest": {"repository": item}} for item in records[i:i+100]],
            "pageInfo": {"hasNextPage": i < 300, "endCursor": str(i)}}}
            for i in range(0, 390, 100)]
        fetch = Mock(side_effect=[groups(repos[:100], 290), *pages])
        result, capped = stats.grouped_repositories(fetch, stats.GROUPS[2], START, START)
        self.assertEqual(len(result), 290)
        self.assertFalse(capped)

    def test_single_day_overflow_uses_the_paginated_issue_connection(self):
        all_repos = [repo(i) for i in range(101)]
        def issues(repos, cursor=None):
            return {"issueContributions": {
                "totalCount": 101,
                "nodes": [{"issue": {"repository": item}} for item in repos],
                "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}}
        fetch = Mock(side_effect=[groups(all_repos[:100], total=101),
                                  issues(all_repos[:100], "next"), issues(all_repos[100:])])
        result, capped = stats.grouped_repositories(fetch, stats.GROUPS[1], START, START)
        self.assertFalse(capped)
        self.assertEqual(len(result), 101)

    def test_incomplete_issue_pages_abort(self):
        for pages in ([issues_page([repo(1)], total=2)], [issues_page([repo(1)], total=0)],
                      [issues_page([], "next", 2)],
                      [issues_page([repo(1)], "next", 2), issues_page([repo(2)], total=3)]):
            with self.subTest(pages=pages), self.assertRaises(stats.StatisticsError):
                stats.paged_repositories(Mock(side_effect=pages), "issueContributions", START, END)

    def test_missing_or_duplicate_anchor_aborts(self):
        for old in ("unrelated", README + README):
            with self.assertRaises(stats.StatisticsError):
                render(old, 2026, 5)

    def test_repeated_cursor_aborts(self):
        with self.assertRaisesRegex(stats.StatisticsError, "did not advance"):
            stats.paged_repositories(Mock(return_value=issues_page([repo(1)], "same", 3)),
                                     "issueContributions", START, END)

    def test_iteration_limit_aborts(self):
        fetch = Mock(side_effect=[issues_page([repo(i)], str(i), 1001) for i in range(1000)])
        with self.assertRaisesRegex(stats.StatisticsError, "safety limit"):
            stats.paged_repositories(fetch, "issueContributions", START, END)

    def test_legacy_badge_migrates_on_first_refresh(self):
        legacy = ('<img src="https://img.shields.io/badge/Contributed%20to%20%282025%29-'
                  '306%20repos-D4A017?style=flat-square" alt="Contributed to 306 repositories in 2025" />')
        readme = stats.ACTIVITY_LINE.sub(lambda _: legacy, README)
        updated = render(readme, 2026, 303)
        self.assertIn("303 repositories</strong>", updated)
        self.assertNotIn(legacy, updated)

    def test_empty_year_and_rollover(self):
        fetch = Mock(side_effect=[groups([])] * 4)
        self.assertEqual(stats.public_repository_count(fetch, START), (0, False))
        updated = render(README, 2027, 0)
        self.assertIn("Active in <strong>0 repositories</strong>", updated)
        self.assertIn("48,999 contributions</strong> in 2027", updated)
        self.assertIn("Private counts as of 2027-01-01 UTC", updated)
        self.assertEqual(stats.ACTIVITY_LINE.sub("", updated), stats.ACTIVITY_LINE.sub("", README))
        self.assertEqual(render(updated, 2027, 0), updated)


if __name__ == "__main__":
    unittest.main()

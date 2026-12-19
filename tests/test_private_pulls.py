import unittest
from datetime import date
from unittest.mock import patch

from scripts import private_pulls as pulls


TODAY = date(2026, 12, 19)


def repo(i, owner="org", visibility="private"):
    return dict(id=i, full_name=f"{owner}/r{i}", owner={"login": owner}, visibility=visibility)


def page(*entries):
    data = {}
    for i, (r, total, merged, year) in enumerate(entries):
        node = {"createdAt": f"{year}-01-01T00:00:00Z",
                "repository": {"databaseId": r["id"], "visibility": r["visibility"].upper()}}
        data[f"p{i}"] = {"issueCount": total, "nodes": [node] if total else []}
        data[f"m{i}"] = {"issueCount": merged}
    return {"data": data}


class PrivatePullTests(unittest.TestCase):
    @patch.object(pulls, "run_query")
    def test_owner_visibility_time_and_more_than_1000_merges(self, request):
        rows = [repo(1, "ME"), repo(2), repo(3, "org", "internal"), repo(4)]
        request.return_value = page((rows[0], 4, 3, 2026), (rows[1], 5802, 5432, 2026),
                                    (rows[2], 6, 5, 2025), (rows[3], 0, 0, 2026))
        self.assertEqual(pulls.pull_stats("", "me", TODAY, rows), (5812, 5437, 2, {1, 2}))
        self.assertIn("sort:created-desc", request.call_args.args[1]["p0"])
        self.assertNotIn("org/r2", request.call_args.kwargs["query"])

    @patch.object(pulls, "run_query")
    def test_query_limit_halves_batch(self, request):
        rows = [repo(1), repo(2)]
        request.side_effect = [pulls.QueryLimitError(), page((rows[0], 7, 1, 2026)),
                               page((rows[1], 10, 3, 2026))]
        self.assertEqual(pulls.pull_stats("", "me", TODAY, rows), (17, 4, 2, {1, 2}))

    @patch.object(pulls, "run_query")
    def test_inconsistent_counts_missing_nodes_and_visibility_are_rejected(self, request):
        missing = page((repo(1), 1, 1, 2026))
        missing["data"]["p0"]["nodes"] = []
        for response in [missing, page((repo(1), 1, 2, 2026)), page((repo(2), 2, 0, 2026)),
                         page((repo(1, "org", "public"), 1, 1, 2026))]:
            request.return_value = response
            with self.assertRaises(pulls.StatisticsError):
                pulls.pull_stats("", "me", TODAY, [repo(1)])

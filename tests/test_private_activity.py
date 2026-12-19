import unittest
from datetime import date, datetime
from unittest.mock import patch

from scripts import private_activity as activity


TODAY = date(2026, 12, 19)
NOW = "2026-01-01T00:00:00Z"
OLD = "2025-12-31T23:59:59Z"


def repo(n, created=OLD, owner="tester", fork=False, visibility="private"):
    return {"id": n, "node_id": str(n), "visibility": visibility, "owner": {"login": owner},
            "created_at": created, "fork": fork}


def page(nodes, total=None, cursor=None):
    return {"nodes": nodes, "totalCount": len(nodes) if total is None else total,
            "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}


def viewer(issues, login="Tester"):
    return {"data": {"viewer": {"id": "viewer", "login": login, "issues": page(issues)}}}


def commit(n, yes=True):
    history = {"nodes": [{"__typename": "Commit"}] if yes else []}
    return {"databaseId": n, "visibility": "PRIVATE", "isEmpty": False,
            "defaultBranchRef": {"target": {"history": history}}}


def review(n, stamp, visibility="PRIVATE"):
    return {"repository": {"databaseId": n, "visibility": visibility},
            "reviews": {"nodes": [{"submittedAt": stamp}]}}


class PrivateActivityTests(unittest.TestCase):
    @patch.object(activity, "run_query")
    def test_distinct_repositories_and_scoped_dates(self, query):
        repos = [repo(1, NOW), repo(2), repo(3), repo(4, owner="org", visibility="internal"),
                 repo(5, NOW, fork=True), repo(6, NOW, owner="org"), repo(7), repo(8)]
        issues = [{"createdAt": t, "repository": {"databaseId": i, "visibility": "PRIVATE"}}
                  for i, t in [(2, NOW), (3, NOW), (7, OLD)]]
        query.side_effect = [
            viewer(issues),
            {"data": {"search": page([review(4, NOW, "INTERNAL")])}},
            {"data": {"search": page([review(1, NOW), review(6, OLD), review(99, NOW)])}},
            {"data": {"nodes": [commit(5, False), commit(6, False), commit(7), commit(8, False)]}},
        ]
        self.assertEqual(activity.active_count("", "tester", TODAY, repos, {2}), 5)
        self.assertIn("is:internal", query.call_args_list[1].args[1]["search"])
        self.assertIn("is:private", query.call_args_list[2].args[1]["search"])
        self.assertEqual(query.call_args.args[1]["ids"], ["5", "6", "7", "8"])
        self.assertEqual(query.call_args.args[1]["author"], "viewer")
        self.assertEqual(query.call_args.args[1]["since"], NOW)

    @patch.object(activity, "run_query")
    def test_review_search_splits_a_busy_day_without_gaps_or_duplicate_requests(self, query):
        start = datetime(2026, 1, 1)
        end = datetime(2026, 1, 1, 23, 59, 59)
        replies = [page([review(1, NOW)], 1001, "more")]
        for size in (500, 501):
            for offset in range(0, size, 50):
                cursor = str(offset) if offset + 50 < size else None
                replies.append(page([review(1, NOW)] * min(50, size - offset), size, cursor))
        query.side_effect = [{"data": {"search": reply}} for reply in replies]
        result = activity.review_pages("", "tester", "private", start, end)
        self.assertEqual(sum(map(len, result)), 1001)
        self.assertEqual(query.call_count, len(replies))
        self.assertIn("00:00:00Z..2026-01-01T11:59:59Z", query.call_args_list[1].args[1]["search"])
        self.assertIn("12:00:00Z..2026-01-01T23:59:59Z", query.call_args.args[1]["search"])

    @patch.object(activity, "run_query")
    def test_review_search_rejects_missing_windows_and_irreducible_overflow(self, query):
        start = datetime(2026, 1, 1)
        full = {"data": {"search": page([review(1, NOW)], 1001, "more")}}
        empty = {"data": {"search": page([])}}
        query.side_effect = [full, empty, empty, full]
        for end in (datetime(2026, 1, 1, 0, 0, 1), start):
            with self.assertRaises(activity.StatisticsError):
                list(activity.review_pages("", "tester", "private", start, end))

    @patch.object(activity, "run_query")
    def test_smaller_commit_batches_after_query_limit(self, query):
        query.side_effect = [viewer([]), {"data": {"search": page([])}},
                             activity.QueryLimitError(), {"data": {"nodes": [commit(1)]}},
                             {"data": {"nodes": [commit(2, False)]}}]
        self.assertEqual(activity.active_count("", "tester", TODAY, [repo(1), repo(2)], set()), 1)

    @patch.object(activity, "run_query")
    def test_missing_access_and_changed_identity_fail(self, query):
        for replies in ([viewer([], "other")],
                        [viewer([]), {"data": {"search": page([review(1, NOW, "PUBLIC")])}}],
                        [viewer([]), {"data": {"search": page([])}}, {"data": {"nodes": [None]}}],
                        [viewer([]), {"data": {"search": page([], 4)}}]):
            query.side_effect = replies
            with self.assertRaises(activity.StatisticsError):
                activity.active_count("", "tester", TODAY, [repo(1)], set())

    def test_incomplete_pages_are_rejected(self):
        for replies in ([page([1], 2)], [page([1], 4, "a"), page([2], 4, "a")],
                        [page([1], 2, "a"), page([2], 3, "b")]):
            with self.assertRaises(activity.StatisticsError):
                list(activity.pages(lambda _: replies.pop(0)))


if __name__ == "__main__":
    unittest.main()

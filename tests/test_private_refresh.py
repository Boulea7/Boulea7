import json
import os
import unittest
from datetime import date
from unittest.mock import patch

from scripts import refresh_private_stats as local
from scripts import profile_stats as api


TODAY = date(2026, 12, 19)
SNAPSHOT = dict(date=TODAY.isoformat(), commits=10, prs=15, issues=2, active=3,
                merged=5, external=2, stars=1, calendar=34)


class PrivateRefreshTests(unittest.TestCase):
    @patch.object(local, "gh")
    def test_only_numeric_aggregates_and_date_can_leave_device(self, gh):
        for invalid in [dict(SNAPSHOT, name="sensitive"), dict(SNAPSHOT, stars=True),
                        dict(SNAPSHOT, merged=16), dict(SNAPSHOT, active=-1),
                        dict(SNAPSHOT, date="2026-12-18"), dict(SNAPSHOT, date="2025-12-19"),
                        dict(SNAPSHOT, date="2026-12-20"), dict(SNAPSHOT, commits="10"), {}]:
            with self.assertRaises(api.StatisticsError):
                local.publish(invalid, TODAY)
        gh.assert_not_called()
        local.publish(SNAPSHOT, TODAY)
        self.assertEqual(gh.call_args.args[:3], ("secret", "set", "PROFILE_SUPPLEMENT"))
        self.assertEqual(json.loads(gh.call_args.kwargs["data"]), SNAPSHOT)

    def test_missing_or_stale_year_never_reverts_to_public_only(self):
        for payload in ("", "bad", json.dumps(dict(SNAPSHOT, date="2025-12-31"))):
            with patch.dict(os.environ, PROFILE_SUPPLEMENT=payload):
                with self.assertRaises(api.StatisticsError):
                    api.supplement(TODAY)
        with patch.dict(os.environ, PROFILE_SUPPLEMENT=json.dumps(SNAPSHOT)):
            self.assertEqual(api.supplement(TODAY), SNAPSHOT)

    @patch.object(local, "gh")
    def test_inventory_requires_both_owner_and_organization_access(self, gh):
        private = {"id": 1, "visibility": "private", "owner": {"login": local.LOGIN, "type": "User"}}
        internal = {"id": 2, "visibility": "internal", "owner": {"login": "org", "type": "Organization"}}
        for pages in ([[private]], [[internal]], [[private], [internal, private]]):
            gh.return_value = json.dumps(pages)
            with self.assertRaises(api.StatisticsError):
                local.inventory()
        gh.return_value = json.dumps([[private, {"visibility": "public"}], [internal]])
        self.assertEqual(local.inventory(), [private, internal])

    @patch.object(local, "search_commits")
    def test_private_commit_totals_and_moving_data(self, search):
        search.side_effect = [10, 20, 31, 11, 20, 31]
        self.assertEqual(local.private_commits(2026, False), 20)
        search.side_effect = [5, 10, 18]
        self.assertEqual(local.private_commits(2026, True), 13)
        search.side_effect = [5, 10, 18] * 3
        with self.assertRaises(api.StatisticsError):
            local.private_commits(2026, False)

    @patch.object(local, "run_query")
    def test_global_crosscheck_prevents_silent_partial_results(self, query):
        query.return_value = {"data": {"prs": {"issueCount": 3}, "merged": {"issueCount": 2}}}
        with self.assertRaises(api.StatisticsError):
            local.check_pulls("", [{"visibility": "private"}], 2, 2)
        local.check_pulls("", [{"visibility": "private"}], 3, 2)

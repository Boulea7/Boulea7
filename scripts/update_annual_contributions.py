"""Refresh the current UTC year's repository activity on the profile."""

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.profile_stats import QueryLimitError, StatisticsError, original_repositories, run_query, supplement


GROUPS = (
    ("totalRepositoriesWithContributedCommits", "commitContributionsByRepository", None),
    ("totalRepositoriesWithContributedIssues", "issueContributionsByRepository", "issueContributions"),
    ("totalRepositoriesWithContributedPullRequests", "pullRequestContributionsByRepository", "pullRequestContributions"),
    ("totalRepositoriesWithContributedPullRequestReviews", "pullRequestReviewContributionsByRepository", "pullRequestReviewContributions"),
)
NODE_PARENTS = {
    "issueContributions": "issue",
    "pullRequestContributions": "pullRequest",
    "pullRequestReviewContributions": "pullRequest",
}
ACTIVITY_LINE = re.compile(
    r'<!-- annual-activity -->.*?<!-- /annual-activity -->'
    r'|<img src="https://img\.shields\.io/badge/Contributed%20to%20%28\d{4}%29-'
    r'\d+%20repos-D4A017\?style=flat-square" alt="[^"]*" />',
    re.DOTALL,
)


def fetch_collection(token, login, start, end, fields, *, variables=None):
    args = "$login:String!, $from:DateTime!, $to:DateTime!"
    values = {"login": login, "from": f"{start}T00:00:00Z", "to": f"{end}T23:59:59Z"}
    if variables is not None:
        args += ", $after:String"
        values.update(variables)
    query = (
        "query(" + args + "){user(login:$login){contributionsCollection(from:$from,to:$to){"
        + fields + "}}}"
    )
    response = run_query(token, values, query=query)
    if "errors" in response:
        raise StatisticsError("GitHub rejected the annual contribution query.")
    return response["data"]["user"]["contributionsCollection"]


def repository_map(nodes):
    result = {}
    for repo in nodes:
        if not repo["id"] or repo["visibility"] not in {"PUBLIC", "PRIVATE", "INTERNAL"}:
            raise StatisticsError("Incomplete repository identity or visibility.")
        result[repo["id"]] = repo["visibility"]
    return result


def paged_repositories(fetch, connection, start, end):
    parent_key = NODE_PARENTS[connection]
    node_fields = parent_key + " { repository { id visibility } }"
    repos = {}
    after = None
    seen = set()
    expected = None
    received = 0
    size = 100
    for _ in range(1000):
        fields = (
            f"{connection}(first:{size}, after:$after) {{ totalCount nodes {{ {node_fields} }} "
            "pageInfo { hasNextPage endCursor } }"
        )
        try:
            page = fetch(start, end, fields, variables={"after": after})[connection]
        except QueryLimitError:
            if size == 1:
                raise
            size //= 2
            continue

        total = page["totalCount"]
        if type(total) is not int or total < 0 or (expected is not None and total != expected):
            raise StatisticsError(f"Invalid or changing {connection} total.")
        expected = total
        nodes = page["nodes"]
        info = page["pageInfo"]
        received += len(nodes)
        if (len(nodes) > size or received > total or info["hasNextPage"] is not (received < total)
                or (not nodes and total)):
            raise StatisticsError(f"Incomplete {connection} pagination.")
        repos.update(repository_map(node[parent_key]["repository"] for node in nodes))
        if not info["hasNextPage"]:
            return repos
        after = info["endCursor"]
        if not isinstance(after, str) or not after or after in seen:
            raise StatisticsError("Annual contribution pagination cursor did not advance.")
        seen.add(after)
    raise StatisticsError("Annual contribution pagination exceeded its safety limit.")


def grouped_repositories(fetch, group, start, end):
    total_field, list_field, connection = group
    fields = f"total:{total_field} groups:{list_field}(maxRepositories:100) {{ repository {{ id visibility }} }}"
    repos = {}
    try:
        page = fetch(start, end, fields)
    except QueryLimitError:
        if start == end and not connection:
            raise
        total = None
    else:
        total = page["total"]
        if type(total) is not int or total < 0:
            raise StatisticsError(f"Invalid {total_field}.")
        repos = repository_map(item["repository"] for item in page["groups"])
        if len(repos) == total:
            return repos, False
        if len(repos) != 100 or total < 100:
            raise StatisticsError(f"Incomplete {list_field} for {start} through {end}.")

    # GitHub groups by calendar day, so sub-day splits cannot recover missing commits.
    if start < end:
        middle = start + timedelta(days=(end - start).days // 2)
        left, left_capped = grouped_repositories(fetch, group, start, middle)
        right, right_capped = grouped_repositories(fetch, group, middle + timedelta(days=1), end)
        capped = left_capped or right_capped
        if not capped:
            repos = {}
        repos.update(left)
        repos.update(right)
    elif connection:
        repos = paged_repositories(fetch, connection, start, end)
        capped = False
    else:
        # Only the confirmed 100-entry daily commit cap permits a lower bound.
        return repos, True

    if total is not None:
        if len(repos) == total:
            return repos, False
        if not capped or len(repos) > total:
            raise StatisticsError(f"Incomplete {list_field} for {start} through {end}.")
    return repos, capped


def new_originals(token, login, today):
    # repositoryContributions includes fork-only copies and can stop at 101
    # even with pagination. The owner listing has independent page totals.
    def fetch(query, **variables):
        return run_query(token, variables, query=query)["data"]

    repos = original_repositories(fetch, login)
    return {repo_id for repo_id, node in repos.items()
            if today.replace(month=1, day=1) <= datetime.fromisoformat(
                node["createdAt"].replace("Z", "+00:00")).date() <= today}


def public_repository_count(fetch, today, originals=()):
    # Keep each request small even before GitHub starts returning resource errors.
    start = today.replace(month=1, day=1)
    repos = dict.fromkeys(originals, "PUBLIC")
    commits = set()
    lower_bound = False
    while start <= today:
        end = min(start + timedelta(days=55), today)
        for group in GROUPS:
            grouped, capped = grouped_repositories(fetch, group, start, end)
            repos.update(grouped)
            if not group[2]:
                commits.update(grouped)
                lower_bound |= capped
        start = end + timedelta(days=1)
    if lower_bound:
        # Other dates can supply every missing commit repository ID.
        field = GROUPS[0][0]
        try:
            total = fetch(today.replace(month=1, day=1), today, field)[field]
        except QueryLimitError:
            pass
        else:
            if type(total) is not int or total < len(commits):
                raise StatisticsError("Inconsistent annual commit repository total.")
            lower_bound = len(commits) < total
    return sum(visibility == "PUBLIC" for visibility in repos.values()), lower_bound


def render_readme(content, year, count, is_lower_bound=False, *, calendar, private_date):
    qualifier = "at least " if is_lower_bound else ""
    activity = (
        f'<!-- annual-activity --><strong>{calendar:,} contributions</strong> in {year} · '
        f'Active in {qualifier}<strong>{count:,} repositories</strong><br>\n'
        f'<sub>Includes private and organization activity · Private counts as of {private_date} UTC · '
        '<a href="https://github.com/Boulea7/Boulea7/blob/main/docs/profile-stats.md">What counts</a>'
        '</sub><!-- /annual-activity -->'
    )
    content, n = ACTIVITY_LINE.subn(activity, content)
    if n != 1:
        raise StatisticsError("Expected exactly one annual repository activity line.")

    return content


def main():
    today = datetime.now(timezone.utc).date()
    login = os.environ["GITHUB_LOGIN"]
    token = os.environ["GITHUB_TOKEN"]
    path = Path(__file__).resolve().parents[1] / "README.md"

    def fetch(start, end, fields, **kwargs):
        return fetch_collection(token, login, start, end, fields, **kwargs)

    extra = supplement(today)
    count, lower_bound = public_repository_count(fetch, today, new_originals(token, login, today))
    count += extra["active"]
    if lower_bound:
        print("::warning::GitHub capped a single day's commit repository list at 100. "
              "Annual activity is a lower bound.")
    content = path.read_text(encoding="utf-8")
    updated = render_readme(content, today.year, count, lower_bound,
                            calendar=extra["calendar"], private_date=extra["date"])
    if updated != content:
        path.write_text(updated, encoding="utf-8")
    qualifier = "at least " if lower_bound else ""
    print(f"Active in {qualifier}{count} repositories in {today.year}.")


if __name__ == "__main__":
    try:
        main()
    except (StatisticsError, KeyError, TypeError, ValueError, OSError) as error:
        sys.exit(f"Annual contribution update failed: {error}")

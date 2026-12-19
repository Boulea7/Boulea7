"""Generate the public GitHub overview from verified API results."""

import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.profile_stats import (
    QueryLimitError, StatisticsError, count, original_repositories, require_string, run_query, write_card,
)


AUTHORED = """
query($prs:String!, $issues:String!) {
  prs:search(type:ISSUE, query:$prs, first:1) { issueCount }
  issues:search(type:ISSUE, query:$issues, first:1) { issueCount }
}
"""
COMMITS = """
query($login:String!, $from:DateTime!, $to:DateTime!) {
  user(login:$login) {
    contributionsCollection(from:$from, to:$to) {
      totalCommitContributions
      totalRepositoriesWithContributedCommits
      groups:commitContributionsByRepository(maxRepositories:100) {
        repository { id visibility }
        contributions(first:60) { nodes { commitCount } pageInfo { hasNextPage } }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class GitHubStats:
    stars: int
    commits: int
    prs: int
    issues: int


def commit_count(fetch, login, start, end):
    try:
        data = fetch(COMMITS, login=login, **{
            "from": f"{start}T00:00:00Z", "to": f"{end}T23:59:59Z",
        })["user"]["contributionsCollection"]
    except QueryLimitError:
        if start == end:
            raise
        data = None
    expected = count(data["totalRepositoriesWithContributedCommits"]) if data else None
    if expected is None or expected > 100:
        if start < end:
            middle = start + (end - start) // 2
            return (commit_count(fetch, login, start, middle)
                    + commit_count(fetch, login, middle + timedelta(days=1), end))
        # Only the public profile's own Actions token can safely use the
        # ungrouped total when a day exceeds GitHub's repository limit.
        if (os.getenv("GITHUB_ACTIONS") == "true"
                and os.getenv("GITHUB_REPOSITORY") == f"{login}/{login}"):
            context = fetch("""query($login:String!) {
              viewer { login }
              repository(owner:$login, name:$login) { visibility }
            }""", login=login)
            if (context["viewer"]["login"] == "github-actions[bot]"
                    and context["repository"]["visibility"] == "PUBLIC"):
                return count(data["totalCommitContributions"])
        raise StatisticsError(f"Cannot verify public commit counts for {start}.")

    # A developer token may see private repositories that Actions cannot.
    seen = set()
    public = total = 0
    for group in data["groups"]:
        repo = group["repository"]
        seen.add(require_string(repo["id"], "repository ID"))
        commits = group["contributions"]
        if commits["pageInfo"]["hasNextPage"] is not False:
            raise StatisticsError("Incomplete daily commit counts.")
        subtotal = sum(count(node["commitCount"]) for node in commits["nodes"])
        total += subtotal
        if repo["visibility"] == "PUBLIC":
            public += subtotal
        elif repo["visibility"] not in ("INTERNAL", "PRIVATE"):
            raise StatisticsError("Unknown repository visibility.")
    if (len(seen) != expected or len(data["groups"]) != expected
            or total != count(data["totalCommitContributions"])):
        raise StatisticsError(f"Incomplete commit data for {start} through {end}.")
    return public


def fetch_statistics(login, token, today):
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,39}", login):
        raise StatisticsError("Invalid GitHub login.")

    def fetch(query, **variables):
        payload = run_query(token, variables, query=query)
        if "errors" in payload:
            raise StatisticsError("GitHub rejected the stats query.")
        return payload["data"]

    query = f"author:{login} is:public"
    authored = fetch(AUTHORED, prs=query + " is:pr", issues=query + " is:issue")
    repos = original_repositories(fetch, login)
    stars = sum(count(node["stargazerCount"]) for node in repos.values())
    commits = 0
    # Each repository contributes at most one entry per UTC date.
    start = today.replace(month=1, day=1)
    while start <= today:
        end = min(start + timedelta(days=59), today)
        commits += commit_count(fetch, login, start, end)
        start = end + timedelta(days=1)
    return GitHubStats(stars, commits, count(authored["prs"]["issueCount"]),
                       count(authored["issues"]["issueCount"]))


def description(stats, today):
    return (f"Public GitHub stats on {today} (UTC). {stats.stars:,} stars, "
            f"{stats.commits:,} commits in {today.year}, {stats.prs:,} pull requests "
            f"and {stats.issues:,} issues opened all time.")


def render_svg(stats, today, *, dark=False):
    accent, text = ("#58A6FF", "#8B949E") if dark else ("#0969DA", "#57606A")
    metrics = (
        (18, stats.stars, "Stars"), (108, stats.commits, f"Commits in {today.year}"),
        (218, stats.prs, "Pull requests"), (324, stats.issues, "Issues"),
    )
    size = min(32, 140 // max(len(f"{value:,}") for _, value, _ in metrics))
    columns = []
    for x, value, label in metrics:
        number = f"{value:,}"
        columns.append(f'    <text x="{x}" y="76" fill="{accent}" font-size="{size}" font-weight="600">{number}</text>')
        columns.append(f'    <text x="{x}" y="103">{label}</text>')
    values = "\n".join(columns)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="420" height="170" viewBox="0 0 420 170" role="img" aria-labelledby="title description">
  <title id="title">GitHub stats</title>
  <desc id="description">{description(stats, today)}</desc>
  <g font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif" font-size="12" fill="{text}">
{values}
    <text x="18" y="146" font-size="11">Public GitHub activity · Snapshot: {today}</text>
  </g>
</svg>
'''


def update_profile(root, login, token, *, snapshot_date=None):
    today = snapshot_date or datetime.now(timezone.utc).date()
    stats = fetch_statistics(login, token, today)
    write_card(root, login, "github-stats", description(stats, today),
               render_svg(stats, today), render_svg(stats, today, dark=True))
    return stats


if __name__ == "__main__":
    try:
        result = update_profile(Path(__file__).resolve().parents[1],
                                os.environ["GITHUB_LOGIN"], os.environ["GITHUB_TOKEN"])
        print(result)
    except (StatisticsError, KeyError, TypeError, OSError) as error:
        sys.exit(f"GitHub stats update failed: {error}")

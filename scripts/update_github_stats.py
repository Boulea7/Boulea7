"""Generate the GitHub overview from verified API results."""

import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from scripts.profile_stats import (
    StatisticsError, count, original_repositories, public_commits, run_query, supplement, write_card,
)


AUTHORED = """
query($prs:String!, $issues:String!) {
  prs:search(type:ISSUE, query:$prs, first:1) { issueCount }
  issues:search(type:ISSUE, query:$issues, first:1) { issueCount }
}
"""


@dataclass(frozen=True)
class GitHubStats:
    stars: int
    commits: int
    prs: int
    issues: int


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
    commits = public_commits(token, login, today.year)
    extra = supplement(today)
    return GitHubStats(stars + extra["stars"], commits + extra["commits"],
                       count(authored["prs"]["issueCount"]) + extra["prs"],
                       count(authored["issues"]["issueCount"]) + extra["issues"])


def description(stats, today):
    return (f"GitHub stats including private and organization activity on {today} (UTC). {stats.stars:,} stars, "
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
    <text x="18" y="146" font-size="11">GitHub activity · Snapshot: {today}</text>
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

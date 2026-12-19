"""Compute non-public increments on the owner's Mac. Upload counts only."""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

from scripts.private_activity import active_count
from scripts.private_pulls import pull_stats
from scripts.profile_stats import StatisticsError, count, run_query, validate_supplement


LOGIN = "Boulea7"
REPOSITORY = f"{LOGIN}/{LOGIN}"
SECRET = "PROFILE_SUPPLEMENT"
ISSUES = """
query($all:String!, $public:String!, $start:DateTime!, $end:DateTime!) {
  viewer {
    login
    contributionsCollection(from:$start, to:$end) {
      contributionCalendar { totalContributions }
    }
  }
  all:search(type:ISSUE, query:$all, first:1) { issueCount }
  public:search(type:ISSUE, query:$public, first:1) { issueCount }
}
"""


def gh(*args, data=None):
    # Never forward CLI output or arguments to service logs.
    result = subprocess.run(["gh", *args], input=data, capture_output=True, timeout=240)
    if result.returncode:
        raise StatisticsError("GitHub CLI request failed.")
    return result.stdout


def inventory():
    # Include internal repositories even if the private filter omits them.
    endpoint = ("user/repos?per_page=100&affiliation=owner,collaborator,organization_member"
                "&sort=full_name&direction=asc")
    pages = json.loads(gh("api", "--hostname", "github.com", "--paginate", "--slurp", endpoint))
    repos = {}
    for page in pages:
        for repo in page:
            if repo["visibility"] == "public":
                continue
            if repo["visibility"] not in ("private", "internal") or repo["id"] in repos:
                raise StatisticsError("Invalid or duplicate repository in inventory.")
            repos[repo["id"]] = repo
    if (not any(r["owner"]["login"] == LOGIN for r in repos.values())
            or not any(r["owner"]["type"] == "Organization" for r in repos.values())):
        raise StatisticsError("Owner or organization repository access is missing.")
    return list(repos.values())


def search_commits(year, scope):
    q = f"author:{LOGIN} author-date:{year}-01-01..{year}-12-31 {scope}".strip()
    for attempt in range(3):
        result = json.loads(gh("api", "--hostname", "github.com", "-X", "GET",
                               "search/commits", "-f", f"q={q}", "-F", "per_page=1"))
        if result.get("incomplete_results") is False:
            return count(result["total_count"])
        time.sleep(2 ** attempt)
    raise StatisticsError("Incomplete commit search.")


def private_commits(year, has_internal):
    # Commit search does not support -is:public or is:internal.
    for _ in range(3):
        public = search_commits(year, "is:public")
        private = search_commits(year, "is:private")
        total = search_commits(year, "")
        if public + private == total or (has_internal and public + private < total):
            return total - public
    raise StatisticsError("Commit search totals changed during collection.")


def check_pulls(token, repos, prs, merged):
    query = """query($all:String!, $merged:String!) {
      prs:search(type:ISSUE, query:$all, first:1) { issueCount }
      merged:search(type:ISSUE, query:$merged, first:1) { issueCount }
    }"""
    all_prs = all_merged = 0
    for visibility in sorted({repo["visibility"] for repo in repos}):
        base = f"author:{LOGIN} is:pr is:{visibility}"
        variables = {"all": base, "merged": f"{base} is:merged -user:{LOGIN}"}
        data = run_query(token, variables, query=query)["data"]
        all_prs += count(data["prs"]["issueCount"])
        all_merged += count(data["merged"]["issueCount"])
    if (prs, merged) != (all_prs, all_merged):
        raise StatisticsError("Non-public PR counts changed or the inventory is incomplete.")


def collect(today):
    token = gh("auth", "token", "--hostname", "github.com").decode().strip()
    q = f"author:{LOGIN} is:issue"
    variables = {"all": q, "public": q + " is:public",
                 "start": f"{today.year}-01-01T00:00:00Z", "end": f"{today.year}-12-31T23:59:59Z"}
    issues = run_query(token, variables, query=ISSUES)["data"]
    calendar = count(issues["viewer"]["contributionsCollection"]["contributionCalendar"]["totalContributions"])
    if issues["viewer"]["login"] != LOGIN:
        raise StatisticsError("Unexpected GitHub account.")
    issue_count = count(count(issues["all"]["issueCount"]) - count(issues["public"]["issueCount"]))
    repos = inventory()
    stars = sum(count(r["stargazers_count"]) for r in repos
                if not r["fork"] and r["owner"]["login"].casefold() == LOGIN.casefold())
    commits = private_commits(today.year, any(r["visibility"] == "internal" for r in repos))
    print("Repository and commit checks passed.", flush=True)
    prs, merged, external, authored = pull_stats(token, LOGIN, today, repos)
    check_pulls(token, repos, prs, merged)
    print("Pull request checks passed.", flush=True)
    active = active_count(token, LOGIN, today, repos, authored)
    snapshot = dict(date=today.isoformat(), stars=stars, commits=commits, prs=prs,
                    issues=issue_count, merged=merged, external=external, active=active,
                    calendar=calendar)
    return validate_supplement(snapshot, today)


def publish(snapshot, today):
    # Only an allowlisted set of counts can cross the publication boundary.
    payload = validate_supplement(snapshot, today)
    if payload["date"] != today.isoformat():
        raise StatisticsError("Cannot publish an old snapshot.")
    gh("secret", "set", SECRET, "--repo", "github.com/" + REPOSITORY,
       data=json.dumps(payload, separators=(",", ":")).encode())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    if os.getenv("GITHUB_ACTIONS") or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN"):
        raise StatisticsError("Use the local owner login.")
    # A PR can merge while the per-repository queries are in flight. Rebuild
    # the whole snapshot once rather than mixing numbers from two attempts.
    for attempt in range(2):
        today = datetime.now(timezone.utc).date()
        try:
            snapshot = collect(today)
            if not args.publish:
                print("All checks passed. No data uploaded.")
                return
            if datetime.now(timezone.utc).date() != today:
                raise StatisticsError("Day changed during collection.")
            publish(snapshot, today)
            print(f"{today} UTC. Published verified counts to the profile workflow.")
            return
        except (StatisticsError, subprocess.TimeoutExpired, OSError):
            if attempt or not args.publish:
                raise
            print("No reliable refresh yet. Retrying once in 60 seconds.", flush=True)
            time.sleep(60)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Tracebacks from network or parsing libraries can contain private metadata.
        sys.exit(f"Private statistics refresh failed ({type(error).__name__}).")

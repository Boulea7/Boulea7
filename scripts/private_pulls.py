"""Aggregate non-public PRs per repository without storing names or PR lists."""

from datetime import datetime, timezone

from scripts.profile_stats import QueryLimitError, StatisticsError, count, run_query


def _batch(token, login, repos):
    # Search totals have no 1,000-node pagination cutoff. Only the latest PR's
    # creation time is needed to check whether a repository was active this year.
    variables = {}
    fields = []
    for i, repo in enumerate(repos):
        base = f"author:{login} is:pr repo:{repo['full_name']}"
        variables[f"p{i}"] = base + " sort:created-desc"
        variables[f"m{i}"] = base + " is:merged"
        fields.extend([
            f"p{i}:search(type:ISSUE, query:$p{i}, first:1) {{ issueCount "
            "nodes { ...on PullRequest { createdAt repository { databaseId visibility } } } }",
            f"m{i}:search(type:ISSUE, query:$m{i}, first:1) {{ issueCount }}",
        ])
    args = ",".join(f"${key}:String!" for key in variables)
    query = "query(" + args + "){" + " ".join(fields) + "}"
    try:
        result = run_query(token, variables, query=query)["data"]
    except QueryLimitError:
        if len(repos) == 1:
            raise
        mid = len(repos) // 2
        yield from _batch(token, login, repos[:mid])
        yield from _batch(token, login, repos[mid:])
        return
    for i, repo in enumerate(repos):
        prs = result[f"p{i}"]
        total = count(prs["issueCount"])
        merged = count(result[f"m{i}"]["issueCount"])
        if merged > total or len(prs["nodes"]) != min(1, total):
            raise StatisticsError("Inconsistent non-public pull request counts.")
        if not total:
            continue
        last = prs["nodes"][0]
        if (last["repository"]["databaseId"] != repo["id"]
                or last["repository"]["visibility"] != repo["visibility"].upper()):
            raise StatisticsError("Repository identity or visibility changed.")
        stamp = datetime.fromisoformat(last["createdAt"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise StatisticsError("Missing pull request time zone.")
        yield repo, total, merged, stamp.astimezone(timezone.utc).date()


def pull_stats(token, login, today, repos):
    total = merged = external = 0
    active = set()
    for offset in range(0, len(repos), 10):
        for repo, n, m, day in _batch(token, login, repos[offset:offset + 10]):
            total += n
            if day.year == today.year and day <= today:
                active.add(repo["id"])
            if m and repo["owner"]["login"].casefold() != login.casefold():
                merged += m
                external += 1
    return total, merged, external, active

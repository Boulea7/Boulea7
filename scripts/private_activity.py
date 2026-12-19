"""Count distinct active non-public repositories using the local owner's access."""

from datetime import datetime, time, timedelta

from scripts.profile_stats import QueryLimitError, StatisticsError, count, require_string, run_query


ISSUES = """
query($after:String) {
  viewer {
    id login
    issues(first:100, after:$after, orderBy:{field:CREATED_AT, direction:DESC}) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes { createdAt repository { databaseId visibility } }
    }
  }
}
"""
REVIEWS = """
query($search:String!, $login:String!, $after:String) {
  search(type:ISSUE, query:$search, first:50, after:$after) {
    totalCount:issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        repository { databaseId visibility }
        reviews(author:$login, last:1, states:[APPROVED, CHANGES_REQUESTED, COMMENTED, DISMISSED]) {
          nodes { submittedAt }
        }
      }
    }
  }
}
"""
COMMITS = """
query($ids:[ID!]!, $author:ID!, $since:GitTimestamp!, $until:GitTimestamp!) {
  nodes(ids:$ids) {
    ... on Repository {
      databaseId visibility isEmpty
      defaultBranchRef {
        target {
          ... on Commit {
            history(first:1, author:{id:$author}, since:$since, until:$until) {
              nodes { __typename }
            }
          }
        }
      }
    }
  }
}
"""


def pages(fetch):
    after = expected = None
    seen = set()
    received = 0
    while True:
        page = fetch(after)
        total = count(page["totalCount"])
        if expected is not None and expected != total:
            raise StatisticsError("Activity count changed during pagination.")
        expected = total
        received += len(page["nodes"])
        info = page["pageInfo"]
        if (received > total or (total and not page["nodes"])
                or info["hasNextPage"] is not (received < total)):
            raise StatisticsError("Incomplete activity pagination.")
        yield page["nodes"]
        if not info["hasNextPage"]:
            return
        after = require_string(info["endCursor"], "activity cursor")
        if after in seen:
            raise StatisticsError("Repeated activity cursor.")
        seen.add(after)


def review_pages(token, login, visibility, start, end):
    # Search windows include both endpoints. Split only when the first page confirms overflow.
    search = f"is:pr reviewed-by:{login} is:{visibility} updated:{start.isoformat()}Z..{end.isoformat()}Z"

    def fetch(after):
        variables = dict(login=login, search=search, after=after)
        return run_query(token, variables, query=REVIEWS)["data"]["search"]

    first = fetch(None)
    if count(first["totalCount"]) <= 1000:
        yield from pages(lambda after: first if after is None else fetch(after))
        return
    if start == end:
        raise StatisticsError("Review search exceeded 1000 updates in one second.")
    middle = start + timedelta(seconds=(end - start).total_seconds() // 2)
    received = 0
    for left, right in ((start, middle), (middle + timedelta(seconds=1), end)):
        for nodes in review_pages(token, login, visibility, left, right):
            received += len(nodes)
            yield nodes
    if received != first["totalCount"]:
        raise StatisticsError("Review count changed across search windows.")


def commit_repositories(token, batch, author, since, until):
    variables = dict(ids=[r["node_id"] for r in batch], author=author, since=since, until=until)
    try:
        nodes = run_query(token, variables, query=COMMITS)["data"]["nodes"]
    except QueryLimitError:
        if len(batch) == 1:
            raise
        mid = len(batch) // 2
        return (commit_repositories(token, batch[:mid], author, since, until)
                | commit_repositories(token, batch[mid:], author, since, until))

    result = set()
    if len(nodes) != len(batch):
        raise StatisticsError("Incomplete repository batch.")
    for repo, node in zip(batch, nodes):
        if (not node or node["databaseId"] != repo["id"]
                or node["visibility"] not in {"PRIVATE", "INTERNAL"}):
            raise StatisticsError("Repository unavailable or visibility changed.")
        branch = node["defaultBranchRef"]
        if branch is None:
            if node["isEmpty"] is not True:
                raise StatisticsError("Missing default branch for a nonempty repository.")
        elif branch["target"]["history"]["nodes"]:
            result.add(repo["id"])
    return result


def _active_count(token, login, today, repositories, authored_pr_ids):
    """Read metadata only. The caller publishes aggregates, never repository identities."""
    since = f"{today.year}-01-01T00:00:00Z"
    until = f"{today}T23:59:59Z"
    inventory = {r["id"]: r for r in repositories}
    active = set(authored_pr_ids)
    if len(inventory) != len(repositories) or not active <= inventory.keys():
        raise StatisticsError("Non-public repository inventory is inconsistent.")
    for repo in repositories:
        if repo["visibility"] not in {"private", "internal"}:
            raise StatisticsError("Unexpected repository visibility.")
        if (not repo["fork"] and repo["owner"]["login"].casefold() == login.casefold()
                and since <= repo["created_at"] <= until):
            active.add(repo["id"])

    def in_scope(repo):
        source = inventory.get(repo["databaseId"])
        if source is None:
            return False
        if repo["visibility"] != source["visibility"].upper():
            raise StatisticsError("Repository visibility changed during activity lookup.")
        return True

    author = None

    def issues(after):
        nonlocal author
        viewer = run_query(token, {"after": after}, query=ISSUES)["data"]["viewer"]
        if viewer["login"].casefold() != login.casefold():
            raise StatisticsError("Unexpected local account.")
        author = require_string(viewer["id"], "viewer ID")
        return viewer["issues"]

    for nodes in pages(issues):
        for issue in nodes:
            if since <= issue["createdAt"] <= until and in_scope(issue["repository"]):
                active.add(issue["repository"]["databaseId"])
        if nodes and nodes[-1]["createdAt"] < since:
            break

    # A PR can predate the review by years. Check the actual submission date.
    start = datetime(today.year, 1, 1)
    end = datetime.combine(today, time(23, 59, 59))
    for visibility in sorted({repo["visibility"] for repo in repositories}):
        for nodes in review_pages(token, login, visibility, start, end):
            for pr in nodes:
                repo = pr["repository"]
                if in_scope(repo) and any(since <= r["submittedAt"] <= until
                                          for r in pr["reviews"]["nodes"]):
                    active.add(repo["databaseId"])

    # Skip already counted repositories. A push timestamp alone cannot identify the author.
    pending = [repo for key, repo in inventory.items() if key not in active]
    for offset in range(0, len(pending), 10):
        active.update(commit_repositories(token, pending[offset:offset + 10], author, since, until))
    return len(active)


def active_count(token, login, today, repositories, authored_pr_ids):
    try:
        return _active_count(token, login, today, repositories, authored_pr_ids)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise StatisticsError("Malformed local activity data.") from None

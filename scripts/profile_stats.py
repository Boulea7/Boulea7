"""Shared GitHub API checks and rendering for the profile stats updaters."""

import hashlib
import html
import http.client
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from urllib.parse import urlencode


REQUEST_TIMEOUT = 30
MAX_ATTEMPTS = 3
REPOSITORIES = """
query($login:String!, $after:String) {
  user(login:$login) {
    repositories(first:100, after:$after, privacy:PUBLIC, isFork:false, ownerAffiliations:[OWNER]) {
      totalCount
      nodes { id createdAt stargazerCount }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


class StatisticsError(RuntimeError):
    """The API result or local profile cannot be safely updated."""


class QueryLimitError(StatisticsError):
    """Retry the same cursor with a smaller page or date range."""


def run_query(token, variables, *, query):
    """Reject partial responses and retry transient failures without logging payloads."""
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "X-Github-Next-Global-ID": "1",
        },
        method="POST",
    )
    return request_json(request)


def request_json(request):
    for attempt in range(MAX_ATTEMPTS):
        delay = 2 ** attempt
        timeout = False
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                payload = json.loads(response.read())
            if not isinstance(payload, dict):
                raise StatisticsError("GitHub returned an invalid JSON response.")
            if "errors" not in payload:
                return payload
            errors = payload["errors"]
            if not isinstance(errors, list) or not all(isinstance(e, dict) for e in errors):
                raise StatisticsError("GitHub returned malformed GraphQL errors.")
            kinds = {str(e.get("type")) for e in errors}
            if kinds == {"RESOURCE_LIMITS_EXCEEDED"}:
                raise QueryLimitError("GitHub exceeded the query resource limit.")
            if not kinds or not kinds <= {"INTERNAL", "SERVICE_UNAVAILABLE", "RATE_LIMITED"}:
                raise StatisticsError("GitHub GraphQL query failed.")
            timeout = "RATE_LIMITED" not in kinds
            if "RATE_LIMITED" in kinds:
                delay = 60 * (attempt + 1)
        except urllib.error.HTTPError as error:
            status = error.code
            retry_after = error.headers.get("Retry-After") if error.headers else None
            # Secondary limits can arrive as a 403 with no Retry-After header.
            limited = status == 403 and (retry_after or b"rate limit" in error.read(4096).lower())
            error.close()
            if status not in (408, 429, 500, 502, 503, 504) and not limited:
                raise StatisticsError(f"GitHub request failed (HTTP {status}).") from None
            timeout = status in (408, 502, 504)
            if retry_after and retry_after.isdigit():
                delay = min(120, max(delay, int(retry_after)))
            elif status == 429 or limited:
                delay = 60 * (attempt + 1)
        except (OSError, http.client.HTTPException) as error:
            timeout = isinstance(getattr(error, "reason", error), TimeoutError)
        except (ValueError, UnicodeDecodeError):
            raise StatisticsError("GitHub returned invalid JSON.") from None
        if attempt + 1 < MAX_ATTEMPTS:
            time.sleep(delay)
    if timeout:
        raise QueryLimitError("GitHub query timed out after bounded retries.")
    raise StatisticsError("GitHub request failed after bounded retries.")


def require_string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise StatisticsError(f"GitHub response is missing a valid {field}.")
    return value


def count(value):
    if type(value) is not int or value < 0:
        raise StatisticsError("GitHub returned an invalid count.")
    return value


def public_commits(token, login, year):
    query = f"author:{login} author-date:{year}-01-01..{year}-12-31 is:public"
    request = urllib.request.Request(
        "https://api.github.com/search/commits?" + urlencode({"q": query, "per_page": 1}),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )
    for attempt in range(MAX_ATTEMPTS):
        payload = request_json(request)
        if payload.get("incomplete_results") is False:
            return count(payload.get("total_count"))
        time.sleep(2 ** attempt)
    raise StatisticsError("Incomplete public commit search.")


FIELDS = {"stars", "commits", "prs", "issues", "merged", "external", "active", "calendar"}


def validate_supplement(data, today):
    """The owner sends strictly numeric increments and a UTC date, never a credential."""
    if not isinstance(data, dict) or set(data) != FIELDS | {"date"}:
        raise StatisticsError("Missing or invalid aggregate fields.")
    for key in FIELDS:
        count(data[key])
    try:
        stamp = date.fromisoformat(data["date"])
    except (TypeError, ValueError):
        raise StatisticsError("Invalid aggregate date.") from None
    if stamp.year != today.year or stamp > today:
        raise StatisticsError("Missing private data for the current year.")
    if data["external"] > data["merged"] or data["merged"] > data["prs"]:
        raise StatisticsError("Inconsistent aggregate counts.")
    if (today - stamp).days > 1:
        print("::warning::The non-public snapshot is over a day old. Check the local collector.")
    return data


def supplement(today):
    try:
        data = json.loads(os.environ.get("PROFILE_SUPPLEMENT", ""))
    except ValueError:
        raise StatisticsError("A valid non-public snapshot is required.") from None
    return validate_supplement(data, today)


def original_repositories(fetch, login):
    repos = {}
    cursors = set()
    after = total = None
    while True:
        page = fetch(REPOSITORIES, login=login, after=after)["user"]["repositories"]
        expected = count(page["totalCount"])
        if total is not None and total != expected:
            raise StatisticsError("Repository count changed during pagination.")
        total = expected
        for node in page["nodes"]:
            repo = require_string(node["id"], "repository ID")
            if repo in repos:
                raise StatisticsError("Repeated repository in owner listing.")
            repos[repo] = node
        info = page["pageInfo"]
        if info["hasNextPage"] is False and len(repos) == total:
            return repos
        if info["hasNextPage"] is not True or not page["nodes"] or len(repos) >= total:
            raise StatisticsError("Incomplete public repository listing.")
        after = require_string(info["endCursor"], "repository cursor")
        if after in cursors:
            raise StatisticsError("Repeated repository cursor.")
        cursors.add(after)


def write_card(root, login, name, alt, light, dark):
    """Version both image sources and the fallback whenever their SVG changes."""
    readme = root / "README.md"
    content = readme.read_text(encoding="utf-8")
    outputs = {}
    for theme, svg in (("dark", dark), ("light", light)):
        path = f"assets/{name}-{theme}.svg"
        url = f"https://raw.githubusercontent.com/{login}/{login}/main/{path}"
        version = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:12]
        versioned = f"{url}?v={version}"
        pattern = re.escape(url) + r'(?:\?v=[0-9a-f]+)?(?=")'
        content, count = re.subn(pattern, versioned, content)
        if count != (2 if theme == "light" else 1):
            raise StatisticsError(f"Missing or duplicate {theme} source for {name}.")
        outputs[root / path] = svg
        if theme == "light":
            pattern = r'(<img src="' + re.escape(versioned) + r'" alt=")[^"]*"'
            content, count = re.subn(pattern, lambda m: m[1] + html.escape(alt) + '"', content)
            if count != 1:
                raise StatisticsError(f"Missing or duplicate {name} fallback image.")
    outputs[readme] = content
    write_outputs(outputs)


def write_outputs(outputs):
    """Stage every changed output before replacing files, leaving identical files untouched."""
    staged = []
    try:
        for path, content in outputs.items():
            if path.exists() and path.read_text(encoding="utf-8") == content:
                continue
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                             dir=path.parent, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                staged.append((temporary_path, path))
                temporary.write(content)
        for temporary_path, path in staged:
            temporary_path.replace(path)
    finally:
        for temporary_path, _ in staged:
            temporary_path.unlink(missing_ok=True)

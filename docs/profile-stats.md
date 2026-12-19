# Profile statistics

The numbers include public, private and internal repositories that Boulea7 can
access, including work in organizations. Only totals appear here. Access lost
through a repository transfer, revoked permissions or an organization policy
can affect the numbers.

## What counts

- **Contributions** is the calendar-year total from GitHub’s
  [contribution graph](https://docs.github.com/en/account-and-profile/concepts/contributions-on-your-profile).
  It combines commits, pull requests, issues and reviews. It already includes
  the anonymous activity GitHub reports, so nothing is added to that total.
- **Commits** counts commits authored by Boulea7 in the calendar year using
  [GitHub commit search](https://docs.github.com/en/rest/search/search#search-commits).
  The search covers indexed default branches and uses the author date.
  GitHub’s contribution graph has different eligibility and timing rules.
- **Stars** sums stars on non-fork repositories owned by Boulea7.
- **Pull requests** and **Issues** count all items opened by Boulea7, in any
  state, including those in personal repositories.
- **External merged PRs** counts pull requests by Boulea7 merged into
  repositories currently owned by someone else, including organizations.
  **External repositories** counts the distinct repositories that received
  those PRs. Visitors can only search the subset they have access to.
- **Active in … repositories** counts distinct repositories with a commit,
  opened issue or PR, or submitted PR review during the current UTC year.
  It also counts non-fork repositories currently owned by Boulea7 that were
  created this year. Forking a project alone adds nothing.

## How the refresh works

[Update Profile Stats](https://github.com/Boulea7/Boulea7/actions/workflows/update-readme-stats-year.yml)
runs at 00:17, 06:17, 12:17 and 18:17 UTC. Changes to the README, scripts,
tests or workflow on `main` also start a refresh. Scheduled runs may be delayed.

A separate collector uses the owner’s local GitHub session to gather
non-public counts and the calendar total. It checks the account, repository
access and pagination, and compares per-repository PR counts with independent
search totals. Only a date and eight integers go to an Actions secret. The
workflow has no personal access token, repository list or individual activity
records. It combines the saved counts with fresh public statistics.

The date under the cards shows when the collector last succeeded. When the
collector is offline, public counts can still refresh with the last same-year
snapshot. Missing or invalid data never resets private activity to zero.
The workflow retries transient failures and preserves the previous version
of any section that cannot be verified. Successful sections can still publish.
Identical output produces no new commit.

The public contribution query splits large date ranges and checks repository
totals. On very busy days the updater pages through issues, PRs and reviews.
If GitHub’s single-day commit repository limit prevents an exact count, the
README displays **at least** until the missing IDs can be accounted for.

Run the tests locally with Python’s standard library.

```sh
python3 -B -m unittest discover -s tests -v
```

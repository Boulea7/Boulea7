# Profile statistics

[Update Profile Stats](https://github.com/Boulea7/Boulea7/actions/workflows/update-readme-stats-year.yml)
runs at 00:17, 06:17, 12:17 and 18:17 UTC. GitHub may delay scheduled runs.
Changes to the README, scripts, tests or workflow on `main` also start a refresh.

## What counts

- **Stars** adds the stars on public, non-fork repositories owned by Boulea7.
- **Commits** counts public commits GitHub credits to Boulea7 this UTC calendar
  year. Private contributions are excluded.
- **Pull requests** and **Issues** count all public items opened by Boulea7,
  including those in personal repositories, regardless of their current state.
- **External merged PRs** counts all pull requests by Boulea7 merged into
  public repositories currently owned by others. **External public repos**
  counts the distinct repositories that received those PRs. This can include
  forks owned by others.
- **Active in … public repositories** counts each public repository once for
  the current UTC year. Qualifying activities are a commit, opening an issue or
  PR, or reviewing a PR. The count also includes public non-fork repositories
  Boulea7 currently owns that were created this year. Simply forking a project
  adds nothing to the count.

## How the refresh works

The workflow uses GitHub's automatic repository token with `contents: write`.
It generates both color themes and updates their alternative text. Each SVG
gets a new URL when its contents change. Identical output produces no commit.

The annual updater checks the repository totals reported by GitHub, splits
large date ranges and deduplicates repository IDs. For a single busy day it
pages through issues, PRs or reviews. GitHub exposes at most 100 commit
repositories for a single day. If other dates cannot supply the missing IDs,
the README says **at least** and the run reports a warning. The exact count
returns automatically when the data is complete.

The external updater reads the entire merged PR connection and checks every
page against its total, avoiding the search API's 1,000-result pagination cap.
The workflow retries temporary failures and reduces request sizes when
necessary. If a section still fails, it keeps its previous snapshot, publishes
other successful sections and reports the failure in Actions. The next
scheduled run retries all three sections.

Run the tests locally with Python's standard library.

```sh
python3 -B -m unittest discover -s tests -v
```

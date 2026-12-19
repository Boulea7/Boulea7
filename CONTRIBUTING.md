# Maintaining this profile

[README.md](README.md) is the profile shown on GitHub. Keep the introduction, project links and contact links in sync across the five languages. Use the shared SVGs in translations so that the numbers stay current.

## Check a change

Run the standard-library tests from the repository root.

```sh
python3 -B -m unittest discover -s tests -v
```

- Preview the profile in both color schemes. Check the project links and the language switcher.
- The [statistics workflow](.github/workflows/update-readme-stats-year.yml) updates the English image URLs, alternative text and annual activity line. Keep its HTML markers intact and avoid hand-editing totals.
- For a counting change, add a small public-data fixture to [tests](tests/) and update [the counting rules](docs/profile-stats.md). Explain the effect on the displayed totals in the pull request. Keep access tokens and private activity out of examples.

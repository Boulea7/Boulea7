# Maintaining this profile

GitHub shows the [English profile](README.md). The four translations link to one another and back to the English page.

[简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [日本語](README.ja.md) · [Русский](README.ru.md)

Keep the introduction, repository list and contact links in sync across all five editions. Use the shared SVGs in translations so that the numbers stay current.

## Check a change

Run the standard-library tests from the repository root.

```sh
python3 -B -m unittest discover -s tests -v
```

- Preview the profile in both color schemes. Check the repository and contact links in each edition, then follow the language links in each translation.
- The [statistics workflow](.github/workflows/update-readme-stats-year.yml) updates the English image URLs, alternative text and annual activity line. Keep its HTML markers intact and avoid hand-editing totals.
- For a counting change, add a small public-data fixture to [tests](tests/) and update [the counting rules](docs/profile-stats.md). Explain the effect on the displayed totals in the pull request. Keep access tokens and private activity out of examples.

# Fixlog

Fixlog turns your bug fixes across public GitHub repositories into a single README. GitHub Actions updates it daily, linking each issue to your commit or pull request and any regression test you add.

Three rows from [a real log](https://github.com/jguida941/bug-fix-history):

| Date | Project | Problem | Fix | Test |
| --- | --- | --- | --- | --- |
| 2026‑12‑28 | pysort-visualizer | [Playback and benchmark timing were conflated](https://github.com/jguida941/pysort-visualizer/issues/1) | [18a67faad](https://github.com/jguida941/pysort-visualizer/commit/18a67faad1be9214ea1857d6b103e46f3043cede) | [test](https://github.com/jguida941/pysort-visualizer/blob/18a67faad1be9214ea1857d6b103e46f3043cede/tests/test_benchmark_timing.py) |
| 2026‑12‑16 | dijkstra-dashboard | [A\* could select a more expensive route at small coordinate scales](https://github.com/jguida941/dijkstra-dashboard/issues/6) | [PR #16](https://github.com/jguida941/dijkstra-dashboard/pull/16) | [test](https://github.com/jguida941/dijkstra-dashboard/blob/c9d1b4b1716781076e5abb51271a5fe4b579dd98/tests/core/test_astar_order.py#L27-L44) |
| 2026‑11‑30 | hypothesisworks/hypothesis | [Shared strategies treated valid falsy keys as missing](https://github.com/hypothesisworks/hypothesis/issues/4992) | [PR #4993](https://github.com/hypothesisworks/hypothesis/pull/4993) | [test](https://github.com/hypothesisworks/hypothesis/blob/66353c9091b4ccbbcc3c5a187b8cc2ed2a2f70ce/hypothesis/tests/nocover/test_sharing.py#L30-L38) |

For a whole page, see [28 fixes by Guido van Rossum](examples/gvanrossum-mypy/README.md) in `python/mypy`. It's an example made from public GitHub records, not Guido's own page.

By default, Fixlog looks in all your public repositories. You can also choose others you contribute to. Fixlog looks for closed issues labeled `bug` and [adds an entry automatically](HOW-IT-WORKS.md#what-gets-added-automatically) when GitHub’s records show which change closed the issue and that you authored it.

You can also add entries by hand, edit titles, hide entries and link regression tests. Fixlog checks GitHub’s records. It can’t confirm that the bug is gone.

## Start your own log

**1. Create an empty repository**

[Create a public repository](https://github.com/new) without a README, license or `.gitignore`. Fixlog won’t overwrite an existing README it didn’t create. Forking someone else’s log would copy their records.

**2. Add the workflow**

Select **creating a new file** and name it `.github/workflows/fixlog.yml`. Paste the workflow below. If your projects use a different issue label, replace `bug` with that label before committing.

```yaml
name: Fixlog

on:
  workflow_dispatch:
  push:
    paths: [fixlog.json, .github/workflows/fixlog.yml]
  schedule:
    - cron: '0 20 * * *'
      timezone: "America/New_York" # 8 PM in New York; type your own time zone

permissions:
  contents: write

jobs:
  fixlog:
    uses: jguida941/fixlog/.github/workflows/fixlog.yml@42780cc68fa368626a67ca58b2856d5db3508239
    with:
      bug_labels: bug
```

**3. Check the first run**

Commit the file, then open **Actions → Fixlog**. When the run succeeds, return to the repository’s main page to see your README.

- **No run listed?** Select **Run workflow**.
- **Run failed?** Open the failed run to see which step needs attention.

The workflow runs daily and whenever you change `fixlog.json` or the workflow file.

## More in the guide

- [Choose repositories, labels, months, a table or a list, charts and their colors, a GitHub user and a start date](GUIDE.md#change-a-setting)
- [Add, rename or hide an entry](GUIDE.md#add-rename-or-hide-an-entry)
- [Link a specific implementation or regression test](GUIDE.md#link-a-test-or-a-commit)
- [Run Fixlog from the command line](GUIDE.md#use-it-from-the-command-line)
- [Add workflow steps before or after Fixlog](GUIDE.md#add-your-own-steps)
- [Contributing](.github/CONTRIBUTING.md) — get maintainer approval on the issue before starting a patch.

Fixlog is written in Python and needs nothing but its standard library. [MIT license](LICENSE).

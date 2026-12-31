# Using Fixlog

**New here?** [Start your own log](README.md#start-your-own-log) with one file in a new repository.

- [Change a setting](#change-a-setting)
- [Use it from the command line](#use-it-from-the-command-line)
- [Add, rename or hide an entry](#add-rename-or-hide-an-entry)
- [Link a test or a commit](#link-a-test-or-a-commit)
- [Why is a fix missing?](#why-is-a-fix-missing)
- [When a run fails](#when-a-run-fails)
- [Add your own steps](#add-your-own-steps)
- [Upgrade an older log](#upgrade-an-older-log)

The exact rules are in [How Fixlog works](HOW-IT-WORKS.md). You can use Fixlog without reading them.

Five words come up often:

- **Entry:** one bug in your log, with its links.
- **Change:** a pull request or a commit.
- **Counts:** a change only counts as your fix if it is yours and on the default branch of the issue's own project.
- **Records:** the file `data/records.json`, where Fixlog saves what GitHub said. Your README links it as **GitHub facts**.
- **Sync:** Fixlog asks GitHub again and updates the records and the README. Every run of your log does this.

## Change a setting

1. Open `.github/workflows/fixlog.yml` in your log.
2. Under `with:`, add the settings you need, with your own values.
3. Commit the file. GitHub then runs Fixlog and updates your README.

You don't need any of them. With all of them, except for [four more colors](#colors-of-your-own), the end of the file looks like this:

```yaml
    with:
      repositories: your-login/*, another-owner/project
      bug_labels: bug
      months: 12
      issue_titles: true
      skip_if_all_commits_by_others: true
      layout: list
      charts: true
      theme: github
      color: purple
      since: 2026-01-31
      user: your-login
```

| Setting | What to type | If you leave it out |
|---|---|---|
| `repositories` | `your-login/*` for all public repositories of an account, or `owner/name` for one. Separate several with commas. It can be someone else's project that you contribute to. | All public repositories of the account that owns the log |
| `bug_labels` | The issue labels that mark a bug, separated by commas. If a label holds a colon, put the whole list in quotes: `bug_labels: "bug, type: bug"` | `bug` |
| `months` | How many calendar months the README lists, such as `12`. The current month counts as one. | All of them |
| `issue_titles` | `true` to show the title that an issue has on GitHub, for each fix that Fixlog found by itself. A title you typed stays. | `Public issue #42` and the like |
| `skip_if_all_commits_by_others` | `true` to leave out a fix if other accounts wrote every commit in your pull request, such as a coding agent with a GitHub account of its own. This goes for the fixes that Fixlog found by itself. | It counts for you, because you opened the pull request |
| `layout` | `list` to give each fix three short lines instead of a table row: its project and date, its title, and its links. `cards` to give each fix a card that opens the bug, with buttons that open its changes and tests. See [More about `layout`](#more-about-layout). | `table` |
| `charts` | `true` to show your fixes over time and by project in pictures above the list | No pictures |
| `theme` | The colors of the charts and the cards: `github` or `tokyo-night` | `github` |
| `color` | Your own color for the bars in the charts and the project names and buttons on the cards, by name such as `purple`, or by code and in quotes such as `"#8250df"`. See [Colors of your own](#colors-of-your-own). | The theme's color |
| `since` | The first day to look for fixes, such as `2026-01-31` | No limit |
| `user` | The GitHub login of the person whose fixes are listed | The account that owns the log |

**If you delete the last setting,** delete the `with:` line too. GitHub refuses an empty one.

**If an organization owns your log,** set `user`. Fixlog lists one person's fixes, so without it the run stops and says so.

### More about `months`

`months` only shortens the list in the README.

- Older entries stay in the records, and every sync still checks them. A higher number lists them again.
- The README's first sentence says since when it lists fixes, and how many there are in all.
- The months count back from the [last saved check](HOW-IT-WORKS.md#fixlog-sync), whose date is in your README, and the list ends with that month. If a computer's clock was ahead, a fix can have a later date. It isn't listed until its month comes, but the records keep it.
- They are months in UTC. For an 8 PM run in New York on the last day of a month, the next month has already begun.

### More about `issue_titles`

With `issue_titles: true`, your README shows words that other people may have written. Whoever can edit an issue on GitHub can change its title, and the next sync brings the change to your README.

- **To keep a title the way you want it,** [type your own](#add-rename-or-hide-an-entry).
- **When you add a fix yourself,** type a title too. Fixlog uses GitHub's title only for the fixes it found by itself.
- **Some titles can't be used:** those with more than 240 characters, and those with a character that Python can't print, as some emoji have. Such a fix keeps the title `Public issue #42`.

[`fixlog review`](HOW-IT-WORKS.md#fixlog-review) lists the entries that still need a title.

### More about `skip_if_all_commits_by_others`

A pull request belongs to the person who opened it. If you open one for a coding agent, its fix counts for you, even if you wrote none of it. With `skip_if_all_commits_by_others: true`, it no longer does.

- **One commit of yours is enough** for the fix to stay. The **Commits** tab of a pull request shows whose they are. A merge of `main` into your branch isn't enough, and neither is a line that names you as a co-author. If a pull request closes several issues, such as a release, one commit is enough for all of them.
- **If GitHub links a commit to no account,** the fix stays too, because that commit can be yours. GitHub does this if the email address in the commit belongs to no account. So an agent that commits without an account, or under your name, looks the same as you.
- **A fix that you add yourself** with `--full` still counts.

`fixlog review` makes no suggestion for an issue whose fix is left out. `fixlog review --all` still lists your changes. The exact rules are in [If others wrote every commit](HOW-IT-WORKS.md#if-others-wrote-every-commit).

### More about `layout`

This is the same fix in all three looks.

**`layout: table`** is also what you get if you leave the setting out:

| Date | Project | Problem | Fix | Test |
| --- | --- | --- | --- | --- |
| 2026‑12‑16 | dijkstra-dashboard | [A\* could select a more expensive route at small coordinate scales](https://github.com/jguida941/dijkstra-dashboard/issues/6) | [PR #16](https://github.com/jguida941/dijkstra-dashboard/pull/16) | [test](https://github.com/jguida941/dijkstra-dashboard/blob/c9d1b4b1716781076e5abb51271a5fe4b579dd98/tests/core/test_astar_order.py#L27-L44) |

**`layout: list`** gives it three short lines:

> **dijkstra-dashboard** · Dec 16, 2026<br>A\* could select a more expensive route at small coordinate scales<br>[Issue #6](https://github.com/jguida941/dijkstra-dashboard/issues/6) · [PR #16](https://github.com/jguida941/dijkstra-dashboard/pull/16) · [Test](https://github.com/jguida941/dijkstra-dashboard/blob/c9d1b4b1716781076e5abb51271a5fe4b579dd98/tests/core/test_astar_order.py#L27-L44)

[This example](examples/gvanrossum-mypy/README.md) is a whole page with `layout: list`.

**`layout: cards`** gives it a card. The card opens the bug, and its buttons open the change and the test:

<kbd><a href="https://github.com/jguida941/dijkstra-dashboard/issues/6#:~:#gh-light-mode-only"><img src="examples/card/card-jguida941.dijkstra-dashboard.issue-6-light.svg" width="390" align="top" alt="dijkstra-dashboard, Dec 16, 2026: A* could select a more expensive route at small coordinate scales"></a><a href="https://github.com/jguida941/dijkstra-dashboard/issues/6#:~:#gh-dark-mode-only"><img src="examples/card/card-jguida941.dijkstra-dashboard.issue-6-dark.svg" width="390" align="top" alt="dijkstra-dashboard, Dec 16, 2026: A* could select a more expensive route at small coordinate scales"></a><br><a href="https://github.com/jguida941/dijkstra-dashboard/pull/16#:~:#gh-light-mode-only"><img src="examples/card/card-button-pr-16-1-of-2-light.svg" width="50%" align="top" alt="PR #16"></a><a href="https://github.com/jguida941/dijkstra-dashboard/pull/16#:~:#gh-dark-mode-only"><img src="examples/card/card-button-pr-16-1-of-2-dark.svg" width="50%" align="top" alt="PR #16"></a><a href="https://github.com/jguida941/dijkstra-dashboard/blob/c9d1b4b1716781076e5abb51271a5fe4b579dd98/tests/core/test_astar_order.py#L27-L44:~:#gh-light-mode-only"><img src="examples/card/card-button-test-2-of-2-light.svg" width="50%" align="top" alt="Test"></a><a href="https://github.com/jguida941/dijkstra-dashboard/blob/c9d1b4b1716781076e5abb51271a5fe4b579dd98/tests/core/test_astar_order.py#L27-L44:~:#gh-dark-mode-only"><img src="examples/card/card-button-test-2-of-2-dark.svg" width="50%" align="top" alt="Test"></a></kbd>&#8288;<a href="https://github.com/jguida941/dijkstra-dashboard/issues/6" aria-hidden="true" tabindex="-1"><picture><source media="(max-width: 440px)" srcset="examples/card/card-gap.svg" width="0" height="140"><img src="examples/card/card-gap.svg" width="8" height="140" align="absmiddle" alt=""></picture></a>

If a bug has no finished fix yet, all three show a [label](HOW-IT-WORKS.md#what-each-label-means) such as `Proposed` or `Reverted` in place of the fix.

More about the cards:

- **The buttons:** one for each change that counts as the fix, and one for each test. More than three take another row.
- **`Test`** means that somebody [linked a test](#link-a-test-or-a-commit) to the fix. Fixlog doesn't run it.
- **Side by side:** two cards fit next to each other on a wide screen, and one on a phone.
- **Long titles** end with `…` if they don't fit on two lines. The notes below the cards have the whole title.
- **With or without charts:** `layout` and [`charts`](#more-about-charts) don't depend on each other. You can show the cards, the charts, both or neither.
- **The files:** Fixlog keeps the pictures of the cards and buttons in your log's `data` folder, one for light and one for dark mode. It removes those that no listed fix needs any more, or all of them when you choose another layout. If you have hundreds of fixes, [`months`](#more-about-months) keeps the README short.

### More about `charts`

With `charts: true`, your README shows two pictures between its first lines and the list:

- **Fixes over time:** a column for each month, up to the month of the [last saved check](HOW-IT-WORKS.md#fixlog-sync). If that would be more than 60 months, there is a column for each year instead.
- **Fixes by project:** your five projects with the most fixes, and one line for all the others. With only one project, this picture is left out.

This one is from the [example page](examples/gvanrossum-mypy/README.md):

<a href="examples/gvanrossum-mypy/data/fixes-over-time-light.svg#:~:#gh-light-mode-only"><img src="examples/gvanrossum-mypy/data/fixes-over-time-light.svg" width="400" alt="28 fixes by year: 20 in 2016, 4 in 2017, 3 in 2018, 1 in 2019 and none from 2020 to 2026."></a><a href="examples/gvanrossum-mypy/data/fixes-over-time-dark.svg#:~:#gh-dark-mode-only"><img src="examples/gvanrossum-mypy/data/fixes-over-time-dark.svg" width="400" alt="28 fixes by year: 20 in 2016, 4 in 2017, 3 in 2018, 1 in 2019 and none from 2020 to 2026."></a>

- **What they count:** the fixes that your list shows, so [`months`](#more-about-months) shortens the charts too. Each one counts in the month of its date in the list.
- **Monthly activity:** the small table at the end of your README is left out, because the first picture shows the same fixes.
- **`theme`** picks the colors. They are also the colors of [`layout: cards`](#more-about-layout). Without charts and cards, a theme or a color does nothing.
- **Light and dark:** every theme has colors for both, and GitHub shows the pictures that fit the reader's GitHub setting, in every browser. Outside GitHub, such as in the preview of an editor, you may see both.
- **The files:** Fixlog keeps the pictures in your log's `data` folder and updates them together with the README. It removes them when you turn the charts off.

### Colors of your own

To change the color of the bars, and of the project names and buttons on the [cards](#more-about-layout), add one line. This is how it looks with the charts:

```yaml
    with:
      charts: true
      color: purple
```

- **By name:** `blue`, `green`, `purple`, `pink`, `red`, `orange`, `yellow` or `gray`. Each has one shade for light mode and one for dark mode.
- **By code:** `color: "#8250df"`. Type the quotes too. Without them, YAML reads the `#` as the start of a comment.
- **One for light and one for dark:** `color: "#0a1f44, #ffd400"`. A single code is for both.

You can change the other colors in the same way. What you leave out keeps the color of your theme.

| Setting | What it colors |
|---|---|
| `text_color` | The titles, the numbers and the names of projects in the charts |
| `secondary_text_color` | The small text, such as the months and the dates |
| `border_color` | The frame of the charts, the line under the bars, and the lines at the buttons of a card |
| `background_color` | The background of the charts. The cards stand in a box that GitHub draws in its own colors. |

If a color can hardly be seen on its background, the run stops, your README stays as it was, and the message names a value that works.

**To add a theme,** fork Fixlog, copy a theme in [`fixlog/themes.py`](fixlog/themes.py) under a new name and change its colors. In your log, name your fork and your commit after `uses:`, and type the new name after `theme:`. If others may like it too, open a pull request.

### When your log updates

- Every day at **8 PM New York time**
- When `fixlog.json` or the workflow file changes on the default branch
- When you select **Run workflow** under **Actions → Fixlog**

**To change the time,** edit the `cron` line, where `'0 20 * * *'` means 20:00. Type your own time zone after `timezone:`, such as `"Europe/Berlin"`. Without a `timezone` line, GitHub reads the time as UTC. When GitHub is busy, such as at the start of an hour, a run can start hours late, and GitHub may skip one. You lose no fix by that, because the next run finds it too.

### Settings in `fixlog.json`

You can also put settings in the file `fixlog.json`, next to the [entries you add yourself](#edit-fixlogjson-by-hand). They have to be there if you [start without GitHub Actions](#start-without-github-actions) or [add your own steps](#add-your-own-steps). The file then has at least these five lines:

```json
{
  "version": 1,
  "user": "your-login",
  "repositories": ["your-login/*"],
  "entries": [],
  "exclude": []
}
```

- `bug_labels` is a list too: `"bug_labels": ["bug", "type: bug"]`
- `months` is a number: `"months": 12`
- `issue_titles`, `skip_if_all_commits_by_others` and `charts` are `true` or `false`: `"issue_titles": true`
- A color is text: `"color": "purple"` or `"color": "#0a1f44, #ffd400"`
- Write logins and repository names in lowercase.

With the workflow file from the [README](README.md#start-your-own-log), you can leave out `user` and `repositories`, as in [this example](#edit-fixlogjson-by-hand).

If a setting is in both files, the two values have to be the same. Otherwise Fixlog stops and names the setting.

GitHub uses a new value with the next run. On your computer, [run `fixlog sync`](HOW-IT-WORKS.md#fixlog-build-and-fixlog-check) after a change.

## Use it from the command line

Your log updates without this. You need the command to link a test and to look through suggestions. It is also the easiest way to add a fix.

**1. Install it.** You need Python 3.10 or newer, and Git. Fixlog itself needs no other Python packages.

```sh
python3 -m venv "$HOME/.venvs/fixlog"
. "$HOME/.venvs/fixlog/bin/activate"
python -m pip install --force-reinstall 'git+https://github.com/jguida941/fixlog.git@2329efa960619cb7264f2492f9cef5602e42a8a6'
```

This is the version that the workflow in the [README](README.md#start-your-own-log) names. Update both together: change the version in the workflow, and run the last line again with the new version. Without `--force-reinstall`, `pip` can keep the old one.

**2. Get your log.** Wait for its first run on GitHub, clone the repository and run the commands in that folder. The records hold the settings of the last run, so your computer uses the same ones.

**Each time you change a setting in the workflow file,** push it, let GitHub run it and pull the result. Until then, the commands on your computer stop and say so.

[What each command does](HOW-IT-WORKS.md#what-each-command-does) lists them all.

### Start without GitHub Actions

Run this in an empty folder:

```sh
fixlog init --user your-login --repo 'your-login/*'
fixlog sync
```

The first command writes your settings to `fixlog.json`, and the second one writes the records and the README. For more repositories, repeat `--repo`.

## Add, rename or hide an entry

1. [Install the command](#use-it-from-the-command-line) and run one of the commands below. They change only `fixlog.json`, and create it if there is none.
2. Commit and push that file. Your log then runs, asks GitHub about the change and updates its README.

**Without GitHub Actions, or if your log has a CI check of its own,** first run `fixlog sync` and `fixlog check`. Then commit `fixlog.json`, `README.md` and the `data` folder together. A later update doesn't change the result of an earlier commit. This is also a way to look at the new README before you push.

The examples use a made-up project, `example/project`. Yours has to be public and covered by your [`repositories`](#change-a-setting) setting, which these commands never change.

### Add a fix

Name the bug, give it a title and say what your change did:

```sh
fixlog add 'example/project#42' --title 'Changing display units changed the total' --full https://github.com/example/project/pull/51
```

| Option | What it says about the change | Does it count as your fix? |
|---|---|---|
| `--full` | It fixed the bug. | Yes, if the change is yours and on the default branch of the issue's own project. [A fork doesn't count](HOW-IT-WORKS.md#what-each-label-means). |
| `--partial` | It fixed a part of the bug. | No, even when it is merged |
| `--reference` | It has to do with the bug, but isn't the fix. | No |

- You can use each option more than once.
- You can type a link or an ID: `example/project#42` is an issue, and `example/project!51` is a pull request. Put quotes around an ID, because `#` and `!` have a meaning of their own in a shell. `fixlog review --all` prints IDs that you can copy.
- To add another change to an entry of yours, you don't need to type its title again. An entry that Fixlog found by itself isn't in `fixlog.json` yet, so it needs a title the first time.

**Not sure which change it was?** `fixlog review` prints an `add` command for the possible fixes that it found and GitHub didn't confirm. ([Some commits aren't among them.](HOW-IT-WORKS.md#all-repositories-of-an-account)) Look at the issue and the change, then fill in the empty title. The command says `--reference`. Use `--full` or `--partial` instead once you have checked what the change did.

### Rename an entry or correct a link

Run `add` again with the new value. What you leave out stays as it is, and the same command twice changes nothing.

```sh
fixlog add 'example/project#42' --title 'Switching from miles to kilometers changed the total'
fixlog add 'example/project#42' --partial 'example/project!51'
```

### Hide an entry

```sh
fixlog exclude 'example/project#42'
```

This keeps your title and links, so you can show the entry again:

```sh
fixlog exclude 'example/project#42' --undo
```

At the next sync, Fixlog looks at a hidden fix again and shows it if it still counts, even if it is older than [`since`](#change-a-setting).

- **Without the command:** you can do this on GitHub's website too. Add the ID to `exclude` in [`fixlog.json`](#edit-fixlogjson-by-hand). If your log has no such file, create it with this one line: `{"version": 1, "entries": [], "exclude": ["example/project#42"]}`
- **Hide the issue, not only its commit.** Otherwise the entry can come back at the next sync, with its pull request as the fix. Hiding only the pull request covers the commit that it was merged as too, but the issue can still count for another change of yours.
- **A suggestion of `fixlog review`:** you can hide it in the same way. In `fixlog review --all`, an issue, its pull request and its commits each have a line of their own, so hide each one.
- **A change that an entry of yours links:** first hide that entry, or take the link out of `fixlog.json`.

### Add a fix that has no issue

Type the ID of your change twice: after `add` and after `--full`. The log won't make up an issue for it.

```sh
fixlog add 'example/project!12' --title 'Printing an empty report crashed' --full 'example/project!12'
```

### Edit `fixlog.json` by hand

You can also write this file yourself instead of using `add` and `exclude`. Every entry needs `issue` or `change`, a `title` and `implementations`, which can be an empty list `[]`. This is a whole one, for a log with its settings in the workflow file:

```json
{
  "version": 1,
  "entries": [
    {
      "issue": "example/project#42",
      "title": "Changing display units changed the total",
      "description": "The display conversion should not alter the underlying measurement.",
      "implementations": [
        {"ref": "example/project!51", "relation": "partial"},
        {"ref": "example/project@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "relation": "full"}
      ]
    },
    {
      "change": "example/project!12",
      "title": "Printing an empty report crashed",
      "implementations": [
        {"ref": "example/project!12", "relation": "full", "reverted_by": "example/project!15"}
      ]
    }
  ],
  "exclude": ["example/project#44"]
}
```

- **IDs:** `#` goes before an issue's number, `!` before a pull request's number, and `@` before a commit's full 40-character SHA. Write them in lowercase. Links work only in the commands, not in this file.
- **`implementations`:** the changes of an entry, each as `full`, `partial` or `reference`. One bug can have many changes, and one pull request can be in several entries.
- **`change`:** a pull request or commit, in place of `issue` if there is no public issue. The same change also has to be in `implementations`.
- **`description`:** optional. It shows in your README under **Show source links and notes**.
- **`reverted_by`:** optional. It names the pull request or commit that [undid this change](#if-a-fix-was-undone-later).
- **`exclude`:** the IDs of hidden entries and suggestions. Their projects have to be in your [`repositories`](#change-a-setting) setting too.

**Read your titles and descriptions once more before you push,** because they are published as you typed them. Fixlog itself never copies an issue's text, a comment, an email address or a commit message into your log. The one text it can take from GitHub is an issue's title, if you set [`issue_titles`](#more-about-issue_titles). `fixlog review` shows IDs only.

### If a fix was undone later

Fixlog sees when a change is no longer on the default branch. It can't see that a later commit undid what the change did, and it doesn't guess from commit messages. If you know of one, hide the entry, or add `reverted_by` to the change in `fixlog.json`:

`{"ref": "example/project!12", "relation": "full", "reverted_by": "example/project!15"}`

Fixlog takes your word for this. It only checks that the second change reached the default branch of the same repository. The first one is then marked `Reverted` and stays in the list. If the entry has another full fix that wasn't undone, the list shows that one. If Fixlog found the entry by itself, [add it](#add-a-fix) with `--title` and `--full` first, so that it is in the file.

## Link a test or a commit

This works once the fix counts in your log. If you have just added it, run `fixlog sync` first. Then name the bug and the test file, with its lines if you like:

```sh
fixlog add 'example/project#42' --test 'tests/test_conversion.py#L20-L29'
fixlog build
```

Look at the new README, then commit and push `fixlog.json`.

- **More than one test:** repeat `--test`.
- **Quotes:** put them around a path with spaces, brackets or `#`.
- **A fix that Fixlog found by itself:** works the same. You need no title, no commit ID and no `--full`.
- **Two fixes for one bug:** name the one that the test belongs to in the same command, such as `--full 'example/project!43' --test 'tests/test_conversion.py'`. An entry can link tests for one change. If the one you name doesn't count, Fixlog stops and changes nothing.

The link leads to the test file as it was in your fix. It shows where the test is, not that it passed: Fixlog doesn't run it. It checks how the path is written and that the lines start at 1 and are in order, but not that the file or those lines exist. `#L20-L29` includes both lines.

**If the tested change no longer counts, or is now another commit,** its test links leave the README, and `fixlog review` names them. Look at the new version, then link the tests that still fit. Fixlog never moves a link to another version by itself.

**If you add a second fix that is newer,** the list shows the newer one. The older one stays under **Show source links and notes**, together with its tests. If Fixlog found the older one by itself, name both with `--full` in one command. Otherwise yours replaces it.

**To point to one commit** and keep the pull request as the fix, add the commit as a reference. If Fixlog found the entry by itself, type a `--title` too.

```sh
fixlog add 'example/project#42' --reference 'example/project@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
```

## Why is a fix missing?

Your log updates [once a day](#when-your-log-updates). To update it now, select **Run workflow** under **Actions → Fixlog**. If the fix still isn't there, look at the issue and at your change on GitHub:

1. Is the issue closed **as completed**, and not as "not planned"?
2. Does the issue have the label `bug`, or one from your [`bug_labels`](#change-a-setting) setting?
3. Does the title or description of your pull request, or the message of your commit, say `Fixes #42` with the issue's number? A link in GitHub's sidebar isn't enough. You can add the words after the merge too.
4. Did your GitHub account open the pull request, or write the commit? With [`skip_if_all_commits_by_others`](#more-about-skip_if_all_commits_by_others), it isn't enough to open the pull request if other accounts wrote every commit in it.
5. Is your change on the project's default branch? A change that is only in a fork or in another branch doesn't count.
6. Do your settings cover it? Look at [`repositories`](#change-a-setting), [`since`](HOW-IT-WORKS.md#what-since-leaves-out), [`months`](#more-about-months) and the [`exclude`](#hide-an-entry) list.

If all of this is true, someone probably closed the issue by hand. GitHub then doesn't say which change fixed it, and Fixlog doesn't guess, so [add the fix yourself](#add-a-fix). In your own repository, there is another way for the next time: [name the pull request in a comment](HOW-IT-WORKS.md#your-own-comment-names-your-pull-request) before you close the issue. The exact rules are under [What gets added automatically?](HOW-IT-WORKS.md#what-gets-added-automatically)

## When a run fails

**A failed run changes nothing.** Your log keeps its last good version. Open the run under **Actions → Fixlog**, then the failed step, and read its last lines. On your computer, the command prints the same messages.

| The message says | What to do |
|---|---|
| `is not defined in the referenced workflow` | Your log runs an older Fixlog without that setting. Copy the `uses:` line from the [README](README.md#start-your-own-log), which names a version with all settings. |
| `is an organization` | Set [`user`](#change-a-setting) to the login of the person whose fixes you want. |
| `Refusing to overwrite an existing, non-generated` | Your log has a README, or a picture with the name of a chart, that Fixlog didn't write. The message names it. Move or delete it. If you just went back to an older version, see [After going back to an older version](#after-going-back-to-an-older-version). |
| `This workflow may not write to the repository` | Give the workflow file `permissions:` with `contents: write`, as in the [README](README.md#start-your-own-log). In a job of your own, `actions/checkout` also has to keep its credentials, so don't set `persist-credentials: false` there. |
| `in the "repositories" setting` | An entry or an `exclude` line in your `fixlog.json` names a project that your settings don't cover. Add the project to [`repositories`](#change-a-setting), or take that line out. |
| `fixlog.json has changes that aren't committed` | A step before Fixlog changed that file. Let the step [commit and push it](#add-your-own-steps) first. |
| `Stale refresh` or `moved during synchronization` | Something was pushed to your log or to one of your projects during the run. Select **Run workflow** on the default branch to start a new run. Don't rerun the old one. |
| `Search incomplete or at the API result cap` | Run it once more. If the message stays, there is too much to look through at once: set [`since`](#change-a-setting), or move it to a later day. Fixlog then doesn't look for older fixes. |
| `Unable to read a complete GitHub response`, `is malformed or incomplete`, `contradict each other` or a sentence that starts with `Malformed` | The connection to GitHub dropped, or GitHub's answer isn't what Fixlog expects. Run it again later. |
| `request limit is used up`, `GitHub returned HTTP 503` or `GitHub returned an error` | Try again later. On your computer, a [token](HOW-IT-WORKS.md#authentication-and-rate-limits) gives you a higher limit. If every run stops with the first message, there is too much to read in one run: set [`since`](#change-a-setting) to a later day, or name fewer repositories. Fixes that are already in your log are read again in every run, whatever `since` says. |
| `isn't public under this name any more` | Use the repository's new name in your settings and entries. Its fixes stay in your log. If it is gone or private, take it out of both. |
| `has a new name` | Use the new name in your own entries and `exclude` lines. If the repository moved to another account, add its new name to [`repositories`](#change-a-setting) too. If you don't want its fixes any more, take it out again after one run. |
| `Profile user changed` | This log was made for another GitHub login. Set [`user`](#change-a-setting) back, or start a new log for the new one. If you renamed your account, only a new log works. |
| `Repository identity changed` | A repository was deleted and made again under the same name. Take it out of [`repositories`](#change-a-setting), and your own entries and `exclude` lines for it out of `fixlog.json`. Let Fixlog run once, then put back what still applies to the new repository. With `your-login/*`, name your other repositories for that one run. |
| `Another writer may be running` | See [After an interrupted command](#after-an-interrupted-command). |
| `data/records.json:` | Fixlog can't use the records as they are, and the text after the file's name says why. Don't change a setting because of that text, even if it names one. If it says `attestations`, see [Upgrade an older log](#upgrade-an-older-log), and otherwise [After the records were damaged](#after-the-records-were-damaged). |
| `missing, unreadable or malformed input`, `malformed record field` or a sentence that starts with `Invalid` | Run it once more. If the message stays, look for a typing mistake in `fixlog.json`, or see [After the records were damaged](#after-the-records-were-damaged). |

**No run at all?** GitHub switches off the schedule of a public repository after 60 days without activity. Open **Actions → Fixlog** and select **Enable workflow**. The [check that Fixlog saves every month](HOW-IT-WORKS.md#fixlog-sync) is normally enough activity, but GitHub doesn't promise to count a bot's commit.

### After an interrupted command

A command that was killed leaves the file `.fixlog.lock` in your log's folder. The records are complete then, but the README and the charts may be old. Make sure that no other Fixlog command is running, then run:

```sh
rm .fixlog.lock
fixlog build
fixlog check
```

### After the records were damaged

If `data/records.json` was damaged or edited by hand, get an earlier version from your log's Git history and run `fixlog sync`.

**Don't delete the file to start over,** because that can lose fixes. If a fix is older than `since`, or its pull request no longer names the issue, Fixlog finds it again only through the records.

**If a message ends with `run sync`,** run `fixlog sync`. You don't need an earlier version. Something isn't in the records yet, such as a change that you have just added, an author's account number or the newest commit of a default branch. The sync gets it from GitHub.

### After going back to an older version

A newer version can read what an older one saved, but not always the other way round:

- **The README:** its first line now says `Fixlog` instead of `FixLog`. A version from before that change doesn't recognize the new line and stops.
- **The records:** once you hide a fix with a newer version, they hold more than an older one can read.
- **The charts:** a version from before them doesn't know the settings `charts` and `theme`, and leaves the pictures in your log. Take both settings out and let Fixlog run once before you go back. If only the [settings for colors](#colors-of-your-own) are too new for it, take those out.

Get `README.md` and `data/records.json` from before the upgrade out of your log's Git history. Commit them together with the old `uses:` line, and let Fixlog run.

## Add your own steps

To run something before or after Fixlog, replace the `jobs:` part of the workflow file with a job of your own. The job uses Fixlog as one step:

```yaml
jobs:
  refresh:
    if: github.ref_name == github.event.repository.default_branch
    runs-on: ubuntu-24.04
    concurrency: fixlog-public-history
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6.1.0
      - uses: jguida941/fixlog@2329efa960619cb7264f2492f9cef5602e42a8a6
        with:
          commit: true
```

- **Settings:** this step takes them from [`fixlog.json`](#settings-in-fixlogjson) only.
- **With `commit: true`,** it commits and pushes `README.md`, `data/records.json` and the [charts](#more-about-charts), and nothing else. Other files that your own steps have staged stay staged. If one of your steps changes `fixlog.json`, it has to commit and push that file before Fixlog runs.
- **Without it,** the new files stay in the job's folder, and nothing is pushed.
- **The output `summary`** lists the entries that were added or removed.

## Upgrade an older log

This is only for a log that asked other people to confirm its fixes. Fixlog called these statements attestations, and no longer collects them. A [linked test](#link-a-test-or-a-commit) doesn't replace one: it points to source code.

If your records still hold one, or your `fixlog.json` asks for one with `verification`, a newer Fixlog stops and changes nothing. You have two choices:

- **Keep the log as it is,** on its old version. Revision `37a9be35461845ddcb536ea714337e5b6009a50b` still supports attestations.
- **Move to a new log:**
  1. Archive the old log.
  2. Make a separate copy, without the old README and `data/records.json`.
  3. Take each `verification` out of `fixlog.json` in the copy.
  4. Run `fixlog sync`, and look the new log over before you replace anything.

Never present an old statement as a test that was run. An empty `verified` field in old records is fine. The next sync drops it.

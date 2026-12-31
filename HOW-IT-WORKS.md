# How Fixlog works

Fixlog tracks your bug fixes across public GitHub repositories and lists them in your README. This page has the exact rules. For setup and everyday use, see the [User Guide](GUIDE.md).

An **entry** records one bug. It can include an issue, one or more **changes** (pull requests or commits), tests, and notes. You can also [record a fix without an issue](GUIDE.md#add-a-fix-that-has-no-issue).

**Listed and counted are different.** A bug you reported can appear in the log even if someone else fixed it. For a change to count, Fixlog must credit you and find it on the default branch of the entry’s own repository. Forks, partial contributions, references, and confirmed linked reverts don’t count.

> A counted fix establishes that the change was present at the last sync. Fixlog can’t tell whether the defect is gone, a test passed, or the change was released or reached production.

## Contents

- [How a sync works](#how-a-sync-works) · [Example with issue #42](#example-with-issue-42)
- [Repository search and discovery](#repository-search-and-discovery)
- [What gets added automatically?](#what-gets-added-automatically)
- [Contribution attribution](#contribution-attribution)
- [Manual overrides and revalidation](#manual-overrides-and-revalidation)
- [What each label means](#what-each-label-means)
- [What each command does](#what-each-command-does)
- [What a sync checks](#what-a-sync-checks)
- [Publishing with GitHub Actions](#publishing-with-github-actions)
- [Development and testing](#development-and-testing)

## How a sync works

A **sync** refreshes the information Fixlog gets from GitHub. Settings can come from the workflow, a local file, or both.

| File | Purpose |
| --- | --- |
| Workflow | Supplies settings for GitHub Actions. By default, the workflow tracks its owner’s public repositories. Local commands can reuse workflow settings saved in the records. |
| `fixlog.json` | Holds manual entries, exclusions, and any local settings. It’s optional for workflow-only logs. If both sources specify a setting, their values must agree. |
| `data/records.json` | Saved GitHub evidence and the records Fixlog uses to build your log |
| README | The published view of your log, generated from your configuration and saved records |
| `data/fixes-*.svg`, `data/card-*.svg` | The pictures in the README if you set `charts: true` or `layout: cards`, generated together with it |

For each new candidate, Fixlog applies your decisions before evaluating the evidence.

```mermaid
flowchart TD
    search["Find potential fixes and recheck visible links"] --> choices["Apply exclusions and manual links"]
    choices --> check{"Does a remaining candidate qualify?"}
    check -- "Yes" --> count["Count the fix"]
    check -- "No" --> review["List eligible suggestions in fixlog review"]
    count --> save["Validate the results before saving"]
    review --> save
```

1. **Search** the [configured repositories](#repository-search-and-discovery) within the selected date range.
2. **Identify potential fixes** from pull request titles, descriptions, and commit messages. Recheck visible automatic links.
3. **Apply [manual overrides](#manual-overrides-and-revalidation).** Hidden entries and manual full or partial links bypass automatic closure checks. Ownership and default-branch requirements still apply to counted fixes.
4. **Evaluate the evidence.** Check who contributed the change and how the issue closed. Eligible candidates without enough evidence appear in [`fixlog review`](#fixlog-review).
5. **Validate and save.** Recheck the account and repositories before writing. If required information is missing or identities have changed, [stop without replacing the saved log](#what-a-sync-checks).

### Example with issue #42

Suppose you track `example/project`, a fictional repository that uses the `bug` label.

| GitHub activity | Result at the next sync |
| --- | --- |
| Someone reports issue #42 and labels it `bug`. | No entry appears. None of your changes references the issue yet. |
| You open PR #51 with `Fixes #42` in the description. | `fixlog review` lists a potential fix. The list in the README stays unchanged because the reference alone doesn’t establish closure. |
| PR #51 merges and GitHub identifies it as the change that closed #42. | Fixlog adds a **Merged** entry dated on the day of the merge. |
| You use [`fixlog add`](GUIDE.md#link-a-test-or-a-commit) to supply a title and link the regression test. | The README shows your title and links to the test as it appeared in the merged fix. |

The README links the problem, fix, and test. Here’s the text of the resulting row.

| Date | Project | Problem | Fix | Test |
| --- | --- | --- | --- | --- |
| 2026‑12‑16 | example/project | Changing display units changed the total | PR #51 | test |

The saved records identify the closing event, the `bug` label, the merge commit, and the default-branch commit used for comparison. Anyone can look up that evidence.

**If someone reopens #42**, the next sync stops counting the automatic fix. Your title and test keep the entry in the log. Without those details or another manual addition, [Fixlog removes the entry](#when-automatic-links-expire).

## Repository search and discovery

Fixlog searches the public repositories in your [`repositories` setting](GUIDE.md#change-a-setting) for your issues, pull requests, and commits. An issue reference tells Fixlog where to look. Neither `Fixes #42` nor `Refs #42` establishes that the change resolved the issue.

### Supported issue references

For automatic inclusion, the issue and the change must belong to the same repository.

| Where Fixlog looks | Accepted syntax |
| --- | --- |
| Pull request titles and descriptions, commit messages | `Fixes #42`, `Closes #42`, or `Resolves #42`, including mid-sentence. Other forms such as `fix` and `closed` also work. A full issue URL can replace `#42`. |
| Pull requests only | A line beginning with `Refs`, such as `Refs #42, #43`. Use issue numbers only. |

Matching ignores case. `Fixes: example/project#42` works for that repository, as does `Ref #42` at the start of a pull request line. `Partly fixes #42` and `Partially fixes #42` don’t establish a new closing reference. Fixlog skips individual text fields longer than 65,536 characters, including verification comments.

For multiple issues, repeat the closing keyword for each one (`Fixes #42, fixes #43`). A single `Refs` line can list several numbers.

### What `since` leaves out

The start date is inclusive. Fixlog uses UTC and applies a different date to each type of search result.

| Item | Date used for discovery |
| --- | --- |
| Issues you opened | Creation date |
| Pull requests | Last update |
| Commits in explicitly named repositories | Author date |
| Standalone commits found through an account-wide search | Issue closure date |

Fixlog rechecks visible manual and automatic entries regardless of age. Updating an old pull request can bring it back into search results. It still needs to meet the same inclusion criteria.

### All repositories of an account

`your-login/*` includes current and future public repositories owned by that user or organization, excluding forks and private repositories. Fixlog searches the account in one pass. Apart from the commit lookups in the table below, it then reads a repository only if one of your changes references an issue there, an earlier sync found an entry there, or a visible manual entry names it. A manual entry can also name a fork.

| Behavior | Account-wide (`your-login/*`) | Named (`your-login/tool`) |
| --- | --- | --- |
| Commits without a pull request | Starts with closed issues carrying a bug label and looks up the commit that closed each one. | Searches all your commits within the `since` window. |
| Review coverage | Both review modes omit standalone commits GitHub doesn’t identify as closing a bug. `fixlog review --all` also misses repositories where none of your changes references an issue, unless a visible manual entry names them. | Neither account-wide omission applies. |
| Search requests | Roughly as many for the entire account as for one named repository. | At least three per repository. |

For fuller coverage of a particular repository, include both patterns in your settings, as in `your-login/*, your-login/tool`.

If a repository gets a new name on GitHub, its automatic entries stay in the log under the new name. An old name gets the same answer as a private repository, so Fixlog then looks the repository up by the ID in your records. The sync stops if the two answers contradict each other. It also stops while a manual entry or an `exclude` line still uses the old name, or if your settings covered the old name but don’t cover the new one.

If a repository tracked only through an account-wide search becomes private or disappears, its automatic entries leave the visible log. Fixlog also drops hidden automatic credits when it detects the repository is unavailable and no hidden manual entry requires its identity. A visible manual entry that references it stops the sync with an explanation. If that manual entry is hidden, the records retain the repository name and ID. [Explicitly named repositories](#what-a-sync-checks) must remain public under the name in your settings.

When GitHub’s [search quota](#authentication-and-rate-limits) runs out, Fixlog reports the limit, waits one minute, and resumes if possible.

## What gets added automatically?

Fixlog checks GitHub’s closure record first. If that doesn’t establish credit, it looks for a qualifying maintainer comment. The distinction matters when you close an issue yourself.

| How the issue closed | Evidence Fixlog uses |
| --- | --- |
| GitHub closed it during a merge or push. | [GitHub’s closure record](#github-recorded-closure) identifies your pull request or commit. |
| You closed it manually after checking a merged fix in your own public repository. | [Your verification comment](#your-own-comment-names-your-pull-request) identifies the pull request and merge commit. |

Potential fixes that fall short generally appear in [`fixlog review`](#fixlog-review). Exceptions include standalone commits missed by [account-wide discovery](#all-repositories-of-an-account) and changes excluded by the [commit-author filter](#if-others-wrote-every-commit).

### GitHub-recorded closure

All of the following conditions must hold.

| Check | Requirement |
| --- | --- |
| Issue reference | Your pull request or commit uses a [closing keyword](#supported-issue-references) such as `Fixes #42`. A `Refs #42` line alone is insufficient. |
| Issue status | The issue is closed as completed and carries a [configured bug label](#bug-labels). Duplicate issues and issues closed as “not planned” don’t qualify. |
| Closing event | GitHub identifies the pull request or commit as the cause of closure. The latest close must be unambiguous. Another close or reopening at the same time or later prevents credit for that close. If GitHub identifies your pull request’s merge commit, the pull request can count. |
| Timestamps | The issue’s closing timestamp and the closure event on its timeline differ by **at most five seconds**. A one-second difference is common. |
| Attribution | [Fixlog attributes the change to you](#contribution-attribution). Someone else may have merged the pull request or closed the issue. |
| Repository and branch | The change belongs to the issue’s repository, the repository isn’t a fork, and its current default branch contains the change. |

**Merges through `dev`.** When the fix reaches the default branch, GitHub closes the issue and identifies the commit or pull request carrying the closing reference there. A pull request into `dev` can count if GitHub identifies its merge commit and the default branch contains that commit. Squashing `dev` into a single commit removes that ancestry, so the original pull request into `dev` doesn’t count through this route.

**One pull request closes multiple issues.** A release pull request can count for every issue it closes. Fixlog credits the person who opened the pull request. If someone else implemented one of those fixes, [hide that entry](GUIDE.md#hide-an-entry).

### Your own comment names your pull request

When you close an issue manually, GitHub may leave the closing change unspecified. In a **public repository you own**, you can supply that link in a verification comment.

1. Include `Refs #42` in the pull request and in the message of its merge commit, then merge it. GitHub’s timeline names the merge commit only if that message references the issue. With `Fixes #42`, GitHub would close the issue itself once the fix reaches the default branch.
2. Verify the merged fix and post a comment on the issue.
3. Close the issue as completed. Leave the verification comment unchanged afterward.

Use the following opening sentence word for word, substituting your branch, commit, and pull request. The only other forms that work are the variations described below it. You can put one Markdown heading above it, but nothing else.

```markdown
Verified on `trunk` at [aaaaaaa](https://github.com/example/project/commit/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa) after [PR #51](https://github.com/example/project/pull/51).
```

Here, `trunk` is the branch that received the pull request. The first link points to its merge commit. The displayed SHA must match the first 7–40 hexadecimal characters of that commit. You can use `#51` in place of the pull request link. A plain SHA also works if a later unquoted, unindented line contains a `[Merge]` link to the full commit URL, alone or separated by ` · `, with no fenced code lines after the opening sentence.

All of the following conditions must hold too.

| Check | Requirement |
| --- | --- |
| Comment order | Among your comments, the verification comment must be the last one you wrote or edited before closure. A comment edited after closure can’t verify the fix. Its creation time can still affect which comment is newest. Editing an older comment after closure doesn’t disqualify the verification comment. If several comments tie for newest, all must support the same pull request. |
| Comment wording | GitHub must identify you as a user with `OWNER` association on the comment. The comment’s effective timestamp must be at or after merge and no later than either closure timestamp. Fixlog checks for specific phrases indicating incomplete work. Phrases such as `partly fixed`, `not fixed`, `still fails`, and `pending verification` disqualify it. |
| Issue | You closed it as completed, regardless of who reported it. It has a configured bug label or no labels at all. Its timeline identifies both the pull request and its merge commit. |
| Pull request text | It contains `Fixes #42` or a line beginning with `Refs #42`. Neither the title nor the description describes a partial fix, such as `partly fixes #42`. |
| Pull request history | You opened the pull request, it merged, and the current default branch contains its merge commit. The repository isn’t a fork. |
| Conflicting evidence | GitHub must not identify a different pull request as the cause of closure. Fixlog checks for this conflict only with a [token](#authentication-and-rate-limits). Without one, it can still accept a qualifying comment. A closing event that names a commit rules out this path either way. |

`fixlog today` marks these fixes as `maintainer-linked`. Fixlog relies on your verification. It doesn’t rerun your checks or require the two closure timestamps to be close together. For an unlabeled issue, it can’t independently determine whether the issue described a bug.

- **Reopened issue.** Post a new verification comment before closing it again.
- **Conflicting comments.** If otherwise qualifying reports identify different pull requests, Fixlog leaves the candidates in `fixlog review` instead of choosing the latest one.

### Bug labels

By default, Fixlog recognizes `bug`. Configure [`bug_labels`](GUIDE.md#change-a-setting) to use other labels. Matching is case-insensitive. An issue carrying only unrelated labels doesn’t qualify for automatic inclusion. The unlabeled exception applies only to maintainer-linked fixes.

To disable automatic entries, remove the `bug_labels` line from the workflow file. Remove `with:` too if that leaves the block empty. Then set `"bug_labels": []` in [`fixlog.json`](GUIDE.md#edit-fixlogjson-by-hand).

### Troubleshooting missing fixes

| Situation | Why detection falls short | What you can do |
| --- | --- | --- |
| Someone manually closed the issue after merge. | GitHub identifies no closing change, even if the pull request says `Fixes #42`. Fixlog won’t infer closure from wording or timing. | [Add the fix manually](GUIDE.md#add-a-fix) or, if eligible, reopen the issue, [post a verification comment](#your-own-comment-names-your-pull-request), and close it again. |
| The closure timestamps differ by more than five seconds. | Fixlog can’t establish that both timestamps describe the same event. | Add the fix manually or follow the same verification-comment procedure. |
| GitHub links the pull request only in the sidebar. | The pull request text lacks an issue reference. | Add `Fixes #42` to the description, even after merge. The other inclusion requirements still apply. |
| GitHub search omits the change. | Search covers configured public repositories and can miss forks, branches, and historical activity. | [Add the fix manually](GUIDE.md#add-a-fix). |

## Contribution attribution

Fixlog identifies you by your **numeric GitHub account ID**. Your login, Git name, and email address alone can’t establish ownership. A sync stops if someone takes over your old login. Renaming your account also stops synchronization and requires a new log.

| Your role | Does Fixlog credit you? |
| --- | --- |
| You opened the pull request. | Yes, even if others wrote some of the code. |
| You contributed code to a pull request someone else opened. | Not for the pull request, which belongs to its author. A commit you wrote in it can still count once it reaches the default branch. |
| GitHub links the commit’s author to your account. | Yes, subject to the merge rules below. |
| The commit message names you in `Co-authored-by:`. | No. The trailer alone is insufficient. |
| You merged someone else’s pull request. | No, if GitHub or the merge message identifies that pull request, as the steps below explain. This holds even if GitHub lists you as the merge commit’s author. |
| You commented on the issue, received an assignment, or closed it. | None of these actions establishes authorship. |

### Merge attribution

When GitHub lists you as the author of a merge commit, Fixlog determines whose work the merge introduced.

1. **Look up the pull request.** If the associated pull requests identify one opener, credit that account. Conflicting openers leave the merge unattributed.
2. **Check older merge messages.** If GitHub supplies no association, look for a message such as `Merge pull request #12 from …`. If the message identifies no pull request either, credit the merge to you. Otherwise, look up the named pull request and verify that its final commit matches what was merged. A match establishes which pull request to use.
3. **Fall back to commit authors.** If the pull request is gone or its final commit doesn’t match, credit the single account that authored all commits the merge introduced.
4. **Leave an ambiguous fallback unattributed.** In step 3, nobody receives credit if multiple accounts contributed, GitHub can’t identify an author, or the comparison exceeds 250 results **including the merge itself**. A comparison with exactly 250 results can cover 249 introduced commits plus the merge. Fixlog ignores merge commits when identifying authors.

### If others wrote every commit

With [`skip_if_all_commits_by_others: true`](GUIDE.md#more-about-skip_if_all_commits_by_others), Fixlog checks commit authors for both automatic evidence paths. It excludes a fix only when it can establish that **every relevant commit belongs to another account**.

| Change under consideration | Commits examined |
| --- | --- |
| Your pull request, including one identified by a verification comment | The pull request’s commits |
| A merge or squash commit linked to a pull request | The underlying pull request’s commits, retrieved by Fixlog |
| A merge pushed without a pull request | The commits introduced by the merge |
| A commit without a pull request | No additional check. The commit already requires your authorship. |

Fixlog ignores merge commits within the set it examines. It keeps the fix if no other commits remain, GitHub can’t associate a commit with an account, or the list may be incomplete. For a pull request, 250 or more returned commits trigger this safeguard. For a direct merge comparison, the reported total must exceed 250, including the merge itself.

The two rules handle uncertainty differently. **Merge attribution** gives no credit when a pull request was merged and it can’t settle whose work that was. **The optional filter** requires evidence to remove credit already assigned.

- **Squashing into `dev`.** GitHub identifies the pull request opener as the author of the squash commit. Fixlog uses that attribution when `dev` merges. A regular merge preserves individual commit authors.
- **Manual full fixes.** The filter skips changes you linked with `--full`.
- **Unauthenticated syncs.** Without a token, Fixlog can’t ask GitHub which pull request closed an issue. As a result, `fixlog review` may suggest a fix that the filter would otherwise exclude.

## Manual overrides and revalidation

| Your action | Effect on an automatic link |
| --- | --- |
| Link a full fix (`--full`), link a partial contribution (`--partial`), or hide the entry | Your decision replaces the automatic link. |
| Add a title, description, or a reference to a **different** change | The automatic link remains eligible to count. |
| Classify the **same** issue and change with `--reference` | That pair can’t receive automatic credit or appear as a suggestion. For a pull request, this includes the commit that it was merged as. A reference to only that commit leaves the pull request eligible. A different change can still qualify. |
| Hide only a pull request | It can’t receive automatic credit or appear as a suggestion, and neither can the commit that it was merged as. After a rebase merge, that is only the last commit. A different change can still qualify. |

### When automatic links expire

Every sync rechecks visible automatic entries, even after someone edits the pull request description. Fixlog removes an automatic link when any of these conditions applies.

- Someone reopens the issue or closes it again without equivalent evidence.
- The issue now has a duplicate or “not planned” resolution.
- Label removal or a change to `bug_labels` makes the issue ineligible.
- You enable `skip_if_all_commits_by_others` and the [author check](#if-others-wrote-every-commit) establishes that others wrote every relevant commit.
- The default branch no longer contains the change.

Hidden automatic links wait until you unhide them before revalidation. If required evidence for a previously credited link can’t be retrieved, the sync stops before replacement. The exception is a repository that [only an account-wide search covers](#all-repositories-of-an-account) and that became private or disappeared. A newly discovered issue that no longer exists can simply be skipped. Earlier published versions remain available in Git history.

**What happens to the entry depends on what you saved.**

| Entry type | Outcome when the issue reopens |
| --- | --- |
| Entirely automatic | The entry disappears. |
| Automatic fix with details in `fixlog.json`, such as a custom title or linked test | The entry remains when the automatic link expires. It no longer counts and shows **Reported** if you opened the issue or **No attributable implementation** otherwise. |
| Manually linked fix | The entry keeps its fix. The notes indicate that the issue reopened. |

**Editing a closing reference.** Changing `Fixes #42` to `Partly fixes #42` doesn’t remove the entry if GitHub identified your pull request or commit as the closing change and a sync has already counted the fix. Link the change with `--partial` to stop counting it, and add a `--title` if the entry isn’t in `fixlog.json` yet.

### Removing a repository from your settings

Removing a repository removes its automatic entries from the log, unless `your-login/*` still covers it. This reflects your chosen scope and says nothing about whether those fixes occurred. If nothing in your settings covers it any more, remove your manual entries and exclusions for it too, or Fixlog will stop when it encounters them. Previously published entries remain in Git history.

## What each label means

The README links the change that counts as your fix. If no change counts, the row displays a status label. Expand **Show source links and notes** below the list to see each entry’s label and all associated changes.

When several changes belong to one entry, **the lowest rank number wins**. Rank 1 is highest. A tie goes to the newer change. If several counted fixes share the latest UTC date, the README links all of them. For an exact rank and date tie, the alphabetically last label wins. The table uses 1 for the highest priority. Internally the code uses larger numbers for higher priority.

| Label | Meaning | Counts | Rank |
| --- | --- | --- | --- |
| **Merged** | Your pull request merged and the default branch contains it. | Yes | 1 |
| **On default branch** | The default branch contains your commit. | Yes | 1 |
| **Partial contribution** | Your change is on the default branch and you linked it with `--partial`. | No | 2 |
| **In fork** | The linked change is on the default branch of a fork, which is a copy of a project. If the original project also contains it, link it there yourself. Fixlog won’t look for it there. This label doesn’t describe a pull request from a fork into the original project. | No | 3 |
| **In another repository** | The change is on the default branch of a different repository. Its presence there doesn’t establish adoption by the issue’s project. | No | 3 |
| **Merged into another branch** | Your pull request merged into a non-default branch, and the default branch doesn’t contain its merge commit. | No | 4 |
| **Historical merge only** | Your pull request merged into the default branch, but the branch no longer contains it, for example after a reset. | No | 4 |
| **Outside default branch** | The default branch doesn’t contain your commit. | No | 4 |
| **Proposed** | Your pull request remains open. | No | 5 |
| **Closed without merge** | Your pull request closed without merging. | No | 6 |
| **Reverted** | You [linked a revert](GUIDE.md#if-a-fix-was-undone-later) and that change is on the default branch. Fixlog doesn’t infer reverts from commit text. | No | 7 |
| **Reported** | You opened the issue and no fix of yours is linked, even if the issue is closed. | No | None |
| **No attributable implementation** | No fix of yours is linked. Someone else opened the issue or there’s no associated issue. | No | None |

### Checking the recorded evidence

The records identify the default-branch commit Fixlog used for comparison so anyone can repeat the check. With regular syncs, that saved commit can be up to a month old if nothing else in your log changed. See [when Fixlog saves a check](#fixlog-sync).

### README settings and monthly totals

- **Layout.** The default is a table. `layout: list` displays each entry on three lines. `layout: cards` displays each entry as [a card](GUIDE.md#more-about-layout): a picture that links to the issue, or to the change if there’s no issue. Below it is a button for each change that shares the fix and for each test linked to one of them. Without a fix, the label takes the place of the buttons.
- **Charts.** With `charts: true`, the README shows [two pictures](GUIDE.md#more-about-charts) of the listed fixes. Each fix counts once, in the month of its date in the list and for the project of its issue. The time chart ends with the month of the last saved check. Any fixes dated later share a last column of their own. A chart by year shows at most 60 years and puts older fixes in a first column of their own. Fixlog refuses [a color of your own](GUIDE.md#colors-of-your-own) if its contrast with the background is below 1.5 to 1 for the bars or 3 to 1 for text, by the formula of WCAG 2. The cards stand in a box that GitHub draws. If the contrast of the color of the project name and the buttons is below 3 to 1 there, they take the color of the title. A text color below that gives way to the one of the `github` theme.
- **Titles.** Automatic entries default to a title such as `Public issue #42`. With `issue_titles: true`, a sync can publish the current GitHub title, including edits by others. A custom title takes precedence. Titles over 240 characters or containing nonprintable characters fall back to the placeholder.
- **Date range.** `months` accepts 1–1,200 calendar months ending with the UTC month of the last saved check. For example, a March check with `months: 2` lists February and March. Earlier and future months stay in the records. Without a limit or a saved check date, the README lists all months. This setting doesn’t restrict discovery, revalidation, or daily results.

Without charts, once the listed fixes span at least three distinct months, the README displays a bar for each month with counted fixes below the list. With `charts: true`, the time chart takes its place. Each entry counts once, on the UTC date of its **latest** fix. Setting `months: 2` or lower hides the bars. [Daily results](#fixlog-today) preserve earlier fix dates for the same issue.

## What each command does

Run only one command at a time against a given log. Let Fixlog generate the README, its pictures and `data/records.json`. Avoid editing any of them directly.

| Command | Purpose | Contacts GitHub | Files written |
| --- | --- | --- | --- |
| `fixlog init` | [Start a log](GUIDE.md#start-without-github-actions) without GitHub Actions | No | `fixlog.json` |
| `fixlog sync` | Refresh GitHub evidence and update the log | Yes | Records, README and pictures |
| `fixlog add` | [Create or update an entry](GUIDE.md#add-a-fix) | No | `fixlog.json` |
| `fixlog exclude` | [Hide an entry or suggestion](GUIDE.md#hide-an-entry) | No | `fixlog.json` |
| `fixlog review` | List potential fixes and missing details | No | None |
| `fixlog today` | List counted fixes for a UTC date | No | None |
| `fixlog build` | Regenerate the README and pictures from configuration and saved records | No | README and pictures |
| `fixlog check` | Check the README and pictures against the configuration and saved records | No | None |

### `fixlog sync`

A local sync updates files without pushing them. It lists entries that newly count and entries that stopped counting, with links to each. GitHub Actions includes the same list in its commit message.

**Last saved check** in the README dates the most recent check written to the records. A later run can finish successfully without advancing that date.

| What changed | What Fixlog saves |
| --- | --- |
| GitHub evidence changed or a new UTC month began | Saves the complete check and updates the date. |
| Only a custom title, `layout`, `charts`, `theme` or a color changed | Updates the README and pictures, and retains the saved date. The records also keep a setting that comes from the workflow. With `issue_titles: true`, a new GitHub title, or a custom title that replaces one, changes the records and the date too. |
| Only new commits by others appeared in tracked projects | Saves nothing, unless this is the first sync to compare one of your changes with that project’s default branch. |
| Only the `fixlog review --all` inventory changed | The daily run skips publication. A new issue or commit alone won’t create a log commit. Fixlog saves the inventory with the next change, at the next month boundary, or when you run `fixlog sync` manually. A workflow settings change can also refresh the inventory without advancing the check date. |

**Older logs without a saved membership list** can establish a baseline. Logs containing retired independent attestations need [migration](GUIDE.md#upgrade-an-older-log). Other older logs still work. The date may be absent until the first sync after upgrading. That sync records the currently counted entries as a baseline and reports no individual changes because it lacks a previous list for comparison.

### `fixlog review`

For each potential fix and each entry missing a title, Fixlog prints an editable [`fixlog add` command](GUIDE.md#add-a-fix).

Fill in the empty title. Suggested links use `--reference` until you explicitly choose `--full`. Review also flags stale test paths. A test link stays valid only while a credited change matches its saved revision. A pull request and its merge commit can share that revision. Fixlog doesn’t run the test.

A suggestion stays in review until you link or hide it, the issue receives a full or partial fix, the [commit-author filter](#if-others-wrote-every-commit) leaves out its fix, the candidate falls outside [`since`](#what-since-leaves-out), or a sync no longer finds the reference. A `--reference` link removes that specific pair from suggestions, and for a pull request also the commit that it was merged as. References to other changes leave it in place.

`fixlog review --all` also lists public issues, pull requests, and commits of yours that are neither hidden themselves nor part of a visible entry. [Account-wide discovery](#all-repositories-of-an-account) can omit some results. Previously discovered IDs can persist outside the search window while the repository remains in scope and the IDs aren’t excluded. A listed ID doesn’t establish that the default branch still contains the change.

### `fixlog today`

This command reads saved records for the current UTC date. To inspect another day, supply `--date`.

```sh
fixlog today --date 2026-12-16
```

- **Pull requests** use the merge date.
- **Commits** use the committer date. It can precede the day the commit reached the default branch. Discovery uses the [author date](#what-since-leaves-out) for named repositories.
- **Multiple fixes for one bug** retain their individual dates. A newer fix doesn’t erase an older one from its original day.

Only [counted fixes](#what-each-label-means) appear. The list excludes suggestions, `--partial` and `--reference` changes, changes in forks, and fixes whose [linked revert](GUIDE.md#if-a-fix-was-undone-later) is on the default branch. A listing doesn’t establish that the issue is settled or that a test ran.

### `fixlog build` and `fixlog check`

Both commands work offline. `build` regenerates the README and pictures. `check` verifies that the local files agree. It can’t establish that the files are authentic or that the repositories remain public. Only `fixlog sync` refreshes GitHub evidence.

**After changing settings in `fixlog.json`, run `fixlog sync` first.** Local changes to `months`, `layout`, `charts`, `theme` and the colors only need a rebuild. If you edit workflow settings, run the workflow and pull its updated records before relying on them locally. Until the next sync, the README may overcount or undercount fixes or display outdated titles, and `check` may still pass.

## What a sync checks

**Missing evidence is different from evidence that a fix no longer qualifies.** When validation fails, Fixlog stops before writing and retains the last good version.

| Condition | Response |
| --- | --- |
| A named repository isn’t public | Fixlog checks visibility at both the start and end of a sync. It rejects private and internal repositories even if the token can read them. |
| A repository in your records isn’t public under its saved name | Fixlog looks it up by its ID, [follows a new name](#all-repositories-of-an-account), and stops without saving if GitHub’s answers contradict each other. |
| A response is malformed or missing a page | Stops without saving. |
| A search returns **1,000 or more** results | Stops because GitHub’s result cap prevents Fixlog from establishing completeness. |
| An account or repository ID changes, a repository changes fork status or default branch during sync, or a default-branch tip used for comparison moves during sync | Stops without saving. |
| The connection to GitHub drops, or GitHub returns HTTP 502, 503, or 504 | Retries after 2 seconds and then 6 seconds. If both retries fail, the sync stops. Try again later. |
| GitHub’s search quota runs out | Waits one minute. If the limit still prevents progress, the sync stops. Try again later. |
| A GitHub Actions run fails | The workflow commits no generated file unless both sync and check succeed. |

### Local file protection

Before saving, Fixlog checks that `fixlog.json` and the records still match what it read at startup. It refuses to overwrite an existing README or picture without a recognized Fixlog generation marker, and never deletes a picture without one. The records are replaced first when needed, followed by the pictures and then the README.

### Interrupted writes

Fixlog validates the new records and prepares all files before writing. It replaces each file in one operation. An interruption can leave the files out of sync if it occurs between replacements, even though each file is complete. A killed command also leaves the file `.fixlog.lock`, which blocks the next command that writes files. Make sure no other Fixlog command is running, delete that file, and [run `fixlog build`](GUIDE.md#after-an-interrupted-command) to regenerate the README and pictures from the saved records.

### Authentication and rate limits

These are reference quotas from the project documentation. Actual quotas depend on GitHub and the token. Fixlog responds to API limits rather than enforcing these numbers itself. GitHub Actions supplies a token on every run. For local use, set the `FIXLOG_GITHUB_TOKEN` environment variable to provide one.

| Capability | With a token | Without a token |
| --- | --- | --- |
| Requests per hour | Typically 1,000 or more, depending on token type | 60 shared by everyone using the same public IP address |
| Searches per minute | 30 | 10 |
| Identify the pull request that closed an issue | GitHub supplies the association. | GitHub omits the association. |

Without a token, an existing fix that relies on this association keeps counting if all other conditions still hold and the issue hasn’t closed again. A new candidate that needs the association and lacks independent maintainer evidence waits in `fixlog review`, and the sync reports why.

## Publishing with GitHub Actions

The [reusable workflow](.github/workflows/fixlog.yml) enables publishing with `commit: true`. The [standalone action](action.yml) defaults to `commit: false`. In that mode it runs `sync --changes-only` and `check` in the workspace and skips the publication checks, commit, and push.

With publishing enabled, the workflow follows these steps.

1. Confirm that the workflow has the latest commit on the log’s default branch and that `fixlog.json` has no uncommitted changes.
2. Run the sync and check the generated output.
3. Recheck the branch. If the remote default branch or its tip no longer matches the checkout, stop without publishing. Start a fresh run on the current branch.
4. Commit and push the README, records and pictures if they changed. With the supplied GitHub token, the resulting push doesn’t trigger another refresh.

**“No generated changes to publish”** means the run found nothing it had to save.

GitHub supplies the workflow token for both reading and pushing. You don’t need to create or store one. Publishing requires `contents: write` and checkout credentials. The supplied token can write only to the repository running the workflow, so the schedule belongs in your log repository. Branch rules may require a different publication method.

## Development and testing

Run the unit tests from the project directory.

```sh
python3 -B -m unittest discover -v
```

The tests use a simulated GitHub and a few saved GitHub responses. They require no network connection, password, or token. A second job on GitHub runs the standalone action as a log repository would, using live GitHub responses. It publishes nothing and checks that a second run changes nothing.

Fixlog uses Black for formatting. See `.github/workflows/test.yml` for the formatting check command.

# How Fixlog works

Fixlog reads your public work on GitHub, finds the bugs that your changes closed, and lists them in one README. This page has the exact rules: how Fixlog decides, and what it checks before it saves anything.

An **entry** is one bug in your log, and a **change** is a pull request or a commit. A change **counts** as your fix if it is yours and on the default branch of the issue's own project. At a **sync**, Fixlog asks GitHub again and updates the README and the **records**, the file `data/records.json`. The steps for using Fixlog are in the [guide](GUIDE.md).

- [From a bug to your log](#from-a-bug-to-your-log)
- [What gets added automatically?](#what-gets-added-automatically)
- [Whose change it is](#whose-change-it-is)
- [Where Fixlog looks](#where-fixlog-looks)
- [What each label means](#what-each-label-means)
- [What each command does](#what-each-command-does)
- [What a run on GitHub does](#what-a-run-on-github-does)
- [What a sync checks](#what-a-sync-checks)
- [Work on Fixlog itself](#work-on-fixlog-itself)

## From a bug to your log

Each sync takes the same five steps:

```mermaid
flowchart TD
    look["Step 1: Search the repositories<br>in your settings"]
    collect["Step 2: Collect possible fixes,<br>your changes that name an issue"]
    choice["Step 3: Take out what you hid<br>or linked yourself"]
    proof{"Step 4: Is there proof that<br>your change fixed the bug?"}
    entry["It becomes an entry in your log"]
    review["It waits in fixlog review"]
    save["Step 5: Check the projects again,<br>then save what changed"]
    look --> collect --> choice --> proof
    proof -- "Yes" --> entry --> save
    proof -- "No" --> review --> save
```

1. **Search.** Your settings say [where Fixlog looks](#where-fixlog-looks), and since when.
2. **Collect.** The texts of your pull requests and commits show which issues they are about. The automatic entries that your log already has are looked at again too.
3. **Your choices.** For what you hid or linked yourself, Fixlog looks for no proof, because [your own choice comes first](#your-own-choice-comes-first). A change that you linked still has to be yours and on the default branch to count.
4. **Proof.** GitHub, or your own comment, has to name the change that fixed the bug, and the change has to be [yours](#whose-change-it-is). [What gets added automatically?](#what-gets-added-automatically) has the exact conditions.
5. **Check and save.** Fixlog asks GitHub once more whether the projects and your account are still the same. If something is missing or different, [it stops](#what-a-sync-checks), and your log stays as it was.

### One bug, all the way through

Your log covers the made-up project `example/project`, which marks its bugs with the label `bug`.

| What happens on GitHub | What the next sync does with it |
| --- | --- |
| **The bug is reported.** Someone else opens issue #42, and it gets the label `bug`. | It adds nothing, because no change of yours names the issue. |
| **You open pull request #51.** Its description says `Fixes #42`. | It collects a possible fix. `fixlog review` lists it, but the list in your README stays the same: these words say what the pull request is for, not that the bug is fixed. |
| **The pull request is merged.** GitHub closes issue #42, and notes that pull request #51 closed it. | It has its proof, and adds an entry with the day of the merge. In your README, the entry gets Fixlog's own label **Merged**. |
| **You give the entry a title and link its test,** with [`fixlog add`](GUIDE.md#link-a-test-or-a-commit). | It shows your title, and links the test as it was in the merged fix. |

Your README then has this row. The problem, the fix and the test are links there.

| Date | Project | Problem | Fix | Test |
| --- | --- | --- | --- | --- |
| 2026‑12‑16 | example/project | Changing display units changed the total | PR #51 | test |

The records keep what this rests on: GitHub's closing event, the issue's label `bug`, the merge commit, and the commit of the default branch that Fixlog compared it with. Anyone can look these up.

**If the bug comes back** and someone reopens issue #42, the proof no longer holds, and the next sync stops counting the fix. The entry itself only stays because the title and the test are yours. [Without anything of yours](#when-an-automatic-entry-goes-away), it goes away.

## What gets added automatically?

Fixlog adds an entry when GitHub shows which of your changes closed a bug. There are two kinds of proof:

| Proof | When you have it |
| --- | --- |
| [GitHub names your change](#github-names-your-change) | The usual way: GitHub closed the issue at the merge or the push, because your change says `Fixes #42`. |
| [Your own comment names your pull request](#your-own-comment-names-your-pull-request) | In a public repository that you own, you closed the issue by hand, after you checked the merged fix. |

**None of the words that name an issue count as proof,** neither `Fixes #42` nor `Refs #42`. They only show Fixlog where to look.

If a change of yours names an issue but the conditions below aren't all met, the possible fix waits in [`fixlog review`](#fixlog-review). Two kinds don't show up there: a commit without a pull request if you [track a whole account](#all-repositories-of-an-account), and a fix that is left out because [others wrote every commit](#if-others-wrote-every-commit).

### GitHub names your change

All of this has to be true:

| Condition | Why, or what it means |
| --- | --- |
| Your pull request or commit says `Fixes #42`, or [another of these words](#the-words-that-name-an-issue), with the issue's number. | This is how Fixlog finds it. `Refs #42` isn't enough here. |
| The issue is closed as completed, and it has one of your [bug labels](#which-labels-mark-a-bug). | Fixlog adds no fix for an issue that was closed as "not planned" or as a duplicate. |
| GitHub names that pull request or commit as what closed the issue, and the issue wasn't reopened since. | GitHub notes this down when it closes an issue at a merge or a push, not when someone closes it by hand. |
| The two closing times that GitHub keeps are at most five seconds apart. | One is on the issue, the other in its list of events, the timeline. They often differ by a second. |
| The pull request or commit is [yours](#whose-change-it-is). | If GitHub names the commit that merged your pull request, the pull request counts. |
| It is in the same repository, the default branch has it now, and the repository isn't a fork. | A change that is only in a copy or in another branch [doesn't count](#what-each-label-means). |

Someone else can have closed the issue or merged the pull request.

**Special cases**

- **Pull requests into a branch such as `dev`:** GitHub closes the issue when the fix reaches the default branch, and names the commit or pull request that says `Fixes #42` there. A pull request into `dev` counts if GitHub names its merge commit and the default branch has that commit. If `dev` arrives as one squashed commit, the default branch doesn't have that merge commit, so the pull request into `dev` doesn't count.
- **One pull request for several fixes,** such as a release, counts for every issue that it closes, for the person who opened it. If one of these fixes is someone else's work, [hide that entry](GUIDE.md#hide-an-entry).

### Your own comment names your pull request

If you close an issue by hand, for example because you check the merged fix first, GitHub names no change. In a public repository that you own, your own comment can fill that gap. Do it in this order:

1. Write `Refs #42` in the pull request, and merge it. With `Fixes #42`, GitHub would close the issue at the merge.
2. Write the comment on the issue.
3. Close the issue as completed. Don't edit the comment after that.

The comment starts with this sentence, word for word, with your own branch, commit and pull request. Only a heading may come before it.

``Verified on `trunk` at [aaaaaaa](https://github.com/example/project/commit/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa) after [PR #51](https://github.com/example/project/pull/51).``

Here `trunk` is the branch that the pull request was merged into, and the first link leads to the merge commit. All of this has to be true too:

| | Condition |
| --- | --- |
| **The comment** | It is the last of your comments on the issue that you wrote or edited before the issue was closed. If you edit another one later, nothing changes. |
| | It doesn't call the fix partial or unfinished, for example with `partly fixed`, `not fixed`, `still fails` or `pending verification`. |
| **The issue** | You closed it as completed. Someone else can have reported it. |
| | It has one of your bug labels, or no label at all. |
| | Its timeline names that pull request and its merge commit. |
| **The pull request** | It says `Fixes #42`, or it has a line that starts with `Refs #42`. Neither its title nor its description says `partly fixes #42` or the like. |
| | You opened it. It was merged, the default branch has its merge commit now, and the repository isn't a fork. |
| **GitHub** | It doesn't name another pull request as what closed the issue. Fixlog can only ask this with a token, which every run on GitHub has. |

**Such an entry rests on your word,** and `fixlog today` marks it as `maintainer-linked`. Fixlog doesn't repeat your check, doesn't compare the two closing times, and can't tell from an issue without a label that it was a bug.

**Special cases**

- **If the issue is reopened,** write a new comment before you close it again.
- **If your comments name different pull requests,** Fixlog doesn't pick the newer one. They wait in `fixlog review`.

### Which labels mark a bug

The label is `bug` unless you set [`bug_labels`](GUIDE.md#change-a-setting). Upper and lower case make no difference. If an issue has only other labels, Fixlog doesn't add its fix by itself.

**To turn automatic entries off,** delete the `bug_labels` line from the workflow file, and the `with:` line too if nothing is left under it. Then write `"bug_labels": []` in [`fixlog.json`](GUIDE.md#edit-fixlogjson-by-hand).

### Your own choice comes first

| What you do | What happens to the automatic link |
| --- | --- |
| You link a change as the whole fix (`--full`) or as a part of it (`--partial`), or hide the entry | Your choice replaces what Fixlog found by itself. |
| You only type a title or a description, or add another change that isn't the fix (`--reference`) | The automatic link stays and still counts. |

### What Fixlog can't find by itself

| What happened | Why Fixlog can't tell | What you can do |
| --- | --- | --- |
| The issue was closed by hand after the merge. | GitHub names no change then, even if your pull request says `Fixes #42`. Fixlog doesn't guess from times or words. | Only two things help: [your own comment](#your-own-comment-names-your-pull-request) that names your pull request, written before the issue is closed, or [adding the fix yourself](GUIDE.md#add-a-fix). For the comment, you can reopen the issue and close it again. |
| The two closing times are more than five seconds apart. | Fixlog can't be sure that both mean the same closing. | The same two things. |
| The pull request is only linked in GitHub's sidebar. | Its text doesn't name the issue. | Add `Fixes #42` to its description. That also works after the merge. |
| GitHub's search doesn't return the change. | The search covers the public repositories in your settings, not all forks, all branches or everything that ever happened on GitHub. | [Add the fix yourself](GUIDE.md#add-a-fix). |

### When an automatic entry goes away

Every sync checks the automatic entries again, even if the description of the pull request has changed since. An entry goes away if:

- the issue is reopened, or closed once more without the same proof,
- the issue is now closed as "not planned" or as a duplicate,
- the issue loses its bug label, or you change `bug_labels`,
- you set `skip_if_all_commits_by_others`, and [no commit in the change can be yours](#if-others-wrote-every-commit), or
- the change is no longer on the default branch.

If GitHub's answer is missing or incomplete, nothing is replaced. Earlier versions of your log stay in its Git history.

**Special cases**

- **If the entry is in your `fixlog.json` too,** for example with a title of your own or a linked test, it stays, but it no longer counts. It then shows the label **No attributable implementation**, or **Reported** if you opened the issue.
- **If you change `Fixes #42` to `Partly fixes #42` later,** the entry stays if GitHub named your pull request or commit. To stop counting it, link the change with `--partial`.

## Whose change it is

| What you did | Is the change yours? |
| --- | --- |
| You opened the pull request. | Yes, even if others wrote some of its lines. |
| Someone else opened the pull request. | No, the pull request is theirs, even if you wrote some of its lines. |
| You wrote the commit: GitHub links its author to your account. | Yes |
| A line such as `Co-authored-by:` in the commit message names you. | No |
| You merged someone else's pull request. | No. The merge commit isn't your change, even though GitHub names you as its author. |
| You commented on the issue, were assigned to it or closed it. | No |

**Fixlog knows you by the number of your GitHub account,** not by your login, your Git name or your email address. If someone else takes over your old login, a sync stops instead of adding their work to your log. It also stops after you rename your account: that needs a new log.

### Who a merge belongs to

If GitHub names a merge commit with you as its author, Fixlog finds out whose work you merged:

1. It asks GitHub who opened the pull request.
2. For many old merges GitHub doesn't say which pull request it was. Then Fixlog looks up the one that the message names, as in `Merge pull request #12 from …`, and checks that its last commit is what was merged. If the message names none either, the merge is yours.
3. If that commit isn't what was merged, or the pull request is gone, the merge belongs to the account that wrote all the commits it brought in.
4. If several accounts wrote these commits, if GitHub can't name one of them, or if there are 250 commits or more, the merge counts for nobody.

### If others wrote every commit

With [`skip_if_all_commits_by_others: true`](GUIDE.md#more-about-skip_if_all_commits_by_others), Fixlog also asks GitHub who wrote the commits, for every fix that it found by itself or through [your own comment](#your-own-comment-names-your-pull-request). It leaves the fix out if each commit belongs to a GitHub account other than yours.

**Which commits it looks at**

| What counts as the fix | The commits |
| --- | --- |
| Your pull request, also one that your comment names | Those of the pull request |
| A merge commit or a squashed commit | Those of the pull request behind it, which Fixlog looks up |
| A merge that you pushed without a pull request | Those that the merge brought in |
| Any other commit | None. It counts only if you wrote it, so it stays. |

Merges among the commits aren't looked at. If there is nothing else, the fix stays.

**Special cases**

- **The fix also stays** if GitHub links one of the commits to no account, or if there are 250 commits or more, because GitHub doesn't list them all.
- **If you squash a pull request into a branch such as `dev`,** GitHub shows whoever opened that pull request as the author of the squashed commit. Fixlog goes by that when `dev` is merged. With a merge commit in place of a squash, each commit keeps its author.
- **A change that you linked yourself** with `--full` isn't checked.
- **Without a token,** Fixlog can't ask which pull request closed an issue. Then `fixlog review` can suggest a fix that this setting would leave out.

## Where Fixlog looks

Fixlog searches the public repositories in your [`repositories`](GUIDE.md#change-a-setting) setting for your issues, pull requests and commits. Then it reads the texts of the pull requests and commits for the issues that they name. For a whole account, it [finds commits another way](#all-repositories-of-an-account).

### The words that name an issue

| Where | What Fixlog looks for |
| --- | --- |
| Titles and descriptions of your pull requests, and messages of your commits | `Fixes #42`, `Closes #42` or `Resolves #42`, also in the middle of a sentence. Other forms such as `fix` or `closed` work too. |
| Your pull requests only | Lines that start with `Refs`, such as `Refs #42, #43` |

- The issue has to be in the same repository.
- After `Fixes` and the like, the full link to the issue works too, in place of `#42`. A `Refs` line takes only numbers.
- To name two issues with `Fixes`, repeat the word: `Fixes #42, fixes #43`. After `Refs`, a list is enough.

### What `since` leaves out

With `since`, Fixlog searches only for:

- issues that you opened on that day or later,
- pull requests that were updated since then, and
- commits with an author date since then.

The days are in UTC. The entries that your log already has are checked however old they are, both your own and the automatic ones. An old pull request that was updated lately isn't a fix for that reason alone: it needs the same proof.

### All repositories of an account

`your-login/*` covers every public repository of that account or organization, also new ones. Forks and private repositories are left out.

Fixlog searches the whole account at once and then reads only the repositories where a change of yours names an issue. This works differently from listing each repository by name:

| | `your-login/*` | `your-login/tool` |
| --- | --- | --- |
| **Commits without a pull request** | Fixlog starts from the closed issues with a bug label and looks up the commit that closed each one. For these, `since` means the day the issue was closed. | It searches all your commits that `since` covers. |
| **`fixlog review --all`** | Commits that GitHub doesn't name as closing a bug are missing, also from `fixlog review` without `--all`. Repositories where no change of yours names an issue are missing too. | Neither is missing. |
| **Searches** | About as many for all repositories together as for one that is listed by name | At least three for each repository |

**To see everything from one repository,** list it by name as well: `your-login/*, your-login/tool`

**A repository that becomes private or disappears** leaves your log with all its automatic entries, hidden ones included. If an entry that you added yourself names it, Fixlog stops and says so, unless you hid that entry. Then the records keep the repository's name and ID.

**Speed:** GitHub allows only [so many searches a minute](#with-and-without-a-token). When they are used up, Fixlog says so, waits a minute and goes on.

## What each label means

The list in your README links the change that counts as your fix. If none counts, it shows a label instead. Below the list, the part **Show source links and notes** gives the label of every entry and lists all its changes.

**Counts** says whether the change is listed as your fix. **Rank** matters if an entry has several changes: the one with the best rank gives the label, and 1 is the best. If two have the same rank, it is the newer one. If two fixes are from the same day (UTC), the list links both.

| Label | What it means | Counts | Rank |
|---|---|---|---|
| **Merged** | Your pull request was merged, and the default branch has it. | Yes | 1 |
| **On default branch** | Your commit is on the default branch. | Yes | 1 |
| **Partial contribution** | Your change is merged, but you linked it with `--partial`. | No | 2 |
| **In fork** | The change you linked is in a copy (fork) of the project. If the original project has it too, link it there: Fixlog doesn't look for it. A pull request from your fork to the original project isn't meant here. | No | 3 |
| **In another repository** | Your change is in a different repository than the issue. That doesn't mean that the issue's project took it. | No | 3 |
| **Merged into another branch** | Your pull request went into a branch that isn't the default one, and the default branch doesn't have it. | No | 4 |
| **Historical merge only** | Your pull request was merged into the default branch, but the branch no longer has it, for example because it was reset. | No | 4 |
| **Outside default branch** | Your commit isn't on the default branch. | No | 4 |
| **Proposed** | Your pull request is still open. | No | 5 |
| **Closed without merge** | Your pull request was closed and never merged. | No | 6 |
| **Reverted** | A later change that you named [undid it](GUIDE.md#if-a-fix-was-undone-later). | No | 7 |
| **Reported** | You opened the issue, and no fix of yours is linked. That holds for a closed issue too. | No | None |
| **No attributable implementation** | No fix of yours is linked, and someone else opened the issue or there is none. | No | None |

**If an issue is reopened,** an entry that you added yourself keeps its fix, and its notes say that the issue is open again. An automatic entry [goes away](#when-an-automatic-entry-goes-away).

### What a counted fix proves

It says that the change was on the default branch at the last sync. It **doesn't prove** that the bug is gone, that the change was released or that it runs anywhere.

The records name the commit that Fixlog compared it with, so anyone can compare again. That commit can be up to a month old if nothing else in your log changed.

### Fixes per month

Once the fixes in the list fall into three different months, the README shows a bar for each month below the list. Every entry counts once, on the day of its latest fix (UTC). With `months: 2` or less, there are no bars.

## What each command does

| Command | What it does | Asks GitHub | Writes |
|---|---|---|---|
| `fixlog init` | [Starts a log](GUIDE.md#start-without-github-actions) without GitHub Actions | No | `fixlog.json` |
| `fixlog sync` | Gets the newest facts from GitHub and updates your log | Yes | The records and the README |
| `fixlog add` | [Adds](GUIDE.md#add-a-fix) or changes an entry | No | `fixlog.json` |
| `fixlog exclude` | [Hides](GUIDE.md#hide-an-entry) an entry or a suggestion | No | `fixlog.json` |
| `fixlog review` | Lists what may be missing | No | Nothing |
| `fixlog today` | Lists the fixes of one day | No | Nothing |
| `fixlog build` | Writes the README again, from `fixlog.json` and the records | No | The README |
| `fixlog check` | Checks that the README fits `fixlog.json` and the records | No | Nothing |

Don't edit the README or the records yourself, and don't run two of these commands on one log at the same time.

### `fixlog sync`

It changes the files on your computer and pushes nothing. Then it lists the entries that newly count and those that no longer do, each with its link. On GitHub, the same list goes into the commit message.

**"Last saved check"** in your README is the day of the last check that was saved, not of the last run:

| What changed since then | What a sync saves |
| --- | --- |
| The facts from GitHub, or the month (UTC) | Its whole check, and the day changes. |
| A title or the `layout` | The README, but this day stays. |
| Only commits in your projects | Nothing, unless it had saved no commit for that project's default branch yet. |
| Only the list of `fixlog review --all` | Nothing in the daily run, so a new issue or commit by itself makes no commit in your log. That list is saved with the next change, also if only a setting changed, in the next month, or when you run `fixlog sync` yourself. |

**A log from an older Fixlog** still works, but may show no date until its next sync. Its first sync can't know what is new, so it names no entries and only saves a starting list: the ones that count now.

### `fixlog review`

It prints a ready-made [`add`](GUIDE.md#add-a-fix) command for each possible fix, and for each entry that still needs a title.

A possible fix isn't a confirmed one. It stays on the list until you link or hide it, until the issue has a full or partial fix, or until your [`since`](#what-since-leaves-out) no longer covers it. A reference to another change doesn't remove it.

With `--all`, it also lists your public issues, pull requests and commits that are in no entry and not hidden. With `your-login/*`, [some of them are missing](#all-repositories-of-an-account). An ID stays on that list once it was found, so the list doesn't say that a change is still on a default branch.

### `fixlog today`

It lists the fixes that the records hold for today's date in UTC. For another day, name it:

```sh
fixlog today --date 2026-12-16
```

- **The day of a fix:** for a pull request, it is when it was merged. For a commit, it is the committer date, which can be earlier than the day the commit reached the default branch.
- **What isn't on it:** only [what counts](#what-each-label-means) is on this list, so it has no suggestions, no `--partial` or `--reference` changes, nothing from a fork, and nothing that you marked as [undone](GUIDE.md#if-a-fix-was-undone-later).
- **An older fix** keeps its own day, even if the same bug got a newer one.
- **What it doesn't say:** a fix on this list doesn't mean that the issue is settled or that a test ran.

### `fixlog build` and `fixlog check`

Both work without a network connection. `check` tells you that the files fit together, not that they are genuine or that the repositories are still public. Only a sync asks GitHub again.

**After you change a setting in `fixlog.json`,** run `fixlog sync` first. `build` and `check` still go by what the last sync found. Until the next one, the README can show too many fixes, too few, or old titles, and `check` may not notice. Only `months` and `layout` need no sync.

## What a run on GitHub does

1. It checks that it has the newest commit of your log's default branch, and that `fixlog.json` has no changes that aren't committed.
2. It syncs, and checks the result.
3. It checks the branch again. If something was pushed in the meantime, it stops and publishes nothing.
4. It commits the README and the records if they changed. That commit doesn't start another run.

"No generated changes to publish" means that your log was up to date at that moment.

**You don't need to create or store a token.** The run uses the one that GitHub gives to every workflow, for reading and for the push. It can only write to the repository that the workflow is in, which is why the schedule is in your log and not in Fixlog.

If your log has branch rules, they may require another way to publish.

## What a sync checks

**A missing answer never means "no fix".** When a sync stops, it writes nothing, and your log keeps its last good version.

| What can go wrong | What Fixlog does |
| --- | --- |
| **A repository isn't public.** | At the start and at the end of a sync, GitHub has to say that each repository listed by name is public. Otherwise nothing is written. A private or internal repository is refused, even if your token could read it. |
| **An answer isn't complete:** it is malformed or cut short, or a page of results is missing. | It stops. |
| **A search finds 1,000 results or more.** | It stops, because GitHub doesn't return more than that. |
| **A repository or an account is no longer the same one.** | It stops. |
| **GitHub is down** and answers with HTTP 502, 503 or 504. | It tries twice more. If that doesn't help, it stops, and you try again later. |
| **The [search limit](#all-repositories-of-an-account) is used up.** | It waits. If that doesn't help, it stops, and you try again later. |
| **A command is killed halfway.** | No file is half written. Fixlog prepares and checks the records and the README before it writes them, and replaces each file in one step. If it was killed between the two, [`fixlog build`](GUIDE.md#after-an-interrupted-command) puts that right. |
| **A run on GitHub fails.** | Neither file is committed unless the sync and the check both succeed. |

### With and without a token

The runs on GitHub always have a token. On your computer, you can put one in the environment variable `FIXLOG_GITHUB_TOKEN`.

| | With a token | Without one |
| --- | --- | --- |
| **Requests in an hour** | At least 1,000 | 60, for everyone behind your internet address |
| **Searches in a minute** | 30 | 10 |
| **Which pull request closed an issue** | GitHub says it. | GitHub doesn't say it. A fix of this kind that already counts stays as long as the rest still holds and the issue wasn't closed again. A new one waits in `fixlog review`, and the sync says so. |

### If you take a repository out of your settings

Its automatic entries leave the log. That is your choice, and it doesn't say that there were no fixes. Take out your own entries for it too, because Fixlog stops at them. What your log has already published stays in its Git history.

## Work on Fixlog itself

```sh
python3 -B -m unittest discover -v
```

The tests use made-up public records. They need no network connection and no password or token. On GitHub, a second job also runs the action the way a log does, with GitHub's real answers. The code is formatted with Black, and `.github/workflows/test.yml` has the command that checks it.

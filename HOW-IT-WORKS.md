# How Fixlog works

These are the exact rules. The [guide](GUIDE.md) has the steps for using Fixlog, and explains the words entry, change, counts, records and sync.

- [What gets added automatically?](#what-gets-added-automatically)
- [What each label means](#what-each-label-means)
- [What each command does](#what-each-command-does)
- [What a run on GitHub does](#what-a-run-on-github-does)
- [What a sync checks](#what-a-sync-checks)
- [Work on Fixlog itself](#work-on-fixlog-itself)

## What gets added automatically?

Fixlog adds an entry when GitHub shows which of your changes closed a bug. If a change of yours names an issue but the conditions below aren't all met, the possible fix waits in `fixlog review`. There are two exceptions: a commit without a pull request if you [track a whole account](#all-repositories-of-an-account), and an issue whose fix is left out because [others wrote every commit](#if-others-wrote-every-commit).

**Where it looks:** Fixlog reads the titles and descriptions of your pull requests and the messages of your commits for `Fixes #42`, `Closes #42` or `Resolves #42`, also in the middle of a sentence. Other forms such as `fix` or `closed` work too, and so does the full link to an issue in place of `#42`. The issue has to be in the same repository. To name two issues, repeat the word: `Fixes #42, fixes #43`. In a pull request, Fixlog also reads lines that start with `Refs`, such as `Refs #42, #43`. All these words only show Fixlog where to look. They never count as proof.

There are two kinds of proof.

### GitHub names your change

All of this has to be true:

- Your pull request or commit says `Fixes #42`, or another of these words, with the issue's number.
- The issue is closed as completed, and it has one of your bug labels.
- GitHub names that pull request or commit as what closed the issue, and the issue wasn't reopened since. GitHub notes this down when it closes an issue at a merge or a push. If someone closed the issue by hand, it names nothing.
- The timeline and the issue give the same closing time, or times at most five seconds apart. GitHub writes the two separately, so they often differ by a second.
- The pull request or commit is [yours](#whose-change-it-is). If GitHub names the commit that merged your pull request, the pull request counts.
- It is in the same repository, the default branch has it now, and the repository isn't a fork.

Someone else can have closed the issue or merged the pull request.

**Pull requests into a branch such as `dev`:** GitHub closes the issue when the fix reaches the default branch, and names the commit or pull request that says `Fixes #42` there. A pull request into `dev` counts if GitHub names its merge commit and the default branch has that commit. If `dev` arrives as one squashed commit, the default branch doesn't have it.

**One pull request for several fixes,** such as a release, counts for every issue that it closes, for the person who opened it. If one of these fixes is someone else's work, [hide that entry](GUIDE.md#hide-an-entry).

### Your own comment names your pull request

If you close an issue by hand, for example because you check the merged fix first, GitHub names no change. In a public repository that you own, your own comment can fill that gap. Do it in this order: merge the pull request, write the comment, close the issue. Write `Refs #42` in the pull request, because `Fixes #42` makes GitHub close the issue at the merge. Don't edit the comment after you closed the issue. If the issue is reopened, write a new comment before you close it again.

The comment starts with this sentence, word for word, with your own branch, commit and pull request. Only a heading may come before it.

``Verified on `trunk` at [aaaaaaa](https://github.com/example/project/commit/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa) after [PR #51](https://github.com/example/project/pull/51).``

Here `trunk` is the branch that the pull request was merged into, and the first link leads to the merge commit. All of this has to be true too:

- The pull request says `Fixes #42`, or it has a line that starts with `Refs #42`.
- Of all your comments on the issue, it is the one that you wrote or edited last before the issue was closed. Editing another one after that changes nothing.
- You closed the issue as completed. Someone else can have reported it.
- The issue has one of your bug labels, or no label at all.
- You opened the pull request. It was merged, the default branch has its merge commit now, and the repository isn't a fork.
- The issue's timeline names that pull request and its merge commit.
- The comment doesn't call the fix partial or unfinished, for example with `partly fixed`, `not fixed`, `still fails` or `pending verification`. Neither the title nor the description of the pull request says `partly fixes #42` or the like.
- GitHub doesn't name another pull request as what closed the issue. Fixlog can only ask this with a token, which every run on GitHub has.

Such an entry rests on your word, and `fixlog today` marks it as `maintainer-linked`. Fixlog doesn't repeat your check, doesn't compare the two closing times, and can't tell from an issue without a label that it was a bug. If your comments name different pull requests, Fixlog doesn't pick the newer one. They wait in `fixlog review`.

### Which labels mark a bug

The label is `bug` unless you set [`bug_labels`](GUIDE.md#change-a-setting). Upper and lower case make no difference. If an issue has only other labels, Fixlog doesn't add its fix by itself.

**To turn automatic entries off,** delete the `bug_labels` line from the workflow file, and the `with:` line too if nothing is left under it. Then write `"bug_labels": []` in [`fixlog.json`](GUIDE.md#edit-fixlogjson-by-hand).

### Your own choice comes first

- If you link a change with `--full` or `--partial`, or hide the entry, that replaces what Fixlog found by itself.
- If you only type a title or a description, or add another change as a `--reference`, the automatic link stays and still counts.

### What Fixlog can't find by itself

- **An issue that was closed by hand after the merge:** GitHub names no change then, even if your pull request says `Fixes #42`. The same goes for two closing times that are further apart. Fixlog doesn't guess from times or words. Such a fix only counts if [your own comment named your pull request](#your-own-comment-names-your-pull-request) before you closed the issue, or once you [add it yourself](GUIDE.md#add-a-fix).
- **A pull request that is only linked in GitHub's sidebar:** add `Fixes #42` to its description. That also works after the merge.
- **A change that GitHub's search doesn't return:** [add it yourself](GUIDE.md#add-a-fix).

The search covers the public repositories in your settings, not all forks, all branches or everything that ever happened on GitHub.

### When an automatic entry goes away

Every sync checks the automatic entries again, even if the description of the pull request has changed since. An entry goes away if:

- the issue is reopened, or closed once more without the same proof,
- the issue is now closed as "not planned",
- the issue loses its bug label, or you change `bug_labels`,
- you set `skip_if_all_commits_by_others`, and [no commit in the change can be yours](#if-others-wrote-every-commit), or
- the change is no longer on the default branch.

If GitHub named your pull request or commit, the entry stays even after you change `Fixes #42` to `Partly fixes #42`. To stop counting it, link the change with `--partial`.

If the entry is in your `fixlog.json` too, for example with a title of your own or a linked test, it stays, but it no longer counts. It then shows the label **No attributable implementation**, or **Reported** if you opened the issue.

Earlier versions of your log stay in its Git history. If GitHub's answer is missing or incomplete, nothing is replaced.

### What `since` leaves out

With `since`, Fixlog looks for issues that you opened on that day or later, pull requests that were updated since then, and commits with an author date since then. The days are in UTC. Entries that you added yourself are checked however old they are. An old pull request that was updated lately isn't a fix for that reason alone: it needs the same proof.

### Whose change it is

Fixlog knows you by the number of your GitHub account, not by your login, your Git name or your email address. If someone else takes over your old login, a sync stops instead of adding their work to your log. It also stops after you rename your account: that needs a new log.

- A pull request belongs to the account that opened it, even if others wrote some of its lines.
- A commit belongs to the GitHub account that its author is linked to. A line such as `Co-authored-by:` in a commit message doesn't make it yours.
- If you merge someone else's pull request, the merge commit isn't your change, even though GitHub names you as its author. Fixlog asks GitHub who opened the pull request.
- For many old merges GitHub doesn't say which pull request it was. Then Fixlog looks up the one that the message names, as in `Merge pull request #12 from …`, and checks that its last commit is what was merged. If it isn't, or the pull request is gone, the merge belongs to the account that wrote all the commits it brought in. If several accounts did, if GitHub can't name one of them, or if there are 250 commits or more, the merge counts for nobody.
- Commenting on an issue, being assigned to it or closing it doesn't make a change yours.

### If others wrote every commit

With [`skip_if_all_commits_by_others: true`](GUIDE.md#more-about-skip_if_all_commits_by_others), Fixlog also asks GitHub who wrote the commits, for every fix that it found by itself or through [your own comment](#your-own-comment-names-your-pull-request). It leaves the fix out if each commit belongs to a GitHub account other than yours.

- **Which commits:** those of the pull request. If GitHub names a merge commit or a squashed commit as what closed the issue, Fixlog looks up the pull request behind it. For a merge that you pushed without a pull request, it takes the commits that the merge brought in. Any other commit counts only if you wrote it, so it stays.
- **Merges** among the commits aren't looked at. If there is nothing else, the fix stays.
- **The fix also stays** if GitHub links one of the commits to no account, or if there are 250 commits or more, because GitHub doesn't list them all.
- **If you squash a pull request into a branch such as `dev`,** GitHub shows whoever opened that pull request as the author of the squashed commit. Fixlog goes by that when `dev` is merged. With a merge commit in place of a squash, each commit keeps its author.
- **A change that you linked yourself** with `--full` isn't checked.
- **Without a token,** Fixlog can't ask which pull request closed an issue. Then `fixlog review` can suggest a fix that this setting would leave out.

### All repositories of an account

`your-login/*` covers every public repository of that account or organization, also new ones. Forks and private repositories are left out. Fixlog searches the whole account at once and then reads only the repositories where a change of yours names an issue. This works differently from listing each repository by name:

- **Commits without a pull request:** Fixlog starts from the closed issues with a bug label and looks up the commit that closed each one. For these, `since` means the day the issue was closed. Any other commit is missing from `fixlog review`, also with `--all`.
- **Repositories where no change of yours names an issue** are missing from `fixlog review --all` too. To see everything from one repository, list it by name as well: `your-login/*, your-login/tool`
- **A repository that becomes private or disappears** drops out together with its automatic entries, also with the hidden ones. If one of your own entries names it, Fixlog stops and says so. A hidden entry of your own doesn't stop it, and the records keep the repository's name and ID.
- **Speed:** GitHub allows 30 searches a minute, or 10 without a token. A sync needs at least three for each repository listed by name. All of `your-login/*` together takes about as many as one of them. When the limit is used up, Fixlog says so, waits a minute and goes on.

## What each label means

The list in your README links the change that counts as your fix. If none counts, it shows a label instead. Below the list, the part **Show source links and notes** gives the label of every entry and lists all its changes.

If an entry has several changes, the one with the best rank gives the label, and 1 is the best. If two have the same rank, it is the newer one. If two fixes are from the same day (UTC), the list links both.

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

**A counted fix doesn't prove** that the bug is gone, that the change was released or that it runs anywhere. It says that the change was on the default branch at the last sync. The records name the commit that Fixlog compared it with, so anyone can compare again. That commit can be up to a month old if nothing else in your log changed.

**If an issue is reopened,** an entry that you added yourself keeps its fix, and its notes say that the issue is open again. An automatic entry [goes away](#when-an-automatic-entry-goes-away).

**Fixes per month:** once the fixes in the list fall into three different months, the README shows a bar for each month below the list. Every entry counts once, on the day of its latest fix (UTC). With `months: 2` or less, there are no bars.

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

It changes the files on your computer and pushes nothing. Then it lists the entries that newly count and those that no longer do, each with its link. On GitHub, the same list goes into the commit message. The first sync of a log from an older Fixlog can't know what is new, so it only saves a starting list.

**"Last saved check"** in your README is the day of the last check that was saved, not of the last run. A sync saves its check if the facts from GitHub changed, or if it is the first one in a new month (UTC). A few cases:

- A new title or another `layout` changes the README, but not this day.
- New commits in your projects alone don't cause a save, unless Fixlog had saved no commit for that branch yet.
- If only the list of `fixlog review --all` grew, the daily run saves nothing. So a new issue or commit by itself makes no commit in your log. That list is saved with the next change, also if only a setting changed, in the next month, or when you run `fixlog sync` yourself.
- A log from an older Fixlog still works, but may show no date until its next sync.

### `fixlog review`

It prints a ready-made [`add`](GUIDE.md#add-a-fix) command for each possible fix, and for each entry that still needs a title. A possible fix isn't a confirmed one. It stays on the list until you link or hide it, until the issue has a full or partial fix, or until your [`since`](#what-since-leaves-out) no longer covers it. A reference to another change doesn't remove it.

With `--all`, it also lists your public issues, pull requests and commits that are in no entry and not hidden. With `your-login/*`, [some of them are missing](#all-repositories-of-an-account). An ID stays on that list once it was found, so the list doesn't say that a change is still on a default branch.

### `fixlog today`

It lists the fixes that the records hold for today's date in UTC. Only [what counts](#what-each-label-means) is on this list, so it has no suggestions, no `--partial` or `--reference` changes, nothing from a fork, and nothing that you marked as [undone](GUIDE.md#if-a-fix-was-undone-later). For another day, name it:

```sh
fixlog today --date 2026-12-16
```

- For a pull request, the day is when it was merged. For a commit, it is the committer date, which can be earlier than the day the commit reached the default branch.
- An older fix keeps its own day, even if the same bug got a newer one.
- A fix on this list doesn't mean that the issue is settled or that a test ran.

### `fixlog build` and `fixlog check`

Both work without a network connection. `check` tells you that the files fit together, not that they are genuine or that the repositories are still public. Only a sync asks GitHub again.

**After you change a setting in `fixlog.json`,** run `fixlog sync` first. `build` and `check` still go by what the last sync found. Until the next one, the README can show too many fixes, too few, or old titles, and `check` may not notice. Only `months` and `layout` need no sync.

## What a run on GitHub does

1. It checks that it has the newest commit of your log's default branch, and that `fixlog.json` has no changes that aren't committed.
2. It syncs, and checks the result.
3. It checks the branch again. If something was pushed in the meantime, it stops and publishes nothing.
4. It commits the README and the records if they changed. "No generated changes to publish" means that your log was up to date at that moment.

That commit doesn't start another run.

**You don't need to create or store a token.** The run uses the one that GitHub gives to every workflow, for reading and for the push. It can only write to the repository that the workflow is in, which is why the schedule is in your log and not in Fixlog. If your log has branch rules, they may require another way to publish.

## What a sync checks

**Everything is public.** At the start and at the end of a sync, GitHub has to say that each repository listed by name is public. Otherwise nothing is written. A private or internal repository is refused, even if your token could read it.

**Every answer is complete.** Fixlog stops if an answer is malformed or cut short, if a page of results is missing, if a repository or an account is no longer the same one, or if a search finds 1,000 results or more, because GitHub doesn't return more than that.

**A limit or an outage never means "no fix".** If GitHub answers with HTTP 502, 503 or 504, Fixlog tries twice more. If the [search limit](#all-repositories-of-an-account) is used up, it waits. If that doesn't help, it stops and writes nothing, and you try again later.

**A token raises the limits.** Without one, GitHub allows 60 requests an hour for everyone behind your internet address. With one, it allows at least 1,000. On your computer, you can put one in the environment variable `FIXLOG_GITHUB_TOKEN`.

**Only with a token does GitHub say which pull request closed an issue.** The runs on GitHub always have one. Without one, a fix of this kind that already counts stays as long as the rest still holds and the issue wasn't closed again. A new one waits in `fixlog review`, and the sync says so.

**No half-written files.** Fixlog prepares and checks the records and the README before it writes them, and replaces each file in one step. If a command is killed between the two, [`fixlog build`](GUIDE.md#after-an-interrupted-command) puts that right. On GitHub, neither is committed unless the sync and the check both succeed.

**If you take a repository out of your settings,** its automatic entries leave the log. That is your choice, and it doesn't say that there were no fixes. Take out your own entries for it too, because Fixlog stops at them. What your log has already published stays in its Git history.

## Work on Fixlog itself

```sh
python3 -B -m unittest discover -v
```

The tests use made-up public records. They need no network connection and no password or token. On GitHub, a second job also runs the action the way a log does, with GitHub's real answers. The code is formatted with Black, and `.github/workflows/test.yml` has the command that checks it.

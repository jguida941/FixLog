"""GitHub's own record of a closing names the pull request whose merge closed the issue. Nothing else counts as that."""

from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fixlog.github import GitHub
from fixlog.model import NotPublicOnGitHub, Problem
from tests import test_cli as fixture
from tests.fake_github import FakeGitHub
from tests.test_waiting import failure

COMPASS = "friend/compass"
MERGE_MESSAGE = "Merge pull request #9 from octo/needle"


class FixesInCompass(unittest.TestCase):
    """octo sends pull requests to a project of friend, who reported issue 4 there."""

    save = fixture.Run.save
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.github = FakeGitHub()
        for login in ("octo", "friend"):
            self.github.add_account(login)
        self.github.add_repository(COMPASS)
        self.github.add_issue(COMPASS, 4, by="friend")
        self.config = {
            "version": 1,
            "user": "octo",
            "repositories": [COMPASS],
            "entries": [],
            "exclude": [],
        }
        self.save()
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)

    def merge_fix(self, number=9, **changes):
        self.github.merge_pull(
            COMPASS,
            number,
            **{"by": "octo", "body": "Fixes #4", "message": MERGE_MESSAGE, **changes},
        )

    def closing_record(self, number=4):
        """GitHub's GraphQL record of the latest closing of an issue. A test can change it."""
        closings = [
            event
            for event in self.github.issues[COMPASS, number]["timeline"]
            if event["event"] == "closed"
        ]
        return self.github.closing_records[closings[-1]["node_id"]]

    def records(self):
        return json.loads(self.outputs()[0])

    def credited_changes(self):
        return {issue: credit["ref"] for issue, credit in self.records().get("auto", {}).items()}


class ClosingPull(FixesInCompass):
    def test_a_pull_request_counts_if_github_says_that_its_merge_closed_the_issue(self):
        self.merge_fix()
        (closing,) = self.github.issues[COMPASS, 4]["timeline"]
        self.assertIsNone(closing["commit_id"])
        self.assertIn(f"Added: https://github.com/{COMPASS}/issues/4", self.cli("sync"))
        self.assertEqual(
            self.records()["auto"],
            {
                f"{COMPASS}#4": {
                    "ref": f"{COMPASS}!9",
                    "revision": self.github.pulls[COMPASS, 9]["merge_commit_sha"],
                    "event_id": closing["id"],
                    "bug_label": "bug",
                }
            },
        )
        self.assertNotIn("suggestions", self.records())
        self.assertIn(f"[PR #9](https://github.com/{COMPASS}/pull/9)", self.outputs()[1].decode())
        before = self.outputs()
        self.cli("check")
        self.cli("sync")
        self.assertEqual(self.outputs(), before)
        self.assertEqual(self.github.requested_closings, [f"{COMPASS}/issues/4"] * 2)

    def test_the_pull_request_that_github_names_counts_among_several(self):
        self.merge_fix(8, at="2026-01-09T12:00:00Z")
        self.github.reopen_issue(COMPASS, 4, by="friend", at="2026-01-09T13:00:00Z")
        self.merge_fix(9)
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})

    def test_a_commit_does_not_count_if_github_names_no_commit(self):
        # friend's pull request closed the issue. Later octo pushed a commit and opened a pull request that name it too.
        self.merge_fix(9, by="friend")
        self.github.add_commit(COMPASS, "octo", "Fixes #4", at="2026-01-11T12:00:00Z")
        self.github.add_pull(COMPASS, 10, by="octo", body="Fixes #4")
        self.cli("sync")
        self.assertEqual(self.github.requested_closings, [f"{COMPASS}/issues/4"])
        self.assertEqual(self.credited_changes(), {})

    def test_two_pull_requests_with_the_same_merge_commit_leave_the_credit_to_the_commit(self):
        self.merge_fix(9, message="Fixes #4")
        merge_sha = self.github.pulls[COMPASS, 9]["merge_commit_sha"]
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})
        self.github.pulls[COMPASS, 10] = {
            **self.github.pulls[COMPASS, 9],
            "number": 10,
            "html_url": f"https://github.com/{COMPASS}/pull/10",
        }
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}@{merge_sha}"})

    def test_upper_case_letters_in_githubs_addresses_make_no_difference(self):
        self.merge_fix()
        self.closing_record().update(
            closable={"url": "https://github.com/Friend/Compass/issues/4"},
            closer={"__typename": "PullRequest", "url": "https://github.com/Friend/Compass/pull/9"},
        )
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})

    def test_the_closing_words_can_come_after_the_merge(self):
        self.merge_fix()
        pull = self.github.pulls[COMPASS, 9]
        pull["body"] = "Linked in the sidebar"
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {})
        self.assertEqual(self.github.requested_closings, [])
        pull["body"] = "Fixes #4"
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})

    def test_it_counts_whoever_merged_it(self):
        self.merge_fix()
        for event in self.github.issues[COMPASS, 4]["timeline"]:
            event["actor"] = self.github.accounts["friend"]
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})

    def test_the_users_own_fix_replaces_the_automatic_one_already_before_a_sync(self):
        self.merge_fix()
        other_fix = (
            f"{COMPASS}@{self.github.add_commit(COMPASS, 'octo', 'The needle points north')}"
        )
        self.cli("add", other_fix, "--title", "The needle", "--full", other_fix)
        self.cli("sync")
        self.assertIn("[PR #9]", self.outputs()[1].decode())
        self.cli("add", f"{COMPASS}#4", "--title", "The compass", "--full", other_fix)
        self.cli("build")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})
        self.assertNotIn("[PR #9]", self.outputs()[1].decode())

    def test_another_answer_from_github_leaves_a_suggestion(self):
        for name, closer in (
            ("closed by hand", None),
            ("a commit", {"__typename": "Commit"}),
            ("a project", {"__typename": "ProjectV2"}),
            ("something new", {"__typename": "Robot"}),
            (
                "another pull request",
                {"__typename": "PullRequest", "url": f"https://github.com/{COMPASS}/pull/10"},
            ),
            (
                "a pull request of another repository",
                {"__typename": "PullRequest", "url": "https://github.com/friend/lamp/pull/9"},
            ),
            (
                "a pull request of an owner with an old kind of name",
                {"__typename": "PullRequest", "url": "https://github.com/Old_Name-/-/pull/9"},
            ),
        ):
            with self.subTest(name):
                self.setUp()
                self.merge_fix()
                self.cli("sync")
                self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})
                self.closing_record()["closer"] = closer
                self.assertIn("No longer counted", self.cli("sync"))
                self.assertEqual(self.credited_changes(), {})
                self.assertEqual(
                    self.records()["suggestions"],
                    [{"issue": f"{COMPASS}#4", "ref": f"{COMPASS}!9"}],
                )

    def test_the_other_conditions_still_hold(self):
        def not_the_users(github):
            github.pulls[COMPASS, 9]["user"] = github.accounts["friend"]

        def no_longer_on_the_default_branch(github):
            github.commits_off_main[COMPASS, github.pulls[COMPASS, 9]["merge_commit_sha"]] = "old"

        def another_label(github):
            github.issues[COMPASS, 4]["labels"] = [{"name": "question"}]

        def not_planned(github):
            github.issues[COMPASS, 4]["state_reason"] = "not_planned"

        def closing_times_apart(github):
            github.issues[COMPASS, 4]["closed_at"] = "2026-01-10T12:00:06Z"

        def reopened(github):
            github.reopen_issue(COMPASS, 4, by="friend", at="2026-01-11T12:00:00Z")

        for change in (
            not_the_users,
            no_longer_on_the_default_branch,
            another_label,
            not_planned,
            closing_times_apart,
            reopened,
        ):
            with self.subTest(change.__name__):
                self.setUp()
                self.merge_fix()
                self.cli("sync")
                self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})
                change(self.github)
                self.cli("sync")
                self.assertEqual(self.credited_changes(), {})

    def test_github_is_not_asked_about_a_closing_that_no_pull_request_of_the_user_can_have_made(
        self,
    ):
        self.github.add_issue(COMPASS, 5, by="friend")
        self.github.add_issue(COMPASS, 6, by="friend", labels=("question",))
        for number in (7, 8, 11):
            self.github.add_issue(COMPASS, number, by="friend")
        # A commit closes issue 5, issue 6 is no bug, only a commit names issue 7, and nothing closes issue 8.
        # A commit of another repository closes issue 11.
        self.github.add_commit(COMPASS, "octo", "Fixes #5")
        self.merge_fix(9, body="Fixes #6")
        self.github.add_commit(COMPASS, "octo", "Fixes #7", branch="needle")
        self.github.close_issue(COMPASS, 7, by="friend", at="2026-01-10T12:00:00Z")
        self.merge_fix(10, body="Fixes #8", base="needle")
        self.merge_fix(12, body="Fixes #11")
        (closing,) = self.github.issues[COMPASS, 11]["timeline"]
        closing["commit_id"] = "e" * 40
        closing["commit_url"] = f"https://api.github.com/repos/friend/lamp/commits/{'e' * 40}"
        self.cli("sync")
        self.assertEqual(self.github.requested_closings, [])

    def test_a_malformed_answer_stops_the_sync_and_keeps_the_saved_fix(self):
        self.merge_fix()
        self.cli("sync")
        before = self.outputs()
        sound = {
            "closable": {"url": f"https://github.com/{COMPASS}/issues/4"},
            "closer": {"__typename": "PullRequest", "url": f"https://github.com/{COMPASS}/pull/9"},
        }
        without_closer = {"closable": sound["closable"]}
        for record in (
            None,
            {},
            [],
            "x",
            without_closer,
            {"closer": sound["closer"]},
            {**sound, "closable": None},
            {**sound, "closable": {}},
            {**sound, "closable": {"url": f"https://github.com/{COMPASS}/issues/5"}},
            {**sound, "closer": {}},
            {**sound, "closer": []},
            {**sound, "closer": False},
            {**sound, "closer": "PullRequest"},
            {**sound, "closer": {"__typename": None}},
            {**sound, "closer": {"__typename": ""}},
            {**sound, "closer": {"url": f"https://github.com/{COMPASS}/pull/9"}},
            {**sound, "closer": {"__typename": "PullRequest"}},
            {**sound, "closer": {"__typename": "PullRequest", "url": None}},
            {**sound, "closer": {"__typename": "PullRequest", "url": ""}},
            {**sound, "closer": {"__typename": "PullRequest", "url": 9}},
            *(
                {**sound, "closer": {"__typename": "PullRequest", "url": url}}
                for url in (
                    "not-a-url",
                    f"https://github.com/{COMPASS}",
                    f"https://github.com/{COMPASS}/issues/9",
                    f"https://github.com/{COMPASS}/pull/",
                    f"https://github.com/{COMPASS}/pull/0",
                    f"https://github.com/{COMPASS}/pull/9/files",
                    f"https://github.com/{COMPASS}/pull/9\n",
                    f"https://github.com/{COMPASS}/extra/pull/9",
                    f"https://api.github.com/{COMPASS}/pull/9",
                    f"http://github.com/{COMPASS}/pull/9",
                )
            ),
        ):
            with (
                self.subTest(record=record),
                patch.object(self.github, "graphql", return_value={"node": record}),
            ):
                self.assertIn("history was not replaced", self.cli("sync", rc=2))
                self.assertEqual(self.outputs(), before)
        with patch.object(self.github, "graphql", return_value={}):
            self.assertIn("history was not replaced", self.cli("sync", rc=2))
        (closing,) = self.github.issues[COMPASS, 4]["timeline"]
        for node_id in (None, "", 4):
            with self.subTest(node_id=node_id):
                closing["node_id"] = node_id
                self.assertIn("history was not replaced", self.cli("sync", rc=2))
        del closing["node_id"]
        self.assertIn("history was not replaced", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)


class TitlesOfPullRequests(FixesInCompass):
    """The title of a pull request can name an issue too, because GitHub puts it into the merge commit's message."""

    def test_the_title_can_say_which_issue_a_pull_request_fixes(self):
        self.merge_fix(message=None, body="", title="Fixes #4", merged_by="friend")
        (closing,) = self.github.issues[COMPASS, 4]["timeline"]
        self.assertEqual(closing["commit_id"], self.github.pulls[COMPASS, 9]["merge_commit_sha"])
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})

    def test_a_title_alone_makes_no_fix_count(self):
        self.merge_fix(body="", title="Fixes #4")
        self.github.close_issue(COMPASS, 4, by="friend", at="2026-01-10T12:00:00Z")
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {})
        self.assertEqual(
            self.records()["suggestions"], [{"issue": f"{COMPASS}#4", "ref": f"{COMPASS}!9"}]
        )

    def test_the_end_of_the_title_and_the_start_of_the_description_are_two_texts(self):
        self.merge_fix(title="The needle needs a fix", body="#4 is about something else")
        self.cli("sync")
        self.assertNotIn("suggestions", self.records())

    def test_the_longest_description_that_github_takes_is_still_read(self):
        self.merge_fix(title="Point north " * 20, body="Fixes #4\n".ljust(65536, "."))
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})


class MergeCommits(FixesInCompass):
    """GitHub names whoever pressed the merge button as the author of the merge commit. The fix isn't theirs."""

    def link_by_hand(self, change):
        self.config["entries"] = [
            {
                "issue": f"{COMPASS}#4",
                "title": "The needle pointed south",
                "implementations": [{"ref": change, "relation": "full"}],
            }
        ]
        self.save()

    def merge_commit(self, number=9):
        return f"{COMPASS}@{self.github.pulls[COMPASS, number]['merge_commit_sha']}"

    def test_merging_someone_elses_pull_request_makes_no_fix_of_yours(self):
        self.merge_fix(by="friend", message=None, body="", title="Fixes #4", merged_by="octo")
        for repositories in ([COMPASS], ["friend/*"]):
            with self.subTest(repositories=repositories):
                self.config["repositories"] = repositories
                self.save()
                self.cli("sync")
                self.assertEqual(self.credited_changes(), {})
        # In all of an owner's repositories, Fixlog looks for the user's fixes only, so it suggests nothing here.
        self.assertNotIn("suggestions", self.records())

    def test_a_wrong_credit_from_an_earlier_version_goes_away(self):
        self.merge_fix(by="friend", message=None, body="", title="Fixes #4", merged_by="octo")
        commit = self.github.commits[tuple(self.merge_commit().split("@"))]
        # Versions before this rule took every commit like one with a single parent.
        with patch.dict(commit, parents=[{"sha": "0" * 40}]):
            self.cli("sync")
        self.assertEqual(list(self.credited_changes()), [f"{COMPASS}#4"])
        self.assertIn("No longer counted", self.cli("sync"))
        self.assertEqual(self.credited_changes(), {})

    def test_a_linked_merge_commit_is_yours_only_if_you_opened_the_pull_request_too(self):
        for opener, button, author, counts in (
            ("octo", "octo", "octo", True),
            ("octo", "friend", "friend", False),
            ("friend", "octo", "friend", False),
        ):
            with self.subTest(opener=opener, button=button):
                self.setUp()
                self.merge_fix(by=opener, message=None, body="", merged_by=button)
                self.link_by_hand(self.merge_commit())
                self.cli("sync")
                facts = self.records()["items"][self.merge_commit()]
                self.assertEqual(facts["own"], counts)
                self.assertEqual(facts["author_id"], self.github.accounts[author]["id"])
                self.assertEqual(b"**On default branch**" in self.outputs()[1], counts)
                self.cli("check")

    def test_a_merge_without_a_pull_request_belongs_to_its_author(self):
        sha = self.github.add_commit(
            COMPASS, "octo", "Merge branch 'needle'\n\nFixes #4", is_merge=True
        )
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}@{sha}"})

    def test_a_merge_that_only_quotes_a_merged_pull_request_belongs_to_its_author(self):
        self.merge_fix(number=12, by="friend", message=None, body="", merged_by="friend")
        message = "Merge branch 'needle'\n\nMerge pull request #12 from friend/fix\n\nFixes #4"
        sha = self.github.add_commit(
            COMPASS, "octo", message, is_merge=True, merged_authors=["octo", "friend"]
        )
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}@{sha}"})

    def merge_before_github_listed_it(self, *, by):
        """Merge a pull request as GitHub recorded it for old ones: it names another commit as the merge commit."""
        self.merge_fix(number=12, by=by, message=None, body="", title="Fixes #4", merged_by="octo")
        merge_commit = self.merge_commit(12)
        self.github.pulls[COMPASS, 12]["merge_commit_sha"] = "2" * 40
        return merge_commit

    def test_an_old_merge_belongs_to_whoever_opened_the_pull_request_in_its_message(self):
        for opener, counts in (("friend", False), ("octo", True)):
            for repositories in ([COMPASS], ["friend/*"]):
                with self.subTest(opener=opener, repositories=repositories):
                    self.setUp()
                    self.config["repositories"] = repositories
                    self.save()
                    merge_commit = self.merge_before_github_listed_it(by=opener)
                    self.cli("sync")
                    self.assertEqual(
                        self.credited_changes(), {f"{COMPASS}#4": merge_commit} if counts else {}
                    )

    def test_an_old_merge_belongs_to_nobody_if_its_pull_request_cannot_be_read(self):
        merge_commit = self.merge_before_github_listed_it(by="octo")
        del self.github.pulls[COMPASS, 12]
        for commit in self.github.commits_brought_in[tuple(merge_commit.split("@"))]:
            commit["author"] = None
        self.link_by_hand(merge_commit)
        self.cli("sync")
        self.assertIsNone(self.records()["items"][merge_commit]["author_id"])
        self.assertEqual(self.credited_changes(), {})

    def your_merge_that_names_pull_request_12(self, *, merged_authors, **merge):
        """You press the button or merge by hand. The message names a pull request, whatever the merge really holds."""
        sha = self.github.add_commit(
            COMPASS,
            "octo",
            "Merge pull request #12 from friend/fix\n\nFixes #4",
            is_merge=True,
            merged_authors=merged_authors,
            **merge,
        )
        return f"{COMPASS}@{sha}"

    def test_your_merge_stays_yours_if_it_only_names_someone_elses_unmerged_pull_request(self):
        for state, closed_at in (("open", None), ("closed", "2026-01-05T12:00:00Z")):
            for repositories in ([COMPASS], ["friend/*"]):
                with self.subTest(state=state, repositories=repositories):
                    self.setUp()
                    self.config["repositories"] = repositories
                    self.save()
                    self.github.add_pull(COMPASS, 12, by="friend", closed_at=closed_at)
                    merge_commit = self.your_merge_that_names_pull_request_12(
                        merged_authors=["octo"]
                    )
                    self.cli("sync")
                    self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": merge_commit})

    def test_a_merge_that_holds_a_pull_request_belongs_to_its_opener_also_if_github_calls_it_unmerged(
        self,
    ):
        """Merged by hand, a pull request can stay open or closed on GitHub. Its last commit shows that it's in."""
        for closed_at in (None, "2026-01-05T12:00:00Z"):
            for opener, counts in (("friend", False), ("octo", True)):
                with self.subTest(closed_at=closed_at, opener=opener):
                    self.setUp()
                    self.github.add_pull(COMPASS, 12, by=opener, closed_at=closed_at)
                    # Someone else wrote the commits, so only the pull request says whose change it is.
                    merge_commit = self.your_merge_that_names_pull_request_12(
                        merged_authors=["friend" if opener == "octo" else "octo"]
                    )
                    _, last_commit = self.github.commits[tuple(merge_commit.split("@"))]["parents"]
                    self.github.pulls[COMPASS, 12]["head"] = last_commit
                    self.cli("sync")
                    self.assertEqual(
                        self.credited_changes(), {f"{COMPASS}#4": merge_commit} if counts else {}
                    )

    def test_a_merge_without_the_named_pull_request_belongs_to_whoever_wrote_all_its_commits(self):
        """Old projects moved between repositories, so the number in a message can mean another pull request here."""
        for merged_authors, author in (
            (["octo"], "octo"),
            (["octo", "octo"], "octo"),
            (["friend"], "friend"),
            (["octo", "friend"], None),
            (["friend", "octo"], None),
            ([None], None),
            (["octo", None], None),
        ):
            for pull in ("merged elsewhere", "open", "missing"):
                with self.subTest(merged_authors=merged_authors, pull=pull):
                    self.setUp()
                    opener = "friend" if author == "octo" else "octo"
                    if pull == "merged elsewhere":
                        self.github.merge_pull(COMPASS, 12, by=opener, body="")
                    elif pull == "open":
                        self.github.add_pull(COMPASS, 12, by=opener)
                    merge_commit = self.your_merge_that_names_pull_request_12(
                        merged_authors=merged_authors
                    )
                    self.link_by_hand(merge_commit)
                    self.cli("sync")
                    facts = self.records()["items"][merge_commit]
                    self.assertEqual(
                        facts["author_id"], author and self.github.accounts[author]["id"]
                    )
                    self.assertEqual(facts["own"], author == "octo")

    def test_a_pull_request_that_ends_where_the_merge_started_is_not_in_it(self):
        merge_commit = self.your_merge_that_names_pull_request_12(merged_authors=["octo"])
        self.github.add_pull(COMPASS, 12, by="friend")
        before, _ = self.github.commits[tuple(merge_commit.split("@"))]["parents"]
        self.github.pulls[COMPASS, 12]["head"] = before
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": merge_commit})

    def test_a_merge_inside_the_merged_commits_makes_no_difference(self):
        merge_commit = self.your_merge_that_names_pull_request_12(merged_authors=["octo", "friend"])
        merge_inside = self.github.commits_brought_in[tuple(merge_commit.split("@"))][1]
        merge_inside["parents"].append({"sha": "3" * 40})
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": merge_commit})

    def test_a_merge_with_more_commits_than_github_lists_belongs_to_nobody(self):
        """GitHub lists 250 commits. With the merge itself, 249 others are all that Fixlog can check."""
        for number_of_commits, counts in ((249, True), (250, False)):
            with self.subTest(number_of_commits=number_of_commits):
                self.setUp()
                merge_commit = self.your_merge_that_names_pull_request_12(
                    merged_authors=["octo"] * number_of_commits
                )
                self.cli("sync")
                self.assertEqual(
                    self.credited_changes(), {f"{COMPASS}#4": merge_commit} if counts else {}
                )

    def test_a_malformed_answer_about_the_merged_commits_stops_the_sync_and_keeps_the_saved_fix(
        self,
    ):
        merge_commit = self.your_merge_that_names_pull_request_12(merged_authors=["octo"])
        self.github.add_pull(COMPASS, 12, by="friend")
        self.cli("sync")
        before = self.outputs()
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": merge_commit})
        pull = self.github.pulls[COMPASS, 12]
        for damage in ({"head": None}, {"head": {}}, {"head": {"sha": None}}, {"head": "x"}):
            with self.subTest(damage=damage), patch.dict(pull, damage):
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), before)
        answer = self.github.get
        comparison, _ = answer(
            f"/repos/{COMPASS}/compare/{'0' * 40}...{merge_commit.split('@')[1]}"
        )
        commit, *others = comparison["commits"]
        for damaged in (
            None,
            [],
            "x",
            {},
            {**comparison, "commits": None},
            {**comparison, "commits": {}},
            {**comparison, "commits": [None, *others]},
            {**comparison, "commits": [{**commit, "parents": None}, *others]},
            {**comparison, "commits": [{**commit, "author": {}, "parents": "x"}, *others]},
            {**comparison, "commits": [{**commit, "author": {"id": "7"}}, *others]},
            {**comparison, "commits": [{"parents": commit["parents"]}, *others]},
            {**comparison, "commits": comparison["commits"][1:]},
            {**comparison, "total_commits": None},
            {**comparison, "total_commits": "2"},
            {**comparison, "total_commits": 0},
            {**comparison, "commits": [], "total_commits": 0},
        ):

            def get(path):
                is_question = f"/compare/{'0' * 40}..." in path
                return (damaged, False) if is_question else answer(path)

            with self.subTest(damaged=damaged), patch.object(self.github, "get", side_effect=get):
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), before)

    def test_a_merge_belongs_to_its_author_while_the_pull_request_with_it_is_open(self):
        sha = self.github.add_commit(COMPASS, "octo", "Merge main\n\nFixes #4", is_merge=True)
        self.merge_fix(by="friend", body="")
        pull = {**self.github.pulls[COMPASS, 9], "merged": False, "merge_commit_sha": None}
        answer = self.github.get

        def get(path):
            return ([pull], False) if f"/commits/{sha}/pulls" in path else answer(path)

        with patch.object(self.github, "get", side_effect=get):
            self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}@{sha}"})

    def test_a_merge_inside_a_pull_request_belongs_to_its_author(self):
        sha = self.github.add_commit(
            COMPASS, "octo", "Merge main\n\nFixes #4", is_merge=True, branch="needle"
        )
        self.merge_fix(by="friend", body="", head="needle")
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}@{sha}"})

    def test_a_merge_of_pull_requests_by_several_people_belongs_to_nobody(self):
        self.merge_fix(message=None, body="", merged_by="octo")
        self.merge_fix(10, by="friend", body="")
        merge_sha = self.github.pulls[COMPASS, 9]["merge_commit_sha"]
        self.github.pulls[COMPASS, 10]["merge_commit_sha"] = merge_sha
        self.link_by_hand(self.merge_commit())
        self.cli("sync")
        self.assertIsNone(self.records()["items"][self.merge_commit()]["author_id"])

    def test_only_a_merge_commit_needs_the_question_which_pull_request_it_merged(self):
        self.github.add_commit(COMPASS, "octo", "Fixes #4")
        self.cli("sync")
        self.assertFalse([path for path in self.github.requested_paths if "/pulls" in path])

    def test_a_malformed_answer_about_a_merge_commit_stops_the_sync_and_keeps_the_saved_fix(self):
        self.github.add_commit(COMPASS, "octo", "Merge\n\nFixes #4", is_merge=True)
        self.cli("sync")
        before = self.outputs()
        self.assertEqual(len(self.credited_changes()), 1)
        sha = next(
            sha for (_, sha), commit in self.github.commits.items() if len(commit["parents"]) == 2
        )
        commit = self.github.commits[COMPASS, sha]
        for parents in (
            None,
            {},
            "x",
            2,
            ["x"],
            [None, None],
            [{}, {}],
            [{"sha": None}, {"sha": None}],
            [{"sha": "x"}, {"sha": "1" * 40}],
        ):
            with self.subTest(parents=parents), patch.dict(commit, parents=parents):
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), before)
        with patch.dict(commit):
            del commit["parents"]
            self.cli("sync", rc=2)
        self.link_by_hand(f"{COMPASS}@{sha}")
        with patch.dict(commit, commit={**commit["commit"], "message": None}):
            self.cli("sync", rc=2)
        self.merge_fix(by="friend", body="")
        pull = self.github.pulls[COMPASS, 9]
        answer = self.github.get
        for pulls in (
            None,
            {},
            "x",
            [None],
            [{}],
            [{**pull, "merge_commit_sha": 9}],
            [{**pull, "merge_commit_sha": sha, "user": {}}],
            [{"merge_commit_sha": sha}],
        ):

            def get(path):
                return (pulls, False) if f"/commits/{sha}/pulls" in path else answer(path)

            with self.subTest(pulls=pulls), patch.object(self.github, "get", side_effect=get):
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), before)


class EvidenceOfAClosing(FixesInCompass):
    """The README links GitHub's own record of the closing. A reader has to find the change there."""

    def test_a_pull_request_links_the_issues_page_where_github_shows_it(self):
        self.merge_fix()
        self.cli("sync")
        (closing,) = self.github.issues[COMPASS, 4]["timeline"]
        address = f"https://github.com/{COMPASS}/issues/4#event-{closing['id']}"
        self.assertIn(f"[GitHub closing event]({address})", self.outputs()[1].decode())

    def test_a_commit_links_the_event_that_names_it(self):
        self.github.add_commit(COMPASS, "octo", "Fixes #4")
        self.merge_fix(body="For #4")
        (closing,) = self.github.issues[COMPASS, 4]["timeline"]
        address = f"https://api.github.com/repos/{COMPASS}/issues/events/{closing['id']}"
        with_a_reference = {
            "issue": f"{COMPASS}#4",
            "title": "The needle pointed south",
            "implementations": [{"ref": f"{COMPASS}!9", "relation": "reference"}],
        }
        for entries in ([], [with_a_reference]):
            self.config["entries"] = entries
            self.save()
            self.cli("sync")
            with self.subTest(entries=entries):
                self.assertIn(f"[GitHub closing event]({address})", self.outputs()[1].decode())


class TestsOfAMergeCommit(FixesInCompass):
    def test_a_test_linked_to_the_merge_commit_stays_when_the_pull_request_becomes_the_fix(self):
        self.merge_fix(message=None, body="", title="Fixes #4", merged_by="octo")
        pull = self.github.pulls[COMPASS, 9]
        sha = pull["merge_commit_sha"]
        test_url = f"https://github.com/{COMPASS}/blob/{sha}/tests/test_needle.py"
        for pull_title in ("Point north", "Fixes #4"):
            # Before Fixlog read titles, the user linked the merge commit and its test by hand.
            pull["title"] = pull_title
            implementations = (
                []
                if pull_title == "Fixes #4"
                else [{"ref": f"{COMPASS}@{sha}", "relation": "full"}]
            )
            self.config["entries"] = [
                {
                    "issue": f"{COMPASS}#4",
                    "title": "The needle pointed south",
                    "implementations": implementations,
                    "test_source": {"change": f"{COMPASS}@{sha}", "revision": sha},
                    "tests": ["tests/test_needle.py"],
                }
            ]
            self.save()
            self.cli("sync")
            readme = self.outputs()[1].decode()
            with self.subTest(pull_title=pull_title):
                self.assertIn(f"| [test]({test_url}) |", readme)
                self.assertNotIn("A test link was withheld", readme)
        self.cli("add", f"{COMPASS}#4", "--test", "tests/test_north.py")
        entry = json.loads((self.root / "fixlog.json").read_text())["entries"][0]
        self.assertEqual(entry["tests"], ["tests/test_needle.py", "tests/test_north.py"])
        self.assertEqual(entry["test_source"], {"change": f"{COMPASS}!9", "revision": sha})

    def test_a_test_stays_with_the_change_that_it_was_linked_to(self):
        self.merge_fix(body="", message=None, merged_by="octo")
        sha = self.github.pulls[COMPASS, 9]["merge_commit_sha"]
        changes = [f"{COMPASS}!9", f"{COMPASS}@{sha}"]
        for tested_change, name in zip(changes, ("PR #9", sha[:9])):
            self.config["entries"] = [
                {
                    "issue": f"{COMPASS}#4",
                    "title": "The needle pointed south",
                    "implementations": [{"ref": ref, "relation": "full"} for ref in changes],
                    "test_source": {"change": tested_change, "revision": sha},
                    "tests": ["tests/test_needle.py"],
                }
            ]
            self.save()
            self.cli("sync")
            with self.subTest(name):
                self.assertIn(f"Linked test for [{name}]", self.outputs()[1].decode())


class WithoutToken(FixesInCompass):
    """GitHub answers GraphQL requests only with a token."""

    def test_a_saved_fix_stays_and_a_new_one_waits(self):
        self.github.add_issue(COMPASS, 5, by="friend")
        self.merge_fix()
        self.cli("sync")
        self.merge_fix(10, body="Fixes #5")
        self.github.token = None
        with (
            redirect_stdout(io.StringIO()) as summary_for_the_commit,
            redirect_stderr(io.StringIO()),
        ):
            fixture.main(["--root", str(self.root), "sync", "--changes-only"])
        self.assertNotIn("FIXLOG_GITHUB_TOKEN", summary_for_the_commit.getvalue())
        said = self.cli("sync")
        self.assertIn("FIXLOG_GITHUB_TOKEN", said)
        self.assertIn("1 closed issue may have a fix to count", said)
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})
        self.assertEqual(
            self.records()["suggestions"], [{"issue": f"{COMPASS}#5", "ref": f"{COMPASS}!10"}]
        )
        self.github.token = "token"
        self.assertNotIn("FIXLOG_GITHUB_TOKEN", self.cli("sync"))
        self.assertEqual(
            self.credited_changes(),
            {f"{COMPASS}#4": f"{COMPASS}!9", f"{COMPASS}#5": f"{COMPASS}!10"},
        )

    def test_a_saved_fix_goes_when_its_proof_does(self):
        def closed_again_by_hand(github):
            github.reopen_issue(COMPASS, 4, by="friend", at="2026-01-11T12:00:00Z")
            github.close_issue(COMPASS, 4, by="octo", at="2026-01-12T12:00:00Z")

        def no_longer_on_the_default_branch(github):
            github.commits_off_main[COMPASS, github.pulls[COMPASS, 9]["merge_commit_sha"]] = "old"

        for change in (closed_again_by_hand, no_longer_on_the_default_branch):
            with self.subTest(change.__name__):
                self.setUp()
                self.merge_fix()
                self.cli("sync")
                self.github.token = None
                change(self.github)
                self.cli("sync")
                self.assertEqual(self.credited_changes(), {})

    def test_nothing_is_said_if_no_closing_needs_a_token(self):
        self.github.token = None
        self.github.add_commit(COMPASS, "octo", "Fixes #4")
        self.assertNotIn("FIXLOG_GITHUB_TOKEN", self.cli("sync"))


class BranchesOfPullRequests(FixesInCompass):
    """A merged pull request counts once the default branch has its merge commit, whatever branch it went into first."""

    def test_a_squashed_fix_counts_when_dev_reaches_the_default_branch(self):
        self.merge_fix(message="Point north (#9)\n\nFixes #4", base="dev")
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {})
        self.merge_fix(10, body="Release", head="dev", at="2026-01-20T12:00:00Z")
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})

    def test_a_pull_request_from_dev_to_the_default_branch_counts_for_the_issues_it_names(self):
        self.merge_fix(body="For #4", base="dev")
        self.merge_fix(10, body="Fixes #4", head="dev", at="2026-01-20T12:00:00Z")
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!10"})

    def test_a_fix_from_before_the_default_branch_was_renamed_counts(self):
        self.merge_fix()
        self.github.pulls[COMPASS, 9]["base"]["ref"] = "master"
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {f"{COMPASS}#4": f"{COMPASS}!9"})

    def test_a_branch_without_a_common_commit_is_another_branch(self):
        """GitHub answers 404 if it is asked to compare such a branch, or a commit that it no longer has."""
        self.merge_fix(base="gh-pages")
        self.github.close_issue(
            COMPASS,
            4,
            by="friend",
            at="2026-01-10T12:00:00Z",
            pull_url=f"https://github.com/{COMPASS}/pull/9",
        )
        self.config["entries"] = [{"issue": f"{COMPASS}#4", "title": "The needle pointed south"}]
        self.config["entries"][0]["implementations"] = [{"ref": f"{COMPASS}!9", "relation": "full"}]
        self.save()
        answer = self.github.get

        def answer_without(missing):
            def get(path):
                if missing in path:
                    raise NotPublicOnGitHub("GitHub returned HTTP 404.")
                return answer(path)

            return patch.object(self.github, "get", side_effect=get)

        with answer_without("/compare/"):
            self.cli("sync")
        self.assertEqual(self.records()["items"][f"{COMPASS}!9"]["state"], "merged-other")
        with answer_without("/commits/main"):
            self.cli("sync", rc=2)
        self.github.pulls[COMPASS, 9]["base"]["ref"] = "main"
        with answer_without("/compare/"):
            self.cli("sync", rc=2)

    def test_a_linked_pull_request_shows_whether_the_default_branch_has_it(self):
        self.merge_fix(base="dev")
        self.config["entries"] = [
            {
                "issue": f"{COMPASS}#4",
                "title": "The needle pointed south",
                "implementations": [{"ref": f"{COMPASS}!9", "relation": "full"}],
            }
        ]
        self.save()
        self.cli("sync")
        self.assertIn(b"**Merged into another branch**", self.outputs()[1])
        self.merge_fix(10, body="Release", head="dev", at="2026-01-20T12:00:00Z")
        self.cli("sync")
        self.assertNotIn(b"**Merged into another branch**", self.outputs()[1])
        self.assertIn(b"**Merged**", self.outputs()[1])


class LongHistory(FixesInCompass):
    def test_a_first_sync_takes_more_than_200_fixes(self):
        for number in range(1000, 1210):
            self.github.add_issue(COMPASS, number, by="friend")
            self.merge_fix(number + 1000, body=f"Fixes #{number}")
        self.cli("sync")
        self.assertEqual(len(self.credited_changes()), 210)

    def test_a_sync_that_uses_up_the_request_limit_writes_nothing(self):
        self.merge_fix()
        self.cli("sync")
        before = self.outputs()
        self.github.add_issue(COMPASS, 5, by="friend")
        self.merge_fix(10, body="Fixes #5")
        used_up = GitHub().request_limit_problem(f"{COMPASS}/issues/5")
        for method in ("get", "graphql"):
            with self.subTest(method), patch.object(self.github, method, side_effect=used_up):
                self.assertIn("set a later 'since'", self.cli("sync", rc=2))
                self.assertEqual(self.outputs(), before)


def graphql_response(answer, **headers):
    response = io.BytesIO(json.dumps(answer).encode())
    response.headers = Message()
    for name, value in headers.items():
        response.headers[name.replace("_", "-")] = value
    return response


class GraphqlRequest(unittest.TestCase):
    def ask(self, *responses, token="secret-token"):
        """Ask for one closing. The result has the data or the message, and the requests that were sent."""
        api, stderr = GitHub(), io.StringIO()
        with (
            patch.dict("os.environ", FIXLOG_GITHUB_TOKEN=token),
            patch.object(api._client, "open", side_effect=responses) as opened,
            patch("fixlog.github.time.sleep"),
            redirect_stderr(stderr),
        ):
            try:
                result = api.graphql("query", {"closing": "CE_1"}, f"{COMPASS}/issues/4")
            except Problem as problem:
                result = str(problem)
        self.assertNotIn("do-not-print", f"{result}{stderr.getvalue()}")
        self.assertNotIn("secret-token", f"{result}{stderr.getvalue()}")
        return result, [call.args[0] for call in opened.call_args_list]

    def test_it_sends_the_query_with_the_token(self):
        result, (request,) = self.ask(graphql_response({"data": {"node": None}}))
        self.assertEqual(result, {"node": None})
        self.assertEqual(
            (request.get_method(), request.full_url), ("POST", "https://api.github.com/graphql")
        )
        self.assertEqual(
            json.loads(request.data), {"query": "query", "variables": {"closing": "CE_1"}}
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer secret-token")
        self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_a_brief_outage_is_waited_out(self):
        result, requests = self.ask(failure(502), graphql_response({"data": {"node": None}}))
        self.assertEqual((result, len(requests)), ({"node": None}, 2))

    def test_errors_beside_the_data_stop_the_sync(self):
        errors = [{"type": "NOT_FOUND", "message": "do-not-print"}]
        for answer in (
            {"data": {"node": None}, "errors": errors},
            {"data": {"node": {"closer": None}}, "errors": errors},
            {"errors": errors},
        ):
            with self.subTest(answer=answer):
                result, _ = self.ask(graphql_response(answer))
                self.assertIn(f"GitHub returned an error for {COMPASS}/issues/4", result)

    def test_an_answer_without_data_stops_the_sync(self):
        for answer in ({"data": None}, {"data": []}, {}, [], None):
            with self.subTest(answer=answer):
                result, _ = self.ask(graphql_response(answer))
                self.assertIn(f"complete GitHub response for {COMPASS}/issues/4", result)

    def test_a_used_up_limit_is_named(self):
        # GitHub's documentation: the status is still 200, with an error message and no requests remaining.
        errors = [{"type": "RATE_LIMITED", "message": "do-not-print"}]
        for response in (
            graphql_response({"errors": errors}, X_RateLimit_Remaining="0"),
            failure(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Resource": "graphql"}),
        ):
            with self.subTest(response=response):
                result, _ = self.ask(response)
                self.assertIn(f"request limit is used up (reading {COMPASS}/issues/4)", result)
        result, _ = self.ask(graphql_response({"data": {"node": None}}, X_RateLimit_Remaining="0"))
        self.assertEqual(result, {"node": None})

    def test_the_message_about_the_limit_says_what_helps(self):
        for token, expected in (("secret-token", False), ("", True)):
            api = GitHub()
            used_up = failure(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Resource": "core"})
            with (
                self.subTest(token=token),
                patch.dict("os.environ", FIXLOG_GITHUB_TOKEN=token),
                patch.object(api._client, "open", side_effect=used_up),
                self.assertRaises(Problem) as stopped,
            ):
                api.get(f"/repos/{COMPASS}")
            message = str(stopped.exception)
            self.assertIn("Nothing was written", message)
            self.assertIn("'since'", message)
            self.assertIn("fewer repositories", message)
            self.assertEqual("FIXLOG_GITHUB_TOKEN" in message, expected)


if __name__ == "__main__":
    unittest.main()

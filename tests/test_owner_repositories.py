"""One value, OWNER/*, stands for all public repositories of an owner."""

import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote_plus

from fixlog.model import Problem, validated_config
from tests import test_cli as fixture
from tests.fake_github import FakeGitHub


class OwnerRepositories(unittest.TestCase):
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
        for name in ("octo/compass", "octo/lamp", "octo/unrelated"):
            self.github.add_repository(name)
        self.github.add_issue("octo/compass", 4, by="friend")
        self.closing_sha = self.github.add_commit("octo/compass", "octo", "Fixes #4")
        self.github.add_issue("octo/lamp", 5, by="octo")
        self.github.merge_pull("octo/lamp", 6, by="octo", body="Fixes #5")
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)
        self.track("octo/*")

    def track(self, *repositories, **settings):
        self.config = {
            "version": 1,
            "user": "octo",
            "repositories": list(repositories),
            "entries": [],
            "exclude": [],
            **settings,
        }
        self.save()

    def records(self):
        return json.loads(self.outputs()[0])

    def credited_changes(self):
        return {issue: credit["ref"] for issue, credit in self.records().get("auto", {}).items()}

    def test_it_counts_the_fixes_that_naming_each_repository_counts(self):
        self.cli("sync")
        self.cli("check")
        credited, readme = self.credited_changes(), self.outputs()[1]
        self.assertEqual(
            credited,
            {"octo/compass#4": f"octo/compass@{self.closing_sha}", "octo/lamp#5": "octo/lamp!6"},
        )
        self.track("octo/compass", "octo/lamp", "octo/unrelated")
        self.cli("sync")
        self.assertEqual((self.credited_changes(), self.outputs()[1]), (credited, readme))

    def test_a_text_edited_between_two_searches_that_find_it_still_closes_the_issue(self):
        self.track("octo/*", "octo/lamp")
        pull_request, search_page = self.github.pulls["octo/lamp", 6], self.github.search_page

        def search_page_then_edit_the_text(endpoint, query):
            page = json.loads(json.dumps(search_page(endpoint, query)))
            if "is:pr" in query["q"]:
                pull_request["body"] = "Refs #5"
            return page

        with patch.object(self.github, "search_page", search_page_then_edit_the_text):
            self.cli("sync")
        self.assertEqual(self.credited_changes().get("octo/lamp#5"), "octo/lamp!6")

    def test_it_reads_and_saves_only_the_repositories_with_a_link_to_check(self):
        self.cli("sync")
        self.assertEqual(sorted(self.records()["repos"]), ["octo/compass", "octo/lamp"])
        self.assertNotIn("/repos/octo/unrelated", self.github.requested_paths)

    def test_more_commits_do_not_need_more_searches(self):
        for number in range(1200):
            self.github.add_commit("octo/unrelated", "octo", f"Ordinary work {number}")
        self.cli("sync")
        searches = [
            unquote_plus(path)
            for path in self.github.requested_paths
            if path.startswith("/search/")
        ]
        self.assertEqual(len(searches), 3)
        self.assertTrue(all("user:octo is:public" in path for path in searches), searches)
        self.assertEqual(len(self.credited_changes()), 2)

    def test_a_repository_that_turns_private_leaves_the_log(self):
        for token_reads_private in (False, True):
            with self.subTest(token_reads_private=token_reads_private):
                self.github.set_public("octo/compass", True)
                self.cli("sync")
                self.github.set_public("octo/compass", False)
                self.github.token_reads_private = token_reads_private
                self.assertIn(
                    "No longer counted: https://github.com/octo/compass/issues/4", self.cli("sync")
                )
                self.assertNotIn(b"compass", b"".join(self.outputs()))
                self.assertEqual(list(self.credited_changes()), ["octo/lamp#5"])

    def test_a_repository_that_turns_private_stops_the_sync_while_an_entry_names_it(self):
        self.cli("sync")
        self.cli("add", "octo/compass#4", "--title", "The needle pointed south")
        self.cli("sync")
        before = self.outputs()
        self.github.set_public("octo/compass", False)
        self.assertIn("octo/compass isn't public under this name any more", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)

    def test_a_fork_is_left_out(self):
        self.github.repositories["octo/lamp"]["fork"] = True
        self.cli("sync")
        self.assertEqual(list(self.credited_changes()), ["octo/compass#4"])

    def test_someone_elses_commit_is_not_credited(self):
        for number, author in ((7, "friend"), (8, None)):
            self.github.add_issue("octo/compass", number, by="octo")
            sha = self.github.add_commit(
                "octo/compass", author, f"Fixes #{number}", committer="octo"
            )
            with self.subTest(author=author):
                self.cli("sync")
                self.assertNotIn(f"octo/compass#{number}", self.credited_changes())
                self.assertNotIn(sha, self.cli("review", "--all"))

    def test_a_commit_without_an_author_email_does_not_stop_the_sync(self):
        # GitHub answers with an empty object where it otherwise gives the account or null.
        self.github.add_issue("octo/compass", 7, by="octo")
        sha = self.github.add_commit("octo/compass", None, "Fixes #7", committer="octo")
        self.github.commits["octo/compass", sha]["author"] = {}
        self.cli("sync")
        self.assertEqual(sorted(self.credited_changes()), ["octo/compass#4", "octo/lamp#5"])

    def test_a_commit_that_says_it_fixes_only_a_part_is_not_counted(self):
        self.github.add_issue("octo/lamp", 7, by="friend")
        self.github.add_commit("octo/lamp", "octo", "Partly Fixes #7")
        self.assertEqual(self.github.issues["octo/lamp", 7]["state"], "closed")
        self.cli("sync")
        self.assertNotIn("octo/lamp#7", self.credited_changes())

    def test_a_login_that_someone_else_has_now_stops_the_sync_and_keeps_the_log(self):
        self.cli("sync")
        before = self.outputs()
        # The issues and changes share this account, so everything that a search finds is by the new owner of the login.
        self.github.accounts["octo"]["id"] = self.github.new_id()
        self.assertIn("now identifies a different account", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)

    def test_a_login_that_changes_hands_during_a_sync_stops_it_and_keeps_the_log(self):
        self.cli("sync")
        before, original_get = self.outputs(), self.github.get
        new_owner = {**self.github.accounts["octo"], "id": self.github.new_id()}

        def hand_over_after_the_first_look(path):
            answer = original_get(path)
            if path == "/users/octo":
                self.github.accounts["octo"] = new_owner
            return answer

        with patch.object(self.github, "get", side_effect=hand_over_after_the_first_look):
            self.assertIn("Profile changed during synchronization", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)

    def test_fixes_of_the_same_day_are_listed_by_their_number(self):
        for number in (9, 10):
            self.github.add_issue("octo/lamp", number, by="friend")
            self.github.add_commit("octo/lamp", "octo", f"Fixes #{number}")
        self.cli("sync")
        table = self.outputs()[1].decode().split("<details>")[0]
        self.assertEqual(re.findall(r"octo/lamp/issues/(\d+)", table), ["5", "9", "10"])

    def test_a_test_is_linked_to_the_fix_of_its_own_entry(self):
        self.cli("sync")
        self.cli("add", "octo/compass#4", "--title", "The needle pointed south")
        self.cli("add", "octo/lamp#5", "--test", "tests/test_lamp.py")
        settings = json.loads((self.root / "fixlog.json").read_text())
        (lamp_entry,) = [entry for entry in settings["entries"] if entry["issue"] == "octo/lamp#5"]
        self.assertEqual(lamp_entry["test_source"]["change"], "octo/lamp!6")

    def test_a_malformed_commit_author_stops_the_sync_and_keeps_the_saved_fix(self):
        self.github.add_issue("octo/compass", 7, by="friend")
        sha = self.github.add_commit("octo/compass", "octo", "Fixes #7")
        self.cli("sync")
        before = self.outputs()
        self.assertIn("octo/compass#7", self.credited_changes())
        for author in (False, 0, "", [], {"login": "octo"}):
            with self.subTest(author=author):
                self.github.commits["octo/compass", sha]["author"] = author
                self.assertIn("author identity", self.cli("sync", rc=2))
                self.assertEqual(self.outputs(), before)

    def test_a_malformed_close_reason_or_event_name_stops_the_sync_and_keeps_the_saved_fix(self):
        self.github.add_issue("octo/compass", 7, by="friend")
        self.github.add_commit("octo/compass", "octo", "Fixes #7")
        self.cli("sync")
        before = self.outputs()
        self.assertIn("octo/compass#7", self.credited_changes())
        issue = self.github.issues["octo/compass", 7]
        closing_event = issue["timeline"][0]
        not_a_word = (False, True, 0, 5, "", [], ["completed"], {}, {"name": "completed"})
        for answer, field, malformed in (
            (issue, "state_reason", not_a_word),
            (closing_event, "event", (None, *not_a_word)),
        ):
            for value in malformed:
                with self.subTest(field=field, value=value), patch.dict(answer, {field: value}):
                    self.assertIn("Malformed", self.cli("sync", rc=2))
                    self.assertEqual(self.outputs(), before)
        with self.subTest("an event without a name"), patch.dict(closing_event):
            del closing_event["event"]
            self.assertIn("Malformed", self.cli("sync", rc=2))
            self.assertEqual(self.outputs(), before)

    def test_a_valid_answer_that_does_not_support_a_fix_ends_its_credit_without_stopping_the_sync(
        self,
    ):
        self.github.add_issue("octo/compass", 7, by="friend")
        self.github.add_commit("octo/compass", "octo", "Fixes #7")
        issue = self.github.issues["octo/compass", 7]
        reopening = {
            "event": "reopened",
            "id": self.github.new_id(),
            "created_at": "2026-01-11T12:00:00Z",
        }
        for changed_fields in (
            {"state_reason": None},
            {"state_reason": "not_planned"},
            {"state_reason": "duplicate"},
            {"state_reason": "a reason that GitHub adds later"},
            {
                "state": "open",
                "state_reason": "reopened",
                "closed_at": None,
                "timeline": [*issue["timeline"], reopening],
            },
        ):
            with self.subTest(changed_fields):
                self.cli("sync")
                self.assertIn("octo/compass#7", self.credited_changes())
                with patch.dict(issue, changed_fields):
                    self.assertIn(
                        "No longer counted: https://github.com/octo/compass/issues/7",
                        self.cli("sync"),
                    )
                self.assertEqual(sorted(self.credited_changes()), ["octo/compass#4", "octo/lamp#5"])

    def test_an_event_that_fixlog_does_not_know_changes_nothing(self):
        self.cli("sync")
        before = self.outputs()
        self.github.issues["octo/compass", 4]["timeline"].append(
            {"event": "an event that GitHub adds later", "source": 5}
        )
        self.cli("sync")
        self.assertEqual(self.outputs(), before)

    def test_a_failed_read_stops_the_sync_instead_of_dropping_a_fix(self):
        self.cli("sync")
        before = self.outputs()
        self.github.add_issue("octo/compass", 7, by="friend")
        self.github.add_commit("octo/compass", "octo", "Fixes #7")
        real_get = self.github.get
        for unreadable in ("/repos/octo/compass", "/repos/octo/compass/issues/7/timeline"):

            def get(path):
                if path.split("?")[0] == unreadable:
                    raise Problem("GitHub returned HTTP 500.")
                return real_get(path)

            with self.subTest(unreadable=unreadable), patch.object(self.github, "get", get):
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), before)

    def test_a_closing_commit_that_is_gone_does_not_stop_the_sync(self):
        self.github.add_issue("octo/compass", 7, by="octo")
        lost_sha = self.github.add_commit("octo/compass", "octo", "Fixes #7")
        del self.github.commits["octo/compass", lost_sha]
        self.cli("sync")
        self.assertEqual(sorted(self.credited_changes()), ["octo/compass#4", "octo/lamp#5"])

    def test_a_closed_issue_without_a_bug_label_is_not_counted(self):
        self.github.add_issue("octo/compass", 7, by="octo", labels=("question",))
        self.github.add_commit("octo/compass", "octo", "Fixes #7")
        self.cli("sync")
        self.assertNotIn("octo/compass#7", self.credited_changes())
        self.track("octo/*", bug_labels=["bug", "question"])
        self.cli("sync")
        self.assertIn("octo/compass#7", self.credited_changes())
        self.track("octo/*", bug_labels=[])
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {})

    def test_the_bug_label_shows_as_plain_text(self):
        label = "[bug](https://example.com)"
        self.github.add_issue("octo/compass", 7, by="octo", labels=(label,))
        self.github.add_commit("octo/compass", "octo", "Fixes #7")
        self.track("octo/*", bug_labels=[label])
        self.cli("sync")
        self.assertIn(rb"issue label: \[bug\](https://example.com).", self.outputs()[1])

    def test_the_uncurated_discoveries_stay_listed_when_since_moves_past_them(self):
        reported_issue, closing_commit = "octo/compass#7", f"octo/compass@{self.closing_sha}"
        self.github.add_issue("octo/compass", 7, by="octo")
        self.cli("sync")
        found = {reported_issue, closing_commit}
        self.assertLessEqual(found, set(self.records()["candidates"]))
        self.track("octo/*", since="2026-02-01")
        self.cli("sync")
        self.assertLessEqual(found, set(self.records()["candidates"]))

    def test_a_counted_fix_stays_when_since_moves_past_it(self):
        self.track("octo/*", since="2026-01-05")
        self.cli("sync")
        credited = self.credited_changes()
        self.assertEqual(len(credited), 2)
        self.track("octo/*", since="2026-02-01")
        self.cli("sync")
        self.assertEqual(self.credited_changes(), credited)

    def test_an_entry_can_name_any_public_repository_of_the_owner(self):
        self.github.add_issue("octo/unrelated", 8, by="octo")
        sha = self.github.add_commit("octo/unrelated", "octo", "Work without a link")
        self.cli(
            "add",
            "octo/unrelated#8",
            "--title",
            "The lid did not close",
            "--full",
            f"octo/unrelated@{sha}",
        )
        self.assertIn(
            'isn\'t in the "repositories" setting',
            self.cli("add", "friend/tool#1", "--title", "Elsewhere", rc=2),
        )
        self.cli("sync")
        self.assertIn(b"The lid did not close", self.outputs()[1])
        self.cli("check")

    def test_too_many_closed_bugs_stop_the_sync_and_keep_the_log(self):
        self.cli("sync")
        before = self.outputs()
        for number in range(100, 1100):
            self.github.add_issue("octo/unrelated", number, by="friend")
            self.github.close_issue(
                "octo/unrelated", number, by="friend", at="2025-06-01T12:00:00Z"
            )
        self.assertIn("narrow 'since'", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)
        self.track("octo/*", since="2026-01-01")
        self.cli("sync")
        self.assertEqual(len(self.credited_changes()), 2)

    def test_a_result_from_another_owner_is_refused(self):
        self.github.add_repository("friend/tool")
        self.github.add_issue("friend/tool", 3, by="octo")
        self.github.add_commit("friend/tool", "octo", "Fixes #3")
        real_fits = self.github.fits
        with patch.object(
            self.github,
            "fits",
            lambda name, artifact, term, value: term == "user"
            or real_fits(name, artifact, term, value),
        ):
            self.assertIn("a repository that wasn't asked for", self.cli("sync", rc=2))

    def test_the_selection_is_checked_before_building(self):
        self.cli("sync")
        for repositories in (["octo/lamp"], ["friend/*"], ["octo/*", "friend/tool"]):
            with self.subTest(repositories=repositories):
                self.track(*repositories)
                self.assertIn("Repository selection changed", self.cli("check", rc=2))

    def test_the_star_stands_only_for_all_repositories_of_one_owner(self):
        for source in ("*", "*/*", "octo/", "octo/*x", "octo/comp*", "Octo/*", "octo/**"):
            with self.subTest(source=source), self.assertRaises(Problem):
                validated_config({**self.config, "repositories": [source]})

    def test_init_accepts_it(self):
        folder = self.root / "new"
        self.cli("--root", str(folder), "init", "--user", "octo", "--repo", "Octo/*")
        self.assertEqual(
            json.loads((folder / "fixlog.json").read_text())["repositories"], ["octo/*"]
        )


if __name__ == "__main__":
    unittest.main()

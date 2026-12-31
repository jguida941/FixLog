"""An entry that was hidden for a while comes back as the same fix of the same bug, or not at all."""

import json
import unittest
from unittest.mock import patch

from fixlog.model import NotPublicOnGitHub, Problem, validate_snapshot, wildcard_owner
from tests import test_owner_repositories as fixture

ISSUE = "octo/compass#4"
LAMP_ISSUE, LAMP_PULL = "octo/lamp#5", "octo/lamp!6"
TITLE = "The needle pointed south"
SOURCES = (("octo/*",), ("octo/compass", "octo/lamp"))


class HiddenEntries(unittest.TestCase):
    save = fixture.OwnerRepositories.save
    cli = fixture.OwnerRepositories.cli
    outputs = fixture.OwnerRepositories.outputs
    track = fixture.OwnerRepositories.track
    records = fixture.OwnerRepositories.records
    credited_changes = fixture.OwnerRepositories.credited_changes

    def setUp(self):
        fixture.OwnerRepositories.setUp(self)
        self.fix = f"octo/compass@{self.closing_sha}"

    def change_settings(self, **settings):
        path = self.root / "fixlog.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), **settings}))

    def log_without_candidates(self):
        """The README and the records, without the list of what else Fixlog found. A hidden change isn't on it."""
        records = self.records()
        del records["candidates"]
        return self.outputs()[1], records

    def hide(self, *refs):
        for ref in refs:
            self.cli("exclude", ref)
        self.cli("sync")

    def show_again(self, *refs):
        for ref in refs:
            self.cli("exclude", ref, "--undo")

    def make_compass_again(self):
        """Another repository under the same name, where the same account fixed an issue with the same number."""
        for artifacts in (self.github.issues, self.github.pulls, self.github.commits):
            for key in [key for key in artifacts if key[0] == "octo/compass"]:
                del artifacts[key]
        self.github.add_repository("octo/compass")
        self.github.add_issue("octo/compass", 4, by="friend")
        self.github.add_commit("octo/compass", "octo", "Fixes #4")

    def test_it_comes_back_as_it_was_also_if_since_moved_past_it(self):
        still_shown = {
            (ISSUE,): {LAMP_ISSUE},
            (self.fix,): {LAMP_ISSUE},
            (LAMP_ISSUE,): {ISSUE},
            (LAMP_ISSUE, LAMP_PULL): {ISSUE},
            (ISSUE, LAMP_ISSUE): set(),
        }
        for sources in SOURCES:
            for hidden, others in still_shown.items():
                for token in ("token", None):
                    with self.subTest(sources=sources, hidden=hidden, token=token):
                        self.setUp()
                        self.track(*sources, since="2026-01-05", issue_titles=True)
                        self.cli("add", ISSUE, "--title", TITLE)
                        self.cli("sync")
                        self.cli("add", ISSUE, "--test", "tests/test_needle.py")
                        self.change_settings(since="2026-02-01")
                        self.cli("sync")
                        before = self.log_without_candidates()
                        self.assertEqual(set(self.credited_changes()), {ISSUE, LAMP_ISSUE})
                        self.assertIn(b"tests/test_needle.py", before[0])
                        self.github.token = token
                        self.hide(*hidden)
                        self.cli("check")
                        self.assertEqual(set(self.credited_changes()), others)
                        self.cli("sync")
                        self.show_again(*hidden)
                        self.cli("sync")
                        self.assertEqual(self.log_without_candidates(), before)

    def test_it_does_not_count_if_github_no_longer_shows_the_fix(self):
        self.track("octo/*", since="2026-01-05")
        self.cli("sync")
        self.change_settings(since="2026-02-01")
        self.hide(ISSUE)
        self.github.reopen_issue("octo/compass", 4, by="friend", at="2026-02-02T12:00:00Z")
        self.show_again(ISSUE)
        self.cli("sync")
        self.assertEqual(set(self.credited_changes()), {LAMP_ISSUE})
        self.github.close_issue("octo/compass", 4, by="friend", at="2026-02-03T12:00:00Z")
        self.cli("sync")
        self.assertEqual(set(self.credited_changes()), {LAMP_ISSUE})

    def test_it_is_refused_if_its_repository_was_deleted_and_made_again(self):
        entries = {
            "found by Fixlog": (),
            "with a typed title": ("add", ISSUE, "--title", TITLE),
            "linked by hand": ("add", ISSUE, "--title", TITLE, "--full", self.fix),
        }
        for sources in SOURCES:
            for name, command in entries.items():
                for made_again_while_hidden in (True, False):
                    with self.subTest(name, sources=sources, while_hidden=made_again_while_hidden):
                        self.setUp()
                        self.track(*sources)
                        if command:
                            self.cli(*command)
                        self.cli("sync")
                        self.change_settings(since="2026-02-01")
                        self.hide(ISSUE)
                        if made_again_while_hidden:
                            self.make_compass_again()
                            if wildcard_owner(sources[0]):
                                self.cli("sync")
                            self.show_again(ISSUE)
                        else:
                            self.show_again(ISSUE)
                            self.make_compass_again()
                        before = self.outputs()
                        self.assertIn("Repository identity changed", self.cli("sync", rc=2))
                        self.assertEqual(self.outputs(), before)

    def test_it_is_refused_too_if_only_its_fix_is_in_the_repository_that_was_made_again(self):
        change = f"octo/unrelated@{self.github.add_commit('octo/unrelated', 'octo', 'A change')}"
        self.cli("add", LAMP_ISSUE, "--title", TITLE, "--full", change)
        self.cli("sync")
        self.hide(LAMP_ISSUE)
        self.github.add_repository("octo/unrelated")
        self.cli("sync")
        self.assertEqual(set(self.records()["repos"]["octo/unrelated"]), {"id", "fork"})
        self.show_again(LAMP_ISSUE)
        self.assertIn("Repository identity changed", self.cli("sync", rc=2))

    def hide_the_pull_so_that_a_newer_fix_takes_over(self):
        """Hide only the pull request of a fix, and fix the issue again. Returns the commit that counts now."""
        self.hide(LAMP_PULL)
        self.assertEqual(self.credited_changes(), {ISSUE: self.fix})
        self.github.reopen_issue("octo/lamp", 5, by="friend", at="2026-01-11T12:00:00Z")
        sha = self.github.add_commit("octo/lamp", "octo", "Fixes #5", at="2026-01-12T12:00:00Z")
        newer_fix = f"octo/lamp@{sha}"
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {ISSUE: self.fix, LAMP_ISSUE: newer_fix})
        return newer_fix

    def test_a_fix_that_took_the_place_of_a_hidden_one_stays(self):
        self.cli("sync")
        newer_fix = self.hide_the_pull_so_that_a_newer_fix_takes_over()
        self.change_settings(since="2026-02-01")
        for _ in range(3):
            self.cli("sync")
            self.assertEqual(self.credited_changes(), {ISSUE: self.fix, LAMP_ISSUE: newer_fix})

    def test_a_newer_fix_stays_without_a_token_if_an_older_one_is_shown_again(self):
        """Only GitHub's answer to a request with a token named the newer pull request as what closed the issue."""
        first_pull, second_pull = "octo/compass!8", "octo/compass!9"
        self.github.add_issue("octo/compass", 7, by="friend")
        self.github.merge_pull("octo/compass", 8, by="octo", body="Fixes #7", message="First try")
        self.cli("sync")
        self.assertEqual(self.credited_changes()["octo/compass#7"], first_pull)
        self.hide(first_pull)
        self.github.reopen_issue("octo/compass", 7, by="friend", at="2026-01-11T12:00:00Z")
        self.github.merge_pull(
            "octo/compass",
            9,
            by="octo",
            body="Fixes #7",
            message="Second try",
            at="2026-01-12T12:00:00Z",
        )
        self.cli("sync")
        self.assertEqual(self.credited_changes()["octo/compass#7"], second_pull)
        self.github.token = None
        self.show_again(first_pull)
        self.cli("sync")
        self.assertEqual(self.credited_changes().get("octo/compass#7"), second_pull)

    def test_nothing_is_saved_again_after_a_newer_fix_took_over(self):
        with patch("fixlog.cli.utc_today", return_value="2026-03-02"):
            self.cli("sync")
            self.hide_the_pull_so_that_a_newer_fix_takes_over()
        saved = self.outputs()
        for later_day in ("2026-03-03", "2026-03-04"):
            with patch("fixlog.cli.utc_today", return_value=later_day):
                self.cli("sync", "--changes-only")
            self.assertEqual(self.outputs(), saved)

    def test_a_fix_comes_back_once_its_pull_request_is_shown_again(self):
        """Hiding the pull request covers its merge commit. Hiding the commit too changes nothing."""
        merge_commit = f"octo/lamp@{self.github.pulls['octo/lamp', 6]['merge_commit_sha']}"
        for token in ("token", None):
            for shown_again in ("pull", "commit", "both", "neither"):
                for syncs_before_the_commit_is_hidden in (0, 2):
                    with self.subTest(
                        token=token, shown=shown_again, syncs=syncs_before_the_commit_is_hidden
                    ):
                        self.setUp()
                        self.track("octo/*")
                        self.cli("sync")
                        self.hide(LAMP_PULL)
                        self.assertEqual(self.credited_changes(), {ISSUE: self.fix})
                        self.change_settings(since="2026-02-01")
                        self.github.token = token
                        for _ in range(syncs_before_the_commit_is_hidden):
                            self.cli("sync")
                        self.hide(merge_commit)
                        self.assertEqual(self.credited_changes(), {ISSUE: self.fix})
                        self.cli("sync")
                        self.cli("check")
                        refs, credited = {
                            "pull": ([LAMP_PULL], LAMP_PULL),
                            "commit": ([merge_commit], None),
                            "both": ([LAMP_PULL, merge_commit], LAMP_PULL),
                            "neither": ([], None),
                        }[shown_again]
                        self.show_again(*refs)
                        self.cli("sync")
                        self.assertEqual(self.credited_changes().get(LAMP_ISSUE), credited)

    def test_a_sync_goes_on_while_its_repository_is_private(self):
        self.cli("add", ISSUE, "--title", TITLE, "--full", self.fix)
        self.cli("sync")
        before = self.outputs()
        self.hide(ISSUE)
        self.github.set_public("octo/compass", False)
        self.cli("sync")
        self.assertEqual(set(self.credited_changes()), {LAMP_ISSUE})
        self.github.set_public("octo/compass", True)
        self.show_again(ISSUE)
        self.cli("sync")
        self.assertEqual(self.outputs(), before)

    def test_the_records_forget_it_if_its_repository_turns_private(self):
        for token_reads_private in (False, True):
            for hidden in ("issue", "fix"):
                with self.subTest(hidden=hidden, token_reads_private=token_reads_private):
                    self.setUp()
                    self.cli("sync")
                    before = self.outputs()
                    ref = {"issue": ISSUE, "fix": self.fix}[hidden]
                    self.hide(ref)
                    self.github.token_reads_private = token_reads_private
                    self.github.set_public("octo/compass", False)
                    self.cli("sync")
                    self.assertNotIn(b"compass", b"".join(self.outputs()))
                    self.cli("check")
                    self.github.set_public("octo/compass", True)
                    self.show_again(ref)
                    self.cli("sync")
                    self.assertEqual(self.outputs(), before)

    def test_an_outage_does_not_pass_for_a_repository_that_turned_private(self):
        self.cli("sync")
        self.hide(ISSUE)
        self.change_settings(since="2026-02-01")  # Only the records still know the hidden fix.
        self.cli("sync")
        before, answer = self.outputs(), self.github.get

        def get(path):
            if path == "/repos/octo/compass":
                raise Problem("GitHub is unavailable.")
            return answer(path)

        with patch.object(self.github, "get", get):
            self.assertIn("GitHub is unavailable.", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)

    def test_a_hidden_fix_stays_if_only_one_answer_says_that_its_repository_is_gone(self):
        """A sync asks for the repository by its name twice while another fix from it is still shown, and stops if only
        one answer says that it is gone. No other fix may leave the log either."""
        for wrong_answer in (1, 2):
            with self.subTest(wrong_answer=wrong_answer):
                self.setUp()
                self.github.add_issue("octo/compass", 9, by="friend")
                self.github.add_commit("octo/compass", "octo", "Fixes #9")
                self.cli("sync")
                before = self.credited_changes()
                self.assertEqual(set(before), {ISSUE, "octo/compass#9", LAMP_ISSUE})
                self.hide(ISSUE)
                self.change_settings(since="2026-02-01")  # Only the records still know the fixes.
                answer, questions = self.github.get, []

                def get(path):
                    if path == "/repos/octo/compass":
                        questions.append(path)
                        if len(questions) == wrong_answer:
                            raise NotPublicOnGitHub("GitHub returned HTTP 404 for octo/compass.")
                    return answer(path)

                with patch.object(self.github, "get", get):
                    self.cli("sync", rc=2)
                self.show_again(ISSUE)
                self.cli("sync")
                self.assertEqual(self.credited_changes(), before)

    def test_a_hidden_fix_stays_if_only_another_repository_turns_private(self):
        self.cli("sync")
        credited = self.credited_changes()[LAMP_ISSUE]
        self.hide(ISSUE, LAMP_ISSUE)
        self.github.set_public("octo/compass", False)
        self.cli("sync")
        self.assertEqual(set(self.records().get("hidden_credits", ())), {LAMP_ISSUE})
        self.show_again(LAMP_ISSUE)
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {LAMP_ISSUE: credited})

    def test_an_issue_that_was_never_in_the_log_can_be_hidden(self):
        for when in ("before the first sync", "after it"):
            with self.subTest(when):
                self.hide("octo/unrelated#1")
                self.assertEqual(set(self.credited_changes()), {ISSUE, LAMP_ISSUE})
                self.assertEqual(set(self.records()["repos"]), {"octo/compass", "octo/lamp"})
                self.show_again("octo/unrelated#1")
                self.cli("sync")

    def test_the_records_remember_the_repository_of_a_hidden_entry_with_a_typed_title(self):
        self.cli("add", ISSUE, "--title", TITLE)
        self.cli("sync")
        self.hide(ISSUE)
        hidden = self.log_without_candidates()
        self.github.set_public("octo/compass", False)
        self.cli("sync")
        self.assertEqual(self.log_without_candidates(), hidden)
        self.make_compass_again()
        self.show_again(ISSUE)
        self.assertIn("Repository identity changed", self.cli("sync", rc=2))

    def test_the_readme_leaves_it_out_already_before_a_sync(self):
        self.cli("sync")
        for hidden in (ISSUE, self.fix, LAMP_ISSUE, LAMP_PULL):
            with self.subTest(hidden=hidden):
                self.cli("exclude", hidden)
                self.cli("build")
                self.assertEqual(self.credited_changes().keys(), {ISSUE, LAMP_ISSUE})
                self.assertIn(b"**1 recorded fix**", self.outputs()[1])
                self.cli("exclude", hidden, "--undo")

    def test_the_log_shows_nothing_of_it(self):
        self.track("octo/*", issue_titles=True)
        self.github.issues["octo/compass", 4]["title"] = TITLE
        self.cli("sync")
        self.assertIn(TITLE.encode(), self.outputs()[0])
        self.assertNotIn("hidden_credits", self.records())
        self.hide(ISSUE)
        records, readme = self.outputs()
        self.assertNotIn(TITLE.encode(), records + readme)
        self.assertNotIn(b"compass", readme)
        self.assertEqual(self.records()["counted"], [LAMP_ISSUE])

    def test_the_way_out_in_the_guide_works_with_a_hidden_entry_too(self):
        self.track("octo/compass", "octo/lamp")
        self.cli("sync")
        self.hide(ISSUE)
        self.make_compass_again()
        self.assertIn("Repository identity changed", self.cli("sync", rc=2))
        self.change_settings(repositories=["octo/lamp"], exclude=[])
        self.cli("sync")
        self.assertNotIn(b"compass", b"".join(self.outputs()))
        self.change_settings(repositories=["octo/compass", "octo/lamp"])
        self.cli("sync")
        self.assertEqual(set(self.credited_changes()), {ISSUE, LAMP_ISSUE})

    def test_damaged_records_of_it_are_refused(self):
        self.cli("sync")
        self.hide(ISSUE)
        records = self.records()
        validate_snapshot(records)
        (credit,) = records["hidden_credits"][ISSUE]
        for damaged in (
            [],
            None,
            {ISSUE: None},
            {ISSUE: []},
            {ISSUE: credit},
            {ISSUE: [None]},
            {ISSUE: [credit, credit]},
            {ISSUE: [credit, {**credit, "ref": "octo/compass!5", "revision": "main"}]},
            {ISSUE: [{**credit, "ref": "octo/lamp!6"}]},
            {ISSUE: [{**credit, "ref": ISSUE}]},
            {ISSUE: [{**credit, "event_id": "1"}]},
            {ISSUE: [{**credit, "event_id": 0}]},
            {ISSUE: [{**credit, "revision": None}]},
            {ISSUE: [{**credit, "revision": "main"}]},
            {ISSUE: [{**credit, "bug_label": ""}]},
            {ISSUE: [{**credit, "title": TITLE}]},
            {"octo/unrelated#4": [{**credit, "ref": "octo/unrelated!5"}]},
            {self.fix: [credit]},
        ):
            with self.subTest(damaged), self.assertRaises(Problem):
                validate_snapshot({**records, "hidden_credits": damaged})
        records["repos"]["octo/compass"]["fork"] = True
        with self.assertRaises(Problem):
            validate_snapshot(records)

    def test_records_that_contradict_a_shown_fix_are_refused(self):
        self.cli("sync")
        for ref, wrong_facts in (
            (self.fix, {"own": False, "author_id": 1}),
            (self.fix, {"state": "other"}),
            (ISSUE, {"state": "open"}),
            (LAMP_PULL, {"sha": self.closing_sha}),
        ):
            records = self.records()
            validate_snapshot(records)
            self.assertIn(ref, records["items"])
            records["items"][ref].update(wrong_facts)
            with self.subTest(ref=ref, wrong_facts=wrong_facts):
                with self.assertRaisesRegex(Problem, "Invalid recorded closure binding"):
                    validate_snapshot(records)


if __name__ == "__main__":
    unittest.main()

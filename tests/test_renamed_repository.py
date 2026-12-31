"""A saved fix stays if its repository gets a new name on GitHub, and leaves only if the repository isn't public now."""

import unittest
from unittest.mock import patch

from fixlog.model import NotPublicOnGitHub
from tests import test_hidden_entries as fixture
from tests.test_hidden_entries import ISSUE, LAMP_ISSUE, LAMP_PULL

RENAMED_ISSUE = "octo/needle#4"


class RenamedRepository(unittest.TestCase):
    save = fixture.HiddenEntries.save
    cli = fixture.HiddenEntries.cli
    outputs = fixture.HiddenEntries.outputs
    track = fixture.HiddenEntries.track
    records = fixture.HiddenEntries.records
    credited_changes = fixture.HiddenEntries.credited_changes
    change_settings = fixture.HiddenEntries.change_settings
    hide = fixture.HiddenEntries.hide
    show_again = fixture.HiddenEntries.show_again

    def setUp(self):
        """Two fixes that only the records still know, because the searches start after them."""
        fixture.HiddenEntries.setUp(self)
        self.renamed_fix = f"octo/needle@{self.closing_sha}"
        self.cli("sync")
        self.change_settings(since="2026-02-01")
        self.assertEqual(self.credited_changes(), {ISSUE: self.fix, LAMP_ISSUE: LAMP_PULL})

    def rename_compass(self, new_name="octo/needle"):
        self.github.rename_repository("octo/compass", new_name)

    def assert_sync_stops(self, *messages):
        before = self.outputs()
        output = self.cli("sync", rc=2)
        for message in messages:
            self.assertIn(message, output)
        self.assertEqual(self.outputs(), before)

    def test_its_fixes_stay_under_the_new_name(self):
        candidates = self.records()["candidates"]
        self.assertIn(self.fix, candidates)
        self.rename_compass()
        for _ in range(3):
            self.cli("sync")
            self.cli("check")
            self.assertEqual(
                self.credited_changes(), {RENAMED_ISSUE: self.renamed_fix, LAMP_ISSUE: LAMP_PULL}
            )
            self.assertEqual(
                self.records()["candidates"],
                sorted(ref.replace("compass", "needle") for ref in candidates),
            )
            self.assertNotIn(b"compass", b"".join(self.outputs()))

    def test_a_pull_request_stays_the_fix_under_the_new_name(self):
        self.github.rename_repository("octo/lamp", "octo/beacon")
        self.cli("sync")
        self.assertEqual(
            self.credited_changes(), {ISSUE: self.fix, "octo/beacon#5": "octo/beacon!6"}
        )

    def test_two_repositories_can_swap_their_names(self):
        self.github.rename_repository("octo/compass", "octo/spare")
        self.github.rename_repository("octo/lamp", "octo/compass")
        self.cli("sync")
        self.assertEqual(
            self.credited_changes(),
            {"octo/spare#4": f"octo/spare@{self.closing_sha}", "octo/compass#5": "octo/compass!6"},
        )

    def test_a_repository_that_takes_the_name_of_a_deleted_one_stops_the_sync(self):
        """The records then hold two repositories for one name. Which one comes first in them must not matter."""
        for deleted, renamed in (("octo/compass", "octo/lamp"), ("octo/lamp", "octo/compass")):
            for repositories in (["octo/*"], [deleted]):
                with self.subTest(deleted=deleted, repositories=repositories):
                    self.setUp()
                    del self.github.repositories[deleted]
                    self.github.rename_repository(renamed, deleted)
                    self.change_settings(repositories=repositories)
                    self.assert_sync_stops("Repository identity changed")
                    self.github.add_repository("octo/spare")
                    self.change_settings(repositories=["octo/spare"])
                    self.cli("sync")
                    self.change_settings(repositories=["octo/*"], since="2020-01-01")
                    self.cli("sync")
                    self.assertEqual(len(self.credited_changes()), 1)

    def test_an_entry_of_your_own_keeps_what_the_records_know_once_it_uses_the_new_name(self):
        """GitHub can call a reopened issue just open. Only the records then know that it was closed before."""
        self.cli("add", ISSUE, "--title", "The needle pointed south", "--full", self.fix)
        self.cli("sync")
        self.github.reopen_issue("octo/compass", 4, by="friend", at="2026-02-02T12:00:00Z")
        self.github.issues["octo/compass", 4]["state_reason"] = None
        self.cli("sync")
        self.assertEqual(self.records()["items"][ISSUE]["state"], "reopened")
        self.rename_compass()
        self.assert_sync_stops("octo/compass isn't public under this name any more")
        config = (self.root / "fixlog.json").read_text().replace("octo/compass", "octo/needle")
        (self.root / "fixlog.json").write_text(config)
        self.cli("sync")
        self.assertEqual(self.records()["items"][RENAMED_ISSUE]["state"], "reopened")

    def test_a_hidden_entry_has_to_use_the_new_name_too(self):
        """Its issue is in another repository. Only its fix is in the one with the new name."""
        self.cli("add", LAMP_ISSUE, "--title", "The lamp stayed dark", "--full", self.fix)
        self.hide(LAMP_ISSUE)
        self.rename_compass()
        self.assert_sync_stops("octo/compass has a new name: octo/needle", "entries")

    def test_a_wrong_answer_about_its_name_stops_the_sync(self):
        answer = self.github.get
        for hidden in ((), (ISSUE,)):
            for wrong_answer in (1, 2):
                with self.subTest(hidden=hidden, wrong_answer=wrong_answer):
                    self.setUp()
                    self.hide(*hidden)
                    answer, questions = self.github.get, []

                    def get(path):
                        if path == "/repos/octo/compass":
                            questions.append(path)
                            if len(questions) == wrong_answer:
                                raise NotPublicOnGitHub("GitHub returned HTTP 404.")
                        return answer(path)

                    with patch.object(self.github, "get", get):
                        if hidden and wrong_answer == 2:  # A hidden fix takes one question.
                            self.cli("sync")
                        else:
                            self.assert_sync_stops()
                    self.show_again(*hidden)
                    self.cli("sync")
                    self.assertEqual(
                        self.credited_changes(), {ISSUE: self.fix, LAMP_ISSUE: LAMP_PULL}
                    )

    def test_a_wrong_answer_about_its_id_stops_the_sync(self):
        self.rename_compass()
        answer = self.github.get
        unclear = "Public repository identity or visibility could not be confirmed."
        wrong_answers = [
            ({"id": 987}, "contradict each other"),
            ({"full_name": "octo/compass"}, "contradict each other"),
            *(
                ({"full_name": name}, unclear)
                for name in (None, "", "octo", "octo/a b", "octo/a/b")
            ),
            ({"private": None}, unclear),
            ({"visibility": "internal"}, unclear),
        ]
        for wrong_fields, message in wrong_answers:

            def get(path):
                repository_facts, headers = answer(path)
                if path.startswith("/repositories/"):
                    repository_facts = {**repository_facts, **wrong_fields}
                return repository_facts, headers

            with self.subTest(wrong_fields), patch.object(self.github, "get", get):
                self.assert_sync_stops(message)

    def test_its_fixes_leave_if_it_is_private_under_the_new_name(self):
        for token_reads_private in (False, True):
            with self.subTest(token_reads_private=token_reads_private):
                self.setUp()
                self.rename_compass()
                self.github.set_public("octo/needle", False)
                self.github.token_reads_private = token_reads_private
                self.cli("sync")
                self.assertEqual(self.credited_changes(), {LAMP_ISSUE: LAMP_PULL})
                for name in (b"compass", b"needle"):
                    self.assertNotIn(name, b"".join(self.outputs()))

    def test_a_hidden_fix_stays_hidden_once_the_settings_use_the_new_name(self):
        for old_ref, new_ref in ((ISSUE, RENAMED_ISSUE), (self.fix, self.renamed_fix)):
            with self.subTest(old_ref):
                self.setUp()
                self.hide(old_ref)
                self.rename_compass()
                self.assert_sync_stops("octo/compass has a new name: octo/needle", "exclude")
                self.change_settings(exclude=[new_ref])
                for _ in range(2):
                    self.cli("sync")
                    self.assertEqual(self.credited_changes(), {LAMP_ISSUE: LAMP_PULL})
                self.show_again(new_ref)
                self.cli("sync")
                self.assertEqual(self.credited_changes()[RENAMED_ISSUE], self.renamed_fix)

    def test_a_repository_of_another_owner_now_stops_the_sync_until_the_settings_cover_it(self):
        self.github.add_account("friends")
        self.rename_compass("friends/compass")
        self.assert_sync_stops("octo/compass has a new name: friends/compass", '"repositories"')
        self.change_settings(repositories=["octo/*", "friends/compass"])
        self.cli("sync")
        moved = {"friends/compass#4": f"friends/compass@{self.closing_sha}"}
        self.assertEqual(self.credited_changes(), {**moved, LAMP_ISSUE: LAMP_PULL})
        self.change_settings(repositories=["octo/*"])
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {LAMP_ISSUE: LAMP_PULL})

    def test_the_fixes_of_a_named_repository_stay_once_the_settings_use_its_new_name(self):
        self.change_settings(repositories=["octo/compass", "octo/lamp"])
        self.cli("sync")
        self.rename_compass()
        self.assert_sync_stops("octo/compass isn't public under this name any more")
        self.change_settings(repositories=["octo/needle", "octo/lamp"])
        self.cli("sync")
        self.assertEqual(
            self.credited_changes(), {RENAMED_ISSUE: self.renamed_fix, LAMP_ISSUE: LAMP_PULL}
        )

    def test_the_fixes_of_a_repository_that_was_taken_out_of_the_settings_leave(self):
        self.change_settings(repositories=["octo/lamp"])
        self.cli("sync")
        self.assertEqual(self.credited_changes(), {LAMP_ISSUE: LAMP_PULL})
        self.assertNotIn(b"compass", b"".join(self.outputs()))


if __name__ == "__main__":
    unittest.main()

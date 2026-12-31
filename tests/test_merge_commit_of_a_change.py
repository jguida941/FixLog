"""A pull request that you say isn't the fix, and the commit that it was merged as.

GitHub can name either one as what closed an issue. "Not the fix" for the pull request covers the commit too. The commit
alone can be set aside, and then the pull request still counts.
"""

import json
import unittest
from unittest.mock import patch

from tests import test_hidden_entries as fixture

COMPASS, ISSUE, OTHER_ISSUE = "octo/compass", "octo/compass#7", "octo/compass#8"
PULL = "octo/compass!9"
WAYS_TO_MERGE = {
    "squashed with the text of the pull request": {"body": "Fixes #7"},
    "squashed with another text": {"body": "Point north", "message": "Fixes #7"},
    "merged with the button": {
        "body": "",
        "title": "Fixes #7",
        "message": "Merge pull request #9 from octo/fix\n\nFixes #7",
        "merged_by": "octo",
    },
}


class MergeCommitOfAChange(unittest.TestCase):
    save = fixture.HiddenEntries.save
    cli = fixture.HiddenEntries.cli
    outputs = fixture.HiddenEntries.outputs
    track = fixture.HiddenEntries.track
    records = fixture.HiddenEntries.records
    credited_changes = fixture.HiddenEntries.credited_changes
    change_settings = fixture.HiddenEntries.change_settings
    log_without_candidates = fixture.HiddenEntries.log_without_candidates
    hide = fixture.HiddenEntries.hide
    show_again = fixture.HiddenEntries.show_again

    def setUp(self):
        fixture.HiddenEntries.setUp(self)
        for number in (7, 8):
            self.github.add_issue(COMPASS, number, by="friend")

    def merge_pull(self, **texts):
        self.github.merge_pull(COMPASS, 9, by="octo", **texts)
        self.merge_commit = f"{COMPASS}@{self.github.pulls[COMPASS, 9]['merge_commit_sha']}"

    def every_merge(self):
        """Each way to merge, in a new log for each way to name the repository, after its first sync."""
        for sources in fixture.SOURCES:
            for name, texts in WAYS_TO_MERGE.items():
                with self.subTest(name, sources=sources):
                    self.setUp()
                    self.track(*sources, since="2026-01-05")
                    self.merge_pull(**texts)
                    self.cli("sync")
                    self.assertIn(self.credited_changes()[ISSUE], (PULL, self.merge_commit))
                    yield

    def assert_not_the_fix(self):
        self.assertNotIn(ISSUE, self.credited_changes())
        self.assertNotIn(ISSUE, [pair["issue"] for pair in self.records().get("suggestions", [])])

    def test_a_reference_to_the_pull_request_covers_the_commit(self):
        for _ in self.every_merge():
            self.cli("add", ISSUE, "--title", "It pointed south", "--reference", PULL)
            for _ in range(2):
                self.cli("sync")
                self.assert_not_the_fix()

    def test_hiding_the_pull_request_covers_the_commit_until_it_is_shown_again(self):
        for _ in self.every_merge():
            self.change_settings(since="2026-02-01")
            self.cli("sync")
            before = self.log_without_candidates()
            self.hide(PULL)
            self.assert_not_the_fix()
            self.cli("sync")
            self.assert_not_the_fix()
            self.show_again(PULL)
            self.cli("sync")
            self.assertEqual(self.log_without_candidates(), before)

    def test_a_commit_that_counted_in_place_of_its_hidden_pull_request_leaves(self):
        """Fixlog 0.6.0 before this rule saved the commit."""
        for _ in self.every_merge():
            path = self.root / "data" / "records.json"
            records = json.loads(path.read_text())
            credit = records["auto"][ISSUE]
            records["items"][self.merge_commit] = {
                **records["items"][credit["ref"]],
                "state": "default",
            }
            records["auto"][ISSUE] = {**credit, "ref": self.merge_commit}
            if credit["ref"] == PULL:
                records["hidden_credits"] = {ISSUE: [credit]}
            path.write_text(json.dumps(records))
            self.change_settings(since="2026-02-01")
            self.hide(PULL)
            self.assert_not_the_fix()
            self.show_again(PULL)
            self.cli("sync")
            self.assertEqual(self.credited_changes()[ISSUE], credit["ref"])

    def test_the_pull_request_still_counts_without_its_commit(self):
        set_aside = {
            "a reference": ("add", ISSUE, "--title", "It pointed south", "--reference"),
            "hidden": ("exclude",),
        }
        for sources in fixture.SOURCES:
            for name, command in set_aside.items():
                with self.subTest(name, sources=sources):
                    self.setUp()
                    self.track(*sources)
                    self.merge_pull(body="Fixes #7")
                    self.cli("sync")
                    self.cli(*command, self.merge_commit)
                    self.cli("sync")
                    self.assertEqual(self.credited_changes()[ISSUE], PULL)

    def test_a_reference_is_about_one_issue(self):
        self.merge_pull(body="Fixes #7\nFixes #8")
        self.cli("sync")
        self.cli("add", ISSUE, "--title", "It pointed south", "--reference", PULL)
        self.cli("sync")
        self.assert_not_the_fix()
        self.assertEqual(self.credited_changes()[OTHER_ISSUE], PULL)

    def test_another_change_still_counts(self):
        for command in (
            ("exclude", PULL),
            ("add", ISSUE, "--title", "It pointed south", "--reference", PULL),
        ):
            with self.subTest(command[0]):
                self.setUp()
                self.merge_pull(body="Fixes #7")
                self.cli("sync")
                self.cli(*command)
                self.github.reopen_issue(COMPASS, 7, by="friend", at="2026-01-11T12:00:00Z")
                sha = self.github.add_commit(COMPASS, "octo", "Fixes #7", at="2026-01-12T12:00:00Z")
                self.cli("sync")
                self.assertEqual(self.credited_changes()[ISSUE], f"{COMPASS}@{sha}")

    def test_a_reference_in_a_hidden_entry_needs_nothing_from_github(self):
        self.merge_pull(body="Fixes #7")
        self.cli("add", ISSUE, "--title", "It pointed south", "--reference", PULL)
        self.cli("sync")
        self.hide(ISSUE)
        self.github.set_public(COMPASS, False)
        self.cli("sync")

    def test_hiding_a_number_that_is_no_pull_request_changes_nothing(self):
        self.merge_pull(body="Fixes #7")
        self.cli("sync")
        before = self.log_without_candidates()
        self.hide(f"{COMPASS}!8")
        self.assertEqual(self.log_without_candidates(), before)

    def test_a_malformed_answer_about_a_hidden_pull_request_stops_the_sync(self):
        self.merge_pull(body="Fixes #7")
        self.hide(PULL)
        before, answer = self.outputs(), self.github.get
        pull = self.github.pulls[COMPASS, 9]
        without_commit = {name: pull[name] for name in pull.keys() - {"merge_commit_sha"}}
        wrong_answers = (
            [],
            without_commit,
            {**pull, "merge_commit_sha": "main"},
            {**pull, "html_url": f"https://github.com/{COMPASS}/pull/10"},
        )
        for wrong_answer in wrong_answers:

            def get(path):
                return (wrong_answer, False) if path.endswith("/pulls/9") else answer(path)

            with self.subTest(wrong_answer), patch.object(self.github, "get", get):
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), before)

    def test_a_hidden_pull_request_that_was_not_merged_stands_for_no_commit(self):
        """GitHub gives an open pull request the commit of a trial merge, and a closed one can have none."""
        self.merge_pull(body="Fixes #7")
        self.github.add_pull(COMPASS, 10, by="octo")
        for sha in (self.merge_commit.split("@")[1], None):
            with self.subTest(sha):
                self.github.pulls[COMPASS, 10].update(merged=False, merge_commit_sha=sha)
                self.change_settings(exclude=[f"{COMPASS}!10"])
                self.cli("sync")
                self.assertEqual(self.credited_changes()[ISSUE], PULL)

    def test_only_a_hidden_pull_request_whose_commit_may_count_is_read(self):
        """Here the only change that names an issue of octo/unrelated is a pull request, not a commit."""
        self.track("octo/unrelated")
        self.github.add_issue("octo/unrelated", 1, by="friend")
        self.github.merge_pull(
            "octo/unrelated", 2, by="octo", body="Fixes #1", message="Point north"
        )
        self.github.add_pull("octo/unrelated", 3, by="octo")
        self.hide("octo/unrelated!3")
        self.assertEqual(self.credited_changes(), {"octo/unrelated#1": "octo/unrelated!2"})
        self.assertNotIn("/repos/octo/unrelated/pulls/3", self.github.requested_paths)

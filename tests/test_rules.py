from itertools import combinations
import unittest

from fixlog.model import (
    CHANGE_STATES,
    STATES_COMPARED_WITH_DEFAULT_BRANCH,
    STATES_ON_DEFAULT_BRANCH,
    label_and_date,
)


class Rules(unittest.TestCase):
    def setUp(self):
        self.issue = "example/app#4"
        self.pr = "example/app!9"
        self.entry = {
            "issue": self.issue,
            "title": "Wrong total",
            "implementations": [{"ref": self.pr, "relation": "full"}],
        }
        self.state = {
            "repos": {"example/app": {"id": 23, "fork": False}},
            "items": {
                self.issue: {"own": True, "state": "closed", "date": "2026-01-01"},
                self.pr: {
                    "own": True,
                    "state": "merged-default",
                    "date": "2026-01-02",
                    "sha": "a" * 40,
                },
            },
        }

    def answer(self):
        return label_and_date(self.entry, self.state)[0]

    def test_other_authors_merge(self):
        self.state["items"][self.pr]["own"] = False
        self.assertEqual(self.answer(), "Reported")
        self.state["items"][self.pr]["own"] = True
        self.assertEqual(self.answer(), "Merged")

    def test_which_states_are_on_the_default_branch(self):
        # Which changes count as a fix is a separate choice, so a new rank must not move any of these.
        self.assertEqual(
            {state: meaning.on_default_branch for state, meaning in CHANGE_STATES.items()},
            {
                "merged-default": True,
                "default": True,
                "merged-not-contained": False,
                "other": False,
                "open": None,
                "closed-unmerged": None,
                "merged-other": None,
            },
        )
        self.assertEqual(STATES_ON_DEFAULT_BRANCH, {"merged-default", "default"})
        self.assertEqual(
            STATES_COMPARED_WITH_DEFAULT_BRANCH,
            {"merged-default", "default", "merged-not-contained", "other"},
        )

    def test_unrelated_merge(self):
        self.entry["implementations"][0]["relation"] = "reference"
        self.assertEqual(self.answer(), "Reported")

    def test_partial_and_fork(self):
        self.entry["implementations"][0]["relation"] = "partial"
        self.assertEqual(self.answer(), "Partial contribution")
        self.state["repos"]["example/app"]["fork"] = True
        self.assertEqual(self.answer(), "In fork")

    def label_of_linked(self, newer, older):
        """The label of an entry that links two changes, given as their repository, state and link."""
        self.entry["implementations"] = []
        for number, (repository, state, link) in enumerate((older, newer), start=20):
            change = f"{repository}!{number}"
            self.entry["implementations"].append({"ref": change, "relation": "full", **link})
            self.state["items"][change] = {
                "own": True,
                "state": state,
                "date": f"2026-01-{number}",
                "sha": f"{number}" * 20,
            }
        return self.answer()

    def test_of_several_changes_the_one_that_got_furthest_gives_the_label_however_old_it_is(self):
        self.state["repos"]["octo/fork"] = {"id": 24, "fork": True}
        self.state["repos"]["octo/tool"] = {"id": 25, "fork": False}
        changes = {  # From the change that got least far to the one that got furthest.
            "Reverted": ("example/app", "merged-default", {"reverted_by": self.pr}),
            "Closed without merge": ("example/app", "closed-unmerged", {}),
            "Proposed": ("example/app", "open", {}),
            "Historical merge only": ("example/app", "merged-not-contained", {}),
            "In fork": ("octo/fork", "merged-default", {}),
            "Partial contribution": ("example/app", "merged-default", {"relation": "partial"}),
            "Merged": ("example/app", "merged-default", {}),
        }
        for less, more in combinations(changes, 2):
            with self.subTest(less=less, more=more):
                self.assertEqual(
                    self.label_of_linked(newer=changes[less], older=changes[more]), more
                )
        # These got as far as the one with the label before them. Of the two, the newer change gives the label.
        equals = {
            "Historical merge only": (
                "Merged into another branch",
                ("example/app", "merged-other", {}),
            ),
            "In fork": ("In another repository", ("octo/tool", "merged-default", {})),
        }
        for label, (equal_label, change) in equals.items():
            with self.subTest(label=label, equal_label=equal_label):
                self.assertEqual(self.label_of_linked(newer=changes[label], older=change), label)
                self.assertEqual(
                    self.label_of_linked(newer=change, older=changes[label]), equal_label
                )

    def test_revert_is_not_another_authors_fix(self):
        rev = "example/app!14"
        self.entry["implementations"][0]["reverted_by"] = rev
        self.state["items"][rev] = {
            "own": False,
            "state": "merged-default",
            "date": "2026-02-02",
            "sha": "b" * 40,
        }
        self.assertEqual(self.answer(), "Reverted")
        self.state["items"][rev]["state"] = "closed-unmerged"
        self.assertEqual(self.answer(), "Merged")

    def test_a_commit_on_the_default_branch_can_revert_a_fix(self):
        revert = "example/app@" + "b" * 40
        self.entry["implementations"][0]["reverted_by"] = revert
        self.state["items"][revert] = {
            "own": False,
            "state": "default",
            "date": "2026-02-02",
            "sha": "b" * 40,
        }
        self.assertEqual(self.answer(), "Reverted")

    def test_the_date_is_that_of_the_latest_full_fix(self):
        commit = "example/app@" + "b" * 40
        self.entry["implementations"].append({"ref": commit, "relation": "full"})
        self.state["items"][commit] = {
            "own": True,
            "state": "default",
            "date": "2026-01-01",
            "sha": "b" * 40,
        }
        self.assertEqual(label_and_date(self.entry, self.state), ("Merged", "2026-01-02"))

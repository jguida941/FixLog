"""With "skip_if_all_commits_by_others" a fix that Fixlog found is left out if other accounts wrote every commit in it."""

import json
from unittest.mock import patch

from tests.test_closing_pull import COMPASS, MERGE_MESSAGE, FixesInCompass

ISSUE = f"{COMPASS}#4"
PULL = f"{COMPASS}!9"


class FixesByOthers(FixesInCompass):
    """octo opens the pull requests. The commits in them can be by helper, for example a coding agent."""

    def setUp(self):
        super().setUp()
        self.github.add_account("helper")
        self.config["skip_if_all_commits_by_others"] = True
        self.save()

    def change_settings(self, **settings):
        self.config.update(settings)
        self.save()

    def merge_commit(self, number=9):
        return f"{COMPASS}@{self.github.pulls[COMPASS, number]['merge_commit_sha']}"

    def assert_counted(self, *issues):
        self.cli("sync")
        self.assertEqual(sorted(self.credited_changes()), sorted(issues))
        self.cli("check")


class WhoWroteAFix(FixesByOthers):
    def test_a_pull_request_with_nothing_but_commits_by_others_is_left_out(self):
        for authors in (["helper"], ["helper", "friend"]):
            with self.subTest(authors=authors):
                self.merge_fix(commits_by=authors)
                self.assert_counted()

    def test_without_the_setting_it_counts_for_whoever_opened_it(self):
        self.merge_fix(commits_by=["helper"])
        for value in (False, None):
            self.change_settings(skip_if_all_commits_by_others=value)
            if value is None:
                del self.config["skip_if_all_commits_by_others"]
                self.save()
            with self.subTest(value=value):
                self.assert_counted(ISSUE)

    def test_one_commit_by_the_user_is_enough(self):
        self.merge_fix(commits_by=["helper", "octo", "friend"])
        self.assert_counted(ISSUE)

    def test_a_commit_without_a_known_account_can_be_the_users(self):
        self.merge_fix(commits_by=["helper", None])
        self.assert_counted(ISSUE)

    def test_the_merge_button_makes_no_difference(self):
        """GitHub names octo, who pressed the button, as the author of the merge commit."""
        for authors, counted in ((["helper"], ()), (["helper", "octo"], (ISSUE,))):
            with self.subTest(authors=authors):
                self.merge_fix(merged_by="octo", commits_by=authors, message=None)
                self.assert_counted(*counted)

    def test_a_squashed_commit_counts_for_whoever_wrote_the_commits_in_it(self):
        """GitHub names octo, who opened the pull request, as the author of the squashed commit."""
        for authors, counted in ((["helper"], ()), (["octo"], (ISSUE,))):
            with self.subTest(authors=authors):
                self.merge_fix(body="", message="The needle (#9)\n\nFixes #4", commits_by=authors)
                self.assertEqual(
                    self.github.commits[COMPASS, self.merge_commit().split("@")[1]]["author"],
                    self.github.accounts["octo"],
                )
                self.assert_counted(*counted)
                self.github.issues[COMPASS, 4].update(state="open", timeline=[])

    def test_hiding_only_the_pull_request_does_not_bring_the_fix_back(self):
        """Its merge commit is the same change, and says the same."""
        self.change_settings(exclude=[PULL])
        self.merge_fix(message=f"{MERGE_MESSAGE}\n\nFixes #4", commits_by=["helper"])
        self.assert_counted()

    def test_a_merge_commit_gets_the_same_answer_as_its_pull_request(self):
        """The merge brings in only what main didn't have yet. Here main has the commit by octo already."""
        message = f"{MERGE_MESSAGE}\n\nFixes #4"
        # Without the closing words in the pull request, its merge commit is the only change that names the issue.
        for body, counts_through_the_pull in (("Fixes #4", True), ("", False)):
            with self.subTest(body=body):
                self.setUp()
                self.merge_fix(message=message, body=body, merged_by="octo", commits_by=["helper"])
                self.github.commits_in_pulls[COMPASS, 9] = self.github.commits_by(
                    ["helper", "octo"], "a commit"
                )
                self.cli("sync")
                credited = PULL if counts_through_the_pull else self.merge_commit()
                self.assertEqual(self.credited_changes(), {ISSUE: credited})

    def test_a_pull_request_of_another_repository_decides_nothing(self):
        """A commit can also be in a pull request into a fork. That one's number means nothing in this repository."""
        self.merge_fix(message=f"{MERGE_MESSAGE}\n\nFixes #4", body="", merged_by="octo")
        path_of_pulls = f"/commits/{self.merge_commit().split('@')[1]}/pulls"
        answer = self.github.get
        by_helper = {
            **self.github.pulls[COMPASS, 9],
            "user": self.github.accounts["helper"],
            "html_url": "https://github.com/helper/compass/pull/77",
            "number": 77,
        }

        def get(path):
            found, has_next_page = answer(path)
            return (found + [by_helper] if path_of_pulls in path else found), has_next_page

        for value in (True, False):
            self.change_settings(skip_if_all_commits_by_others=value)
            with (
                self.subTest(skip_if_all_commits_by_others=value),
                patch.object(self.github, "get", side_effect=get),
            ):
                self.assert_counted(ISSUE)

    def test_a_merge_of_main_into_the_pull_request_is_no_work_of_the_user(self):
        self.merge_fix(commits_by=["helper", "octo"])
        self.github.commits_in_pulls[COMPASS, 9][1]["parents"].append({"sha": "1" * 40})
        self.assert_counted()

    def test_a_pull_request_with_no_commit_but_merges_stays(self):
        self.merge_fix(commits_by=["helper"])
        self.github.commits_in_pulls[COMPASS, 9][0]["parents"].append({"sha": "1" * 40})
        self.assert_counted(ISSUE)

    def test_a_pull_request_without_a_commit_stays(self):
        self.merge_fix()
        self.github.commits_in_pulls[COMPASS, 9] = []
        self.assert_counted(ISSUE)

    def test_a_commit_that_the_user_pushed_stays(self):
        self.github.add_commit(COMPASS, "octo", "Fixes #4")
        self.assert_counted(ISSUE)

    def test_a_merge_that_the_user_pushed_belongs_to_whoever_wrote_its_commits(self):
        for authors, counted in (
            (["helper"], ()),
            (["helper", "octo"], (ISSUE,)),
            (["helper", None], (ISSUE,)),
        ):
            with self.subTest(authors=authors):
                self.github.add_commit(
                    COMPASS,
                    "octo",
                    "Bring in the needle\n\nFixes #4",
                    is_merge=True,
                    merged_authors=authors,
                )
                self.assert_counted(*counted)
                self.github.issues[COMPASS, 4].update(state="open", timeline=[])

    def test_a_release_with_a_commit_by_the_user_counts_for_every_issue_it_closes(self):
        self.github.add_issue(COMPASS, 5, by="friend")
        self.merge_fix(body="Fixes #4\nFixes #5", commits_by=["helper", "helper", "octo"])
        self.assert_counted(ISSUE, f"{COMPASS}#5")


class LongLists(FixesByOthers):
    """GitHub answers with 100 at a time, and lists no more than 250 commits of a pull request or a merge."""

    def test_the_users_commit_can_be_on_a_later_page(self):
        for others in (99, 100, 200):
            with self.subTest(others=others):
                self.merge_fix(commits_by=["helper"] * others + ["octo"])
                self.assert_counted(ISSUE)

    def test_a_full_page_of_commits_by_others_is_left_out(self):
        for others in (100, 101, 249):
            with self.subTest(others=others):
                self.merge_fix(commits_by=["helper"] * others)
                self.assert_counted()

    def test_a_fix_stays_if_github_may_not_list_all_commits(self):
        for merged_by in (None, "octo"):
            with self.subTest(merged_by=merged_by):
                self.merge_fix(commits_by=["helper"] * 250, merged_by=merged_by)
                self.assert_counted(ISSUE)

    def test_one_long_list_among_several_is_enough_for_the_fix_to_stay(self):
        """One commit can have merged several pull requests, if one of them held the other."""
        self.merge_fix(message="Fixes #4", body="", commits_by=["helper"])
        sha = self.merge_commit().split("@")[1]
        self.github.add_pull(COMPASS, 8, by="octo")
        self.github.pulls[COMPASS, 8]["merge_commit_sha"] = sha
        self.github.commits_of_pulls[COMPASS, 8].add(sha)
        for others, counted in ((249, ()), (250, (ISSUE,))):
            with self.subTest(others=others):
                self.github.commits_in_pulls[COMPASS, 8] = self.github.commits_by(
                    ["helper"] * others, "a commit"
                )
                self.assert_counted(*counted)

    def test_a_pushed_merge_stays_if_github_may_not_list_all_its_commits(self):
        self.github.add_commit(
            COMPASS, "octo", "Fixes #4", is_merge=True, merged_authors=["helper"] * 250
        )
        self.assert_counted(ISSUE)

    def test_the_pull_request_of_a_merge_commit_can_be_on_a_later_page(self):
        """Every pull request that holds the commit is on that list, not only the one that it merged."""
        self.merge_fix(
            by="friend", body="", message=f"{MERGE_MESSAGE}\n\nFixes #4", merged_by="octo"
        )
        sha = self.merge_commit().split("@")[1]
        pull = self.github.pulls.pop((COMPASS, 9))
        for number in range(1000, 1100):
            self.github.add_pull(COMPASS, number, by="octo")
            self.github.commits_of_pulls[COMPASS, number].add(sha)
        self.github.pulls[COMPASS, 9] = pull
        for value in (True, False):
            self.change_settings(skip_if_all_commits_by_others=value)
            with self.subTest(skip_if_all_commits_by_others=value):
                self.assert_counted()


class WhatTheSettingLeavesAlone(FixesByOthers):
    def test_a_change_that_the_user_linked_still_counts(self):
        self.merge_fix(commits_by=["helper"])
        entry = {
            "issue": ISSUE,
            "title": "The needle pointed south",
            "implementations": [{"ref": PULL, "relation": "full"}],
        }
        self.change_settings(entries=[entry])
        self.cli("sync")
        self.assertIn(f"[PR #9](https://github.com/{COMPASS}/pull/9)", self.outputs()[1].decode())
        self.assertIn(f"{ISSUE} | The needle", self.cli("today", "--date", "2026-01-10"))

    def test_what_is_left_out_is_no_suggestion_but_review_all_still_lists_it(self):
        self.merge_fix(commits_by=["helper"])
        self.cli("sync")
        self.assertNotIn("suggestions", self.records())
        self.assertNotIn(PULL, self.cli("review"))
        self.assertIn(PULL, self.cli("review", "--all"))

    def test_turning_it_on_takes_out_a_fix_that_counted_and_says_so(self):
        self.merge_fix(commits_by=["helper"])
        self.change_settings(skip_if_all_commits_by_others=False)
        self.assert_counted(ISSUE)
        self.change_settings(skip_if_all_commits_by_others=True)
        self.assertIn(f"No longer counted: https://github.com/{COMPASS}/issues/4", self.cli("sync"))
        self.assertEqual(self.credited_changes(), {})
        self.change_settings(skip_if_all_commits_by_others=False)
        self.assertIn(f"Added: https://github.com/{COMPASS}/issues/4", self.cli("sync"))

    def test_it_changes_nothing_about_the_fixes_that_stay(self):
        self.merge_fix(commits_by=["helper", "octo"])
        self.change_settings(skip_if_all_commits_by_others=False)
        self.cli("sync")
        before = self.outputs()
        self.change_settings(skip_if_all_commits_by_others=True)
        self.cli("sync")
        self.assertEqual(self.outputs(), before)

    def test_without_it_github_is_not_asked_who_wrote_the_commits(self):
        self.merge_fix(commits_by=["helper"])
        self.change_settings(skip_if_all_commits_by_others=False)
        self.cli("sync")
        self.assertFalse(
            [path for path in self.github.requested_paths if "/pulls/9/commits" in path]
        )

    def test_a_value_other_than_true_or_false_is_refused(self):
        for value in ("true", 1, None, [], "helper"):
            with self.subTest(value=value):
                self.change_settings(skip_if_all_commits_by_others=value)
                self.assertIn(
                    'The "skip_if_all_commits_by_others" must be true or false.',
                    self.cli("sync", rc=2),
                )


class DamagedAnswers(FixesByOthers):
    def test_a_malformed_list_of_commits_stops_the_sync_and_keeps_the_saved_fix(self):
        self.merge_fix(commits_by=["octo"])
        self.assert_counted(ISSUE)
        before = self.outputs()
        answer = self.github.get
        by_helper = self.github.commits_by(["helper"], "a commit")[0]
        last_page, page_with_more_after_it = ([by_helper], False), ([by_helper], True)
        for first_page, later_page in (
            ((None, False), last_page),
            (({}, False), last_page),
            (("x", False), last_page),
            (([None], False), last_page),
            (([{}], False), last_page),
            (([{**by_helper, "parents": None}], False), last_page),
            (([{**by_helper, "author": {"id": "9"}}], False), last_page),
            (([{"sha": by_helper["sha"], "parents": by_helper["parents"]}], False), last_page),
            (([by_helper] * 101, False), last_page),
            (([], True), last_page),
            (page_with_more_after_it, ([], False)),
            (page_with_more_after_it, page_with_more_after_it),
        ):

            def get(path):
                if "/pulls/9/commits" in path:
                    return first_page if "page=1" in path.split("&") else later_page
                return answer(path)

            with (
                self.subTest(first_page=first_page, later_page=later_page),
                patch.object(self.github, "get", side_effect=get),
            ):
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), before)

    def test_a_malformed_pull_request_in_the_list_for_a_commit_stops_the_sync(self):
        sha = self.github.add_commit(COMPASS, "octo", "Merge\n\nFixes #4", is_merge=True)
        self.assert_counted(ISSUE)
        before = self.outputs()
        self.github.add_pull(COMPASS, 9, by="friend")
        pull = json.loads(json.dumps(self.github.pulls[COMPASS, 9]))
        answer = self.github.get
        for damaged in (
            *({"merge_commit_sha": text} for text in ("", "x", sha.upper(), sha[:39], sha + "0")),
            *({"merge_commit_sha": sha, "number": number} for number in (None, "9", True, 7)),
            *({"merge_commit_sha": sha, "html_url": url} for url in (None, 9, "", "x")),
        ):

            def get(path):
                pulls = [{**pull, **damaged}]
                return (pulls, False) if f"/commits/{sha}/pulls" in path else answer(path)

            for value in (True, False):
                self.change_settings(skip_if_all_commits_by_others=value)
                with (
                    self.subTest(damaged=damaged, value=value),
                    patch.object(self.github, "get", side_effect=get),
                ):
                    self.cli("sync", rc=2)
                    self.assertEqual(self.outputs(), before)

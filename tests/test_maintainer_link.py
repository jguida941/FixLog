"""Check maintainer-reported links against the actual CLI with typed GitHub responses."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import test_cli as fixture
from tests.test_cli import BASE, REPO, SHA
from tests.test_closing import TimelineAPI

ISSUE, PR = REPO + "#4", REPO + "!9"
MERGE = BASE + "/commit/" + SHA
ISSUE_PATH = f"/repos/{REPO}/issues/4"
API_REPO = "https://api.github.com/repos/" + REPO
CLOCK = "2026-01-01T12:05:"


class MaintainerAPI(TimelineAPI):
    def __init__(self):
        super().__init__()
        self.repo["default_branch"] = "primary"
        self.owner = {"login": "octo", "id": self.uid, "type": "User"}
        self.issues[4].update(labels=[], closed_at=CLOCK + "10Z", state_reason="completed")
        self.pulls[9].update(merged_at=CLOCK + "00Z", body="Refs #4.")
        self.pulls[9]["base"]["ref"] = "primary"
        self.events = [
            {
                "event": "cross-referenced",
                "source": {
                    "type": "issue",
                    "issue": {
                        "number": 9,
                        "html_url": BASE + "/pull/9",
                        "repository": {"id": self.repo["id"]},
                        "pull_request": {"html_url": BASE + "/pull/9"},
                    },
                },
            },
            {"event": "referenced", "commit_id": SHA, "commit_url": API_REPO + "/commits/" + SHA},
            self.receipt(),
            self.event(sha=None, when=CLOCK + "11Z"),
        ]
        self.events[-1]["actor"] = self.owner

    def receipt(self, *, heading=True, key=95):
        branch = chr(96) + "primary" + chr(96)
        prose = (
            "### Published result\n\n"
            f"Verified on {branch} at [{SHA[:7]}]({MERGE}) after [PR #9]({BASE}/pull/9)."
            if heading
            else f"Verified on {branch} at {SHA[:7]} after #9.\n\n[Merge]({MERGE})"
        )
        return {
            "event": "commented",
            "id": key,
            "user": self.owner,
            "author_association": "OWNER",
            "created_at": CLOCK + "08Z",
            "updated_at": CLOCK + "08Z",
            "issue_url": API_REPO + "/issues/4",
            "html_url": f"{BASE}/issues/4#issuecomment-{key}",
            "body": prose + "\n\nDO-NOT-EXPORT: observed sample.",
        }

    def get(self, path):
        if path == f"/repos/{REPO}/commits/primary":
            path = f"/repos/{REPO}/commits/main"
        return super().get(path)


class MaintainerLinks(unittest.TestCase):
    save = fixture.Run.save
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = MaintainerAPI()
        self.config = {
            "version": 1,
            "user": "octo",
            "repositories": [REPO],
            "entries": [],
            "exclude": [],
        }
        self.save()
        patched = patch("fixlog.cli.GitHub", return_value=self.api)
        patched.start()
        self.addCleanup(patched.stop)

    def observe(self):
        self.cli("sync")
        return json.loads(self.outputs()[0])

    def assert_report(self, snapshot, expected=95):
        self.assertEqual(
            snapshot["auto"][ISSUE],
            {"ref": PR, "revision": SHA, "event_id": 88, "comment_id": expected},
        )
        self.assertIn(b"the profile owner's closing comment names this change", self.outputs()[1])
        self.assertIn(f"{BASE}/issues/4#issuecomment-{expected}".encode(), self.outputs()[1])

    def test_the_issues_own_title_is_shown_when_the_setting_asks_for_it(self):
        self.api.issues[4]["title"] = "The needle points south"
        self.config["issue_titles"] = True
        self.save()
        self.assertEqual(
            self.observe()["auto"][ISSUE].pop("title", None), "The needle points south"
        )
        self.assertIn(b"[The needle points south]", self.outputs()[1])

    def test_the_comment_counts_without_a_token_also_for_a_bug_that_the_pull_request_fixes(self):
        self.api.issues[4]["labels"] = [{"name": "bug"}]
        self.api.pulls[9]["body"] = "Fixes #4"
        self.assertFalse(self.api.has_token())
        for _ in ("first sync", "next sync"):
            self.assertNotIn("FIXLOG_GITHUB_TOKEN", self.cli("sync"))
            self.assert_report(json.loads(self.outputs()[0]))

    def test_it_comes_back_after_it_was_hidden_also_if_since_moved_past_it(self):
        self.observe()
        self.config["since"] = "2026-02-01"
        self.save()
        self.assert_report(self.observe())
        self.cli("exclude", ISSUE)
        self.assertNotIn("auto", self.observe())
        self.cli("exclude", ISSUE, "--undo")
        self.assert_report(self.observe())

    def test_it_can_be_left_out_like_any_fix_if_others_wrote_every_commit(self):
        self.config["skip_if_all_commits_by_others"] = True
        self.save()
        answer = self.api.get
        for author, counts in (({**self.api.owner, "id": 77}, False), (self.api.owner, True)):
            commits = [{"sha": "c" * 40, "author": author, "parents": [{"sha": "d" * 40}]}]

            def get(path):
                return (commits, False) if "/pulls/9/commits" in path else answer(path)

            with self.subTest(author=author), patch.object(self.api, "get", side_effect=get):
                self.assertEqual(ISSUE in self.observe().get("auto", {}), counts)

    def test_the_comment_does_not_count_if_github_names_another_pull_request(self):
        self.api.events[-1]["node_id"] = "CE_88"
        issue, pull = {"url": f"{BASE}/issues/4"}, {"__typename": "PullRequest"}
        self.observe()
        before = self.outputs()
        with patch.object(self.api, "has_token", return_value=True):
            for closer, counts in (
                (None, True),
                ({**pull, "url": f"{BASE}/pull/9"}, True),
                ({**pull, "url": f"{BASE}/pull/10"}, False),
            ):
                answer = {"node": {"closable": issue, "closer": closer}}
                with (
                    self.subTest(closer=closer),
                    patch.object(self.api, "graphql", create=True, return_value=answer),
                ):
                    snapshot = self.observe()
                    if counts:
                        self.assert_report(snapshot)
                        self.assertEqual(self.outputs(), before)
                    else:
                        self.assert_only_suggestion(snapshot)
            with patch.object(self.api, "graphql", create=True, return_value={"node": None}):
                self.cli("sync", rc=2)

    def test_a_pull_request_that_only_the_comment_named_stops_counting_with_the_comment(self):
        """Its text doesn't say that it closes the issue, so GitHub's own record of the closing doesn't count it."""
        self.api.issues[4]["labels"] = [{"name": "bug"}]
        self.api.events[-1]["node_id"] = "CE_88"
        issue = {"url": f"{BASE}/issues/4"}
        closer = {"__typename": "PullRequest", "url": f"{BASE}/pull/9"}
        answer = {"node": {"closable": issue, "closer": closer}}
        for has_token in (True, False):
            with (
                self.subTest(has_token=has_token),
                patch.object(self.api, "has_token", return_value=has_token),
                patch.object(self.api, "graphql", create=True, return_value=answer),
            ):
                self.api.events[2] = self.api.receipt()
                self.assert_report(self.observe())
                self.api.events[2]["body"] = "Thanks for the report."
                self.assertNotIn("FIXLOG_GITHUB_TOKEN", self.cli("sync"))
                self.assert_only_suggestion(json.loads(self.outputs()[0]))

    def test_an_issue_with_a_label_of_any_spelling_is_not_unlabeled(self):
        # The emoji holds an invisible joining character, which Fixlog refuses in text that a user types.
        # GitHub's API description allows a label to be its name alone.
        for label in ({"name": "devex"}, {"name": "\U0001f469\u200d\U0001f4bb devex"}, "devex"):
            with self.subTest(label=label):
                self.api.issues[4]["labels"] = [label]
                self.assert_only_suggestion(self.observe())

    def test_malformed_labels_stop_the_sync_and_keep_the_saved_credit(self):
        self.assert_report(self.observe())
        saved = self.outputs()
        for issue_fields in (
            {},
            {"labels": None},
            {"labels": {}},
            {"labels": ""},
            {"labels": [{}]},
            {"labels": [None]},
            {"labels": [""]},
            {"labels": [{"name": ""}]},
        ):
            with self.subTest(issue_fields=issue_fields):
                self.api.issues[4].pop("labels", None)
                self.api.issues[4].update(issue_fields)
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), saved)

    def test_a_malformed_event_field_stops_the_sync_and_keeps_the_saved_credit(self):
        self.assert_report(self.observe())
        saved = self.outputs()
        mention, reference, comment, close = self.api.events
        pull_request = mention["source"]["issue"]
        comment["user"] = dict(
            comment["user"]
        )  # The close names the same account in an answer of its own.
        missing = object()
        for event_part, field, extra_malformed in (
            (mention, "source", (None, missing)),
            (mention["source"], "issue", ()),
            (pull_request, "html_url", (None, missing)),
            (pull_request, "pull_request", ()),
            (pull_request["pull_request"], "html_url", (missing,)),
            (pull_request, "repository", ()),
            (pull_request["repository"], "id", (None, missing, "7")),
            (reference, "commit_id", (missing,)),
            (reference, "commit_url", (missing,)),
            (comment, "id", (None, missing, "95")),
            (comment, "user", (missing, {})),
            (comment["user"], "id", (None, missing)),
            (comment["user"], "type", (None, missing)),
            (comment, "author_association", (None, missing)),
            (comment, "html_url", (None, missing)),
            (comment, "issue_url", (None, missing)),
            (comment, "body", ()),
            (close, "commit_id", (missing,)),
            (close, "commit_url", (missing,)),
            (close, "actor", (missing, {}, {"id": None})),
        ):
            for value in (False, 5.5, [], [event_part[field]], *extra_malformed):
                with (
                    self.subTest(event=event_part.get("event"), field=field, value=value),
                    patch.dict(event_part, {field: value}),
                ):
                    if value is missing:
                        del event_part[field]
                    self.assertIn("Malformed", self.cli("sync", rc=2))
                    self.assertEqual(self.outputs(), saved)
        self.assert_report(self.observe())

    def test_what_github_may_leave_out_of_an_event_ends_the_credit_without_stopping_the_sync(self):
        mention, reference, comment, close = self.api.events
        pull_request = mention["source"]["issue"]
        for event_part, field, may_be_missing in (
            (mention["source"], "issue", True),
            (pull_request, "pull_request", True),
            (pull_request["pull_request"], "html_url", False),
            (pull_request, "repository", True),
            (reference, "commit_id", False),
            (reference, "commit_url", False),
            (comment, "user", False),
            (comment, "body", True),
            (close, "actor", False),
        ):
            for left_out in ("null", "missing") if may_be_missing else ("null",):
                with self.subTest(event=event_part.get("event"), field=field, left_out=left_out):
                    self.assert_report(self.observe())
                    with patch.dict(event_part, {field: None}):
                        if left_out == "missing":
                            del event_part[field]
                        self.assertNotIn(ISSUE, self.observe().get("auto", {}))

    def assert_only_suggestion(self, snapshot):
        self.assertNotIn(ISSUE, snapshot.get("auto", {}))
        self.assertIn({"issue": ISSUE, "ref": PR}, snapshot["suggestions"])
        self.assertNotIn(
            b"the profile owner's closing comment names this change", self.outputs()[1]
        )

    def test_two_exact_receipt_forms_and_unlabeled_issue(self):
        for heading in (True, False):
            with self.subTest(heading=heading):
                self.api.events[2] = self.api.receipt(heading=heading)
                state = self.observe()
                self.assert_report(state)
                self.assertFalse(state["items"][ISSUE]["own"])
                self.assertNotIn("verified", state)
                raw, readme = self.outputs()
                self.assertNotIn(b"DO-NOT-EXPORT", raw + readme)
                self.assertNotIn(b"GitHub closing event", readme)
                self.assertNotIn(b"Verification attested", readme)
                self.assertNotIn(b"1 bug record", readme)
                self.assertIn(b"| Date | Project | Problem | Fix | Test |", readme)
                self.assertNotIn(b"| Bug | Fix |", readme)
                self.assertIn("maintainer-linked", self.cli("today", "--date", CLOCK[:10]))
                self.cli("check")
        self.assertEqual(self.api.calls.count(ISSUE_PATH + "/timeline?per_page=100&page=1"), 2)
        self.assertEqual(self.api.calls.count(f"/repos/{REPO}/pulls/9"), 2)

    def test_a_reference_beside_the_owners_report_keeps_the_count(self):
        self.api.pulls[11] = dict(self.api.pulls[9], number=11, html_url=BASE + "/pull/11")
        self.assert_report(self.observe())
        self.cli("add", ISSUE, "--title", "Real bug", "--reference", REPO + "!11")
        snapshot = self.observe()
        self.assert_report(snapshot)
        self.assertEqual(snapshot["counted"], [ISSUE])

    def test_same_headline_and_columns_for_automatic_or_hand_linked_credit(self):
        self.observe()
        head = self.outputs()[1].splitlines()
        self.cli("add", ISSUE, "--title", "Reviewed issue", "--full", PR)
        self.cli("sync")
        manual = self.outputs()[1].splitlines()
        self.assertEqual(
            next(x for x in head if b"recorded fix" in x),
            next(x for x in manual if b"recorded fix" in x),
        )
        for lines in (head, manual):
            self.assertIn(b"| Date | Project | Problem | Fix | Test |", lines)
        self.assertIn(b"linked by hand", self.outputs()[1])

    def test_typed_links_without_the_current_receipt_are_discovery_only(self):
        self.api.events.pop(2)
        self.assert_only_suggestion(self.observe())

    def test_no_credit_for_wrong_repo_or_wrong_typed_merge(self):
        before = deepcopy(self.api.events)
        changes = (
            (
                0,
                {
                    "source": {
                        "type": "issue",
                        "issue": dict(before[0]["source"]["issue"], repository={"id": 999}),
                    }
                },
            ),
            (1, {"commit_id": "c" * 40}),
            (1, {"commit_url": "https://api.github.com/repos/stranger/project/commits/" + SHA}),
            (2, {"issue_url": API_REPO + "/issues/5"}),
            (2, {"html_url": BASE + "/issues/5#issuecomment-95"}),
            (3, {"commit_id": "c" * 40, "commit_url": API_REPO + "/commits/" + "c" * 40}),
        )
        for index, fields in changes:
            with self.subTest(index=index, fields=fields):
                self.api.events = deepcopy(before)
                self.api.events[index].update(fields)
                self.assert_only_suggestion(self.observe())

    def test_account_and_role_are_distinct_requirements(self):
        original = deepcopy(self.api.events)
        for index, value in (
            (2, {"user": dict(self.api.owner, id=8)}),
            (2, {"author_association": "MEMBER"}),
            (3, {"actor": dict(self.api.owner, id=8)}),
        ):
            with self.subTest(index=index, value=value):
                self.api.events = deepcopy(original)
                self.api.events[index].update(value)
                self.assert_only_suggestion(self.observe())

    def test_partial_even_if_closed_and_heading_future_or_quote_are_not_links(self):
        good = self.api.events[2]["body"]
        original_pr = self.api.pulls[9]["body"]
        for pr_body, receipt in (
            ("Refs #4. Partial coverage of #4.", good),
            (original_pr, good + "\nPartial coverage."),
            (original_pr, good.replace("Verified on", "Will verify on")),
            (original_pr, "> " + good.replace("\n\n", "\n> ").replace("\n\n", "\n> ")),
            (original_pr, good.replace("after [PR #9]", "after [PR #10]")),
            (original_pr, good.replace(MERGE, BASE + "/commit/" + "c" * 40)),
            (original_pr, good.replace(f"[{SHA[:7]}]", "[ccccccc]")),
        ):
            with self.subTest(receipt=receipt, pr_body=pr_body):
                self.api.events[2]["body"], self.api.pulls[9]["body"] = receipt, pr_body
                self.assert_only_suggestion(self.observe())
        self.api.events[2]["body"], self.api.pulls[9]["body"] = good, original_pr
        self.api.pulls[9]["title"] = "Partly fixes #4"
        self.assert_only_suggestion(self.observe())

    def test_a_pull_request_that_calls_its_fix_partial_doesnt_count_however_it_names_the_issue(
        self,
    ):
        link = f"https://github.com/{REPO}/issues/4"
        for text, is_partial in (
            ("Partly fixes #4.", True),
            (f"Partly fixes {REPO}#4.", True),
            (f"Partly fixes {REPO.upper()}#4.", True),
            (f"Partly fixes {link}.", True),
            (f"Partly fixes {link}#issuecomment-95", True),
            (f"Partially  resolves:  {link}", True),
            (f"This partly closed {REPO}#4", True),
            (f"Partial  coverage  of  {REPO}#4", True),
            (f"Partial fix for {link}", True),
            (f"Partly fixes #44, {REPO}#44 and {link}4", False),
            (f"Partly fixes #44. Partly fixes {REPO}#44. Partly fixes {link}4", False),
            ("Partly fixes friend/project#4", False),
            ("Partly fixes https://github.com/friend/project/issues/4", False),
            (f"Partly fixes friend/{REPO}#4", False),
            (f"It fixes a part of the docs. {REPO}#4", False),
        ):
            for field in ("title", "body"):
                original = dict(self.api.pulls[9], body="Refs #4.")
                with self.subTest(text=text, field=field):
                    self.api.pulls[9] = {**original, field: f"{text}\n\nRefs #4."}
                    snapshot = self.observe()
                    if is_partial:
                        self.assert_only_suggestion(snapshot)
                    else:
                        self.assert_report(snapshot)
                self.api.pulls[9] = original

    def test_current_receipt_edit_allowed_but_not_created_retroactively(self):
        self.api.events[2].update(created_at="2026-01-01T12:04:00Z", updated_at=CLOCK + "09Z")
        self.assert_report(self.observe())
        self.api.events[2]["updated_at"] = CLOCK + "12Z"
        self.assert_only_suggestion(self.observe())

    def test_receipt_cannot_cross_another_reopen_and_close_even_if_both_reads_are_closed(self):
        self.assert_report(self.observe())
        reopen = self.api.event(key=89, sha=None, when=CLOCK + "15Z", kind="reopened")
        closed = self.api.event(key=90, sha=None, when=CLOCK + "25Z")
        closed["actor"] = self.api.owner
        self.api.events.extend([reopen, closed])
        self.api.issues[4]["closed_at"] = CLOCK + "25Z"
        self.assert_only_suggestion(self.observe())
        self.api.events[2].update(created_at=CLOCK + "20Z", updated_at=CLOCK + "20Z")
        self.api.issues[4]["closed_at"] = (
            CLOCK + "10Z"
        )  # Lagged issue still claims the older closure.
        self.assert_only_suggestion(self.observe())

    def test_after_a_reopening_only_a_comment_written_since_counts(self):
        reopen = self.api.event(key=89, sha=None, when=CLOCK + "15Z", kind="reopened")
        closed = self.api.event(key=88, sha=None, when=CLOCK + "25Z")
        closed["actor"] = self.api.owner
        self.api.events[-1]["id"] = 87
        self.api.events.extend([reopen, closed])
        self.api.issues[4]["closed_at"] = CLOCK + "25Z"
        self.assert_only_suggestion(self.observe())
        report = self.api.events[2]
        for second in ("15Z", "20Z", "25Z", "30Z"):
            with self.subTest(earlier_report_edited_at=second):
                report["updated_at"] = CLOCK + second
                self.assert_only_suggestion(self.observe())
        report["updated_at"] = CLOCK + "08Z"
        new_report = self.api.receipt(key=96)
        self.api.events.append(new_report)
        for second, counts in (("15Z", False), ("16Z", True), ("25Z", True), ("26Z", False)):
            with self.subTest(new_report_written_at=second):
                new_report.update(created_at=CLOCK + second, updated_at=CLOCK + second)
                if counts:
                    self.assert_report(self.observe(), expected=96)
                else:
                    self.assert_only_suggestion(self.observe())
        new_report.update(created_at=CLOCK + "20Z", updated_at=CLOCK + "20Z")
        report.update(body="It still fails for me.", updated_at=CLOCK + "22Z")
        self.assert_only_suggestion(self.observe())

    def test_an_edit_after_the_close_hides_no_comment_that_was_there(self):
        self.assert_report(self.observe())
        note = self.api.receipt(key=96)
        self.api.events.append(note)
        for body in ("Still fails", "Thanks", self.api.events[2]["body"]):
            note.update(body=body, created_at=CLOCK + "09Z")
            for second in ("08Z", "09Z", "12Z"):  # An edit from before the comment makes no sense.
                with self.subTest(body=body, updated_at=second):
                    note["updated_at"] = CLOCK + second
                    if body == self.api.events[2]["body"] and second == "09Z":
                        self.assert_report(self.observe(), expected=96)
                    else:
                        self.assert_only_suggestion(self.observe())
        for created_at in ("07Z", "11Z"):
            with self.subTest(created_at=created_at):
                note.update(
                    body="Still fails", created_at=CLOCK + created_at, updated_at=CLOCK + "12Z"
                )
                self.assert_report(self.observe())

    def test_repeated_receipts_for_one_pair_collapse_but_distinct_pairs_do_not(self):
        repeated = self.api.receipt(key=96)
        repeated.update(created_at=CLOCK + "09Z", updated_at=CLOCK + "09Z")
        self.api.events.append(repeated)
        self.assert_report(self.observe(), expected=96)
        revision = self.api.tip
        self.api.pulls[10] = dict(
            self.api.pulls[9], number=10, html_url=BASE + "/pull/10", merge_commit_sha=revision
        )
        other = deepcopy(self.api.events[0])
        source = other["source"]["issue"]
        source.update(
            number=10, html_url=BASE + "/pull/10", pull_request={"html_url": BASE + "/pull/10"}
        )
        self.api.events.append(other)
        self.api.events.append(
            {
                "event": "referenced",
                "commit_id": revision,
                "commit_url": API_REPO + "/commits/" + revision,
            }
        )
        repeated["body"] = repeated["body"].replace(SHA, revision).replace(SHA[:7], revision[:7])
        repeated["body"] = (
            repeated["body"].replace("PR #9", "PR #10").replace("/pull/9", "/pull/10")
        )
        snapshot = self.observe()
        self.assert_only_suggestion(snapshot)
        self.assertIn({"issue": ISSUE, "ref": REPO + "!10"}, snapshot["suggestions"])

    def test_an_ordinary_comment_at_or_after_the_statement_keeps_the_issue_in_review(self):
        self.assert_report(self.observe())
        note = self.api.receipt(key=96)
        note["body"] = "This closing note does not identify a single implementation."
        self.api.events.append(note)
        for second in ("08Z", "09Z"):
            with self.subTest(second=second):
                note.update(created_at=CLOCK + second, updated_at=CLOCK + second)
                self.assert_only_suggestion(self.observe())

    def test_cached_admission_rechecks_ancestry_even_without_rediscovery_and_interruptions_preserve_bytes(
        self,
    ):
        self.assert_report(self.observe())
        before = self.outputs()
        self.api.pulls[9]["body"] = "No new discovery hint."
        self.api.timeline_next = True
        self.cli("sync", rc=2)
        self.assertEqual(before, self.outputs())
        self.api.timeline_next = False
        self.assert_report(self.observe())
        self.api.compare.update(status="diverged", merge_base_commit={"sha": "c" * 40})
        self.assert_only_suggestion(self.observe())

    def test_no_bug_labels_means_no_automatic_fix_already_before_a_sync(self):
        self.assert_report(self.observe())
        self.assertIn(b"PR #9", self.outputs()[1])
        self.config["bug_labels"] = []
        self.save()
        self.cli("build")
        self.assertNotIn(b"PR #9", self.outputs()[1])

    def test_json_curation_and_automatic_off(self):
        self.assert_report(self.observe())
        self.cli("add", ISSUE, "--title", "Chosen title")
        self.cli("build")
        self.assertIn(b"Chosen title", self.outputs()[1])
        self.assert_report(self.observe())
        self.cli("add", ISSUE, "--partial", PR)
        state = self.observe()
        self.assertNotIn(ISSUE, state.get("auto", {}))
        self.assertIn(b"Partial contribution", self.outputs()[1])
        self.config["bug_labels"] = []
        self.save()
        self.assert_only_suggestion(self.observe())

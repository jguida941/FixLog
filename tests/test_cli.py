"""Exercise the public CLI with typed responses from a synthetic GitHub repository."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from email.message import Message
import io
from http.client import IncompleteRead
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from fixlog.cli import main
from fixlog.github import GitHub, collect, search
from fixlog.model import NotPublicOnGitHub, Problem
from fixlog.render import MARK, MARK_BEFORE_RENAME

REPO = "octo/project"
BASE = "https://github.com/" + REPO
SHA = "a" * 40
DATE = "2026-01-01T12:00:00Z"


def issue(n, user="octo", state="closed"):
    return {
        "number": n,
        "user": {"login": user, "id": 7 if user == "octo" else 8},
        "state": state,
        "html_url": f"{BASE}/issues/{n}",
        "created_at": DATE,
        "closed_at": DATE if state == "closed" else None,
        "title": "Do not publish uncurated text",
        "body": "do-not-print-this-body",
        "assignees": [{"login": "octo"}],
        "labels": [],
    }


def pr(n=9, user="octo"):
    return {
        "number": n,
        "user": {"login": user, "id": 7 if user == "octo" else 8},
        "state": "closed",
        "merged": True,
        "merged_at": DATE,
        "merge_commit_sha": SHA,
        "base": {"ref": "main", "repo": {"id": 23, "full_name": REPO}},
        "html_url": f"{BASE}/pull/{n}",
        "created_at": DATE,
        "closed_at": DATE,
    }


class API:
    def __init__(self):
        self.repo = {
            "id": 23,
            "full_name": REPO,
            "default_branch": "main",
            "fork": False,
            "visibility": "public",
            "private": False,
        }
        self.issues = {4: issue(4), 5: issue(5), 6: issue(6, "other")}
        self.pulls = {9: pr(), 10: pr(10, "other")}
        self.responses = {}
        self.calls = []
        self.compare = {
            "status": "ahead",
            "base_commit": {"sha": SHA},
            "merge_base_commit": {"sha": SHA},
        }
        self.tip = "b" * 40
        self.repo_end = None
        self.uid = 7
        self.commit_author = {"login": "octo", "id": 7}

    def has_token(self):
        return False

    def get(self, path):
        self.calls.append(path)
        if path == "/users/octo":
            return {"login": "octo", "id": self.uid, "type": "User"}, False
        base = "/repos/" + REPO
        if path == base:
            n = self.calls.count(path)
            return deepcopy((self.repo_end if n > 1 else None) or self.repo), False
        if path.startswith("/search/"):
            q = parse_qs(urlsplit(path).query)
            qualifier = q["q"][0]
            k = "!" if "is:pr" in qualifier else ("#" if "is:issue" in qualifier else "@")
            page = int(q["page"][0])
            if (k, page) in self.responses:
                answer = self.responses[k, page]
                if isinstance(answer, Exception):
                    raise answer
                return deepcopy(answer)
            if k == "!":
                items = [
                    {**row, "pull_request": {}}
                    for row in self.pulls.values()
                    if row["user"]["login"] == "octo"
                ]
            elif k == "#":
                items = [r for r in self.issues.values() if r["user"]["login"] == "octo"]
            else:
                items = [
                    {
                        "sha": SHA,
                        "author": self.commit_author,
                        "repository": {"full_name": REPO},
                        "html_url": BASE + "/commit/" + SHA,
                    }
                ]
            return {
                "total_count": len(items),
                "incomplete_results": False,
                "items": deepcopy(items),
            }, False
        if path.startswith(base + "/issues/"):
            number = int(path.rsplit("/", 1)[1])
            if number not in self.issues:
                raise NotPublicOnGitHub(f"HTTP 404 for {REPO}/issues/{number}.")
            return deepcopy(self.issues[number]), False
        if path.startswith(base + "/pulls/"):
            return deepcopy(self.pulls[int(path.rsplit("/", 1)[1])]), False
        if path in (base + "/commits/main", base + "/commits/trunk"):
            return {"sha": self.tip}, False
        if path == base + "/commits/" + SHA:
            return {
                "author": deepcopy(self.commit_author),
                "html_url": BASE + "/commit/" + SHA,
                "sha": SHA,
                "commit": {"committer": {"date": DATE}, "author": {"name": "never-publish-this"}},
                "parents": [{"sha": "0" * 40}],
            }, False
        if path.startswith(base + "/compare/"):
            return deepcopy(self.compare), False
        raise AssertionError(path)


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.api = API()
        self.entry = {
            "issue": REPO + "#4",
            "title": "Manual title",
            "description": "Curated description.",
            "featured": True,
            "implementations": [{"ref": REPO + "!9", "relation": "full"}],
        }
        self.config = {
            "version": 1,
            "user": "octo",
            "repositories": [REPO],
            "entries": [self.entry],
            "exclude": [],
        }
        self.save()
        self.patch = patch("fixlog.cli.GitHub", return_value=self.api)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def save(self):
        (self.root / "fixlog.json").write_text(json.dumps(self.config))

    def cli(self, *args, rc=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--root", str(self.root), *args])
        self.assertEqual(code, rc, err.getvalue())
        return out.getvalue() + err.getvalue()

    def outputs(self):
        return tuple((self.root / p).read_bytes() for p in ("data/records.json", "README.md"))

    def test_null_records_are_not_a_first_run(self):
        self.assertIn("No records yet", self.cli("check", rc=2))
        self.cli("sync")
        records, readme = self.outputs()
        path = self.root / "data/records.json"

        inputs = (
            b"null",
            b"null\n",
            b" \t\r\nnull \r\n",
            "null".encode("utf-8-sig"),
            "null".encode("utf-16"),
            "null".encode("utf-16-le"),
            "null".encode("utf-16-be"),
            "null".encode("utf-32"),
            "null".encode("utf-32-le"),
            "null".encode("utf-32-be"),
        )
        for payload in inputs:
            for args in (("check",), ("sync",), ("sync", "--changes-only")):
                with self.subTest(payload=payload, args=args):
                    self.api.calls.clear()
                    path.write_bytes(payload)
                    with patch("fixlog.cli.writer_lock") as lock:
                        self.assertIn("data/records.json", self.cli(*args, rc=2))
                    lock.assert_not_called()
                    self.assertEqual(self.api.calls, [])
                    self.assertEqual(self.outputs(), (payload, readme))

        path.write_bytes(records)
        self.cli("sync")
        self.cli("check")
        self.assertEqual(self.outputs(), (records, readme))

    def test_roundtrip_and_curation(self):
        authored = (self.root / "fixlog.json").read_bytes()
        self.cli("sync")
        result = self.outputs()
        self.assertIn(b"**Merged**", result[1])
        self.assertIn(b"Curated description", result[1])
        self.assertNotIn(b"do-not-print", b"".join(result))
        self.assertNotIn(b"Do not publish", b"".join(result))
        self.assertIn(REPO + "#5", self.cli("review", "--all"))
        self.assertNotIn(REPO + "#4", self.cli("review", "--all"))
        self.cli("build")
        self.cli("check")
        self.cli("sync")
        self.assertEqual(result, self.outputs())
        self.assertEqual(authored, (self.root / "fixlog.json").read_bytes())

    def test_no_issue_only_attribution(self):
        self.api.pulls[9] = pr(9, "someone-else")
        self.cli("sync")
        self.assertIn(b"**Reported**", self.outputs()[1])
        self.api.issues[4]["user"] = {"login": "someone-else", "id": 8}
        self.cli("sync")
        self.assertIn(b"**No attributable implementation**", self.outputs()[1])

    def test_partial_reopen_and_an_authored_commit(self):
        self.entry["implementations"][0]["relation"] = "partial"
        self.save()
        self.cli("sync")
        self.assertIn(b"**Partial contribution**", self.outputs()[1])
        self.api.issues[4] = issue(4, state="open")
        self.entry["implementations"].append({"ref": REPO + "@" + SHA, "relation": "full"})
        self.save()
        self.cli("sync")
        self.assertIn(b"**On default branch**", self.outputs()[1])
        self.assertIn(b"Issue reopened", self.outputs()[1])
        reopened = self.outputs()
        self.cli("sync")
        self.assertEqual(self.outputs(), reopened)
        self.api.compare.update(status="diverged", merge_base_commit={"sha": "d" * 40})
        self.cli("sync")
        self.assertIn(b"outside the default branch", self.outputs()[1])
        self.assertIn(b"historically merged", self.outputs()[1])

    def test_fork_merge_and_another_open_issue_are_not_upstream(self):
        self.api.repo["fork"] = True
        extra = deepcopy(self.entry)
        extra.update(issue=REPO + "#5", title="A second defect", featured=False)
        self.config["entries"].append(extra)
        self.save()
        self.cli("sync")
        self.assertEqual(self.outputs()[1].count(b"**In fork**"), 2)
        self.assertNotIn(b"**Merged**", self.outputs()[1])

    def test_two_defects_one_change_not_every_mention(self):
        extra = deepcopy(self.entry)
        extra.update(issue=REPO + "#5", title="Second defect")
        self.config["entries"].append(extra)
        self.api.pulls[9]["body"] = "Refs #4, #5, #6. Fixes #999. Closes octo/unconfigured#2."
        self.save()
        self.cli("sync")
        doc = self.outputs()[1].decode()
        self.assertEqual(doc.count("**Merged**"), 2)
        self.assertNotIn("#999", doc)
        self.assertNotIn("unconfigured", doc)
        self.assertNotIn("#6", doc)
        self.assertIn(f"/repos/{REPO}/issues/999", self.api.calls)
        self.assertFalse(any("octo/unconfigured" in path for path in self.api.calls))

    def test_opt_out(self):
        self.config["exclude"] = [REPO + "#4", REPO + "#5"]
        self.save()
        self.cli("sync")
        data, doc = self.outputs()
        self.assertNotIn(b"Curated description.", doc)
        self.assertNotIn((REPO + "#5").encode(), data)
        self.assertNotIn(b"**Merged**", doc)

    def test_incomplete_interrupted_and_private_keep_previous_snapshot(self):
        self.cli("sync")
        before = self.outputs()
        self.api.responses["!", 1] = (
            {"incomplete_results": True, "total_count": 1, "items": []},
            False,
        )
        self.cli("sync", rc=2)
        self.assertEqual(before, self.outputs())
        self.api.responses["!", 1] = OSError("anything sensitive")
        self.assertNotIn("anything sensitive", self.cli("sync", rc=2))
        self.assertEqual(before, self.outputs())
        self.api.responses.clear()
        self.api.calls.clear()  # repo_end answers from the second read of the repository on.
        self.api.repo_end = dict(self.api.repo, private=True, visibility="private")
        self.cli("sync", rc=2)
        self.assertEqual(before, self.outputs())

    def test_a_search_that_github_calls_incomplete_stops_the_sync_even_if_its_numbers_agree(self):
        self.cli("sync")
        before = self.outputs()
        self.api.responses["!", 1] = (
            {"incomplete_results": True, "total_count": 0, "items": []},
            False,
        )
        self.assertIn("Search incomplete", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)

    def test_a_repository_that_github_does_not_call_public_is_refused_even_if_it_can_be_read(self):
        public = dict(self.api.repo)
        without_visibility = {name: value for name, value in public.items() if name != "visibility"}
        no_longer_public, unclear = (
            f"{REPO} isn't public under this name any more",
            "visibility could not be confirmed",
        )
        for answer, expected in (
            ({"private": True, "visibility": "private"}, no_longer_public),
            ({"private": True, "visibility": "internal"}, no_longer_public),
            ({"private": False, "visibility": "internal"}, unclear),
            ({"private": None}, unclear),
            ({"visibility": None}, unclear),
            ({}, unclear),
        ):
            with self.subTest(answer=answer):
                self.api.repo = {**(public if answer else without_visibility), **answer}
                self.assertIn(expected, self.cli("sync", rc=2))
                self.assertFalse(
                    (self.root / "README.md").exists() or (self.root / "data").exists()
                )

    def test_a_repository_that_left_public_view_is_named_with_the_way_out(self):
        self.cli("sync")
        original = self.outputs()
        original_get, status = self.api.get, 404

        def get(path):
            if path == f"/repos/{REPO}":
                raise NotPublicOnGitHub(f"GitHub returned HTTP {status} for {REPO}.")
            return original_get(path)

        with patch.object(self.api, "get", side_effect=get):
            for status in (301, 404):
                error = self.cli("sync", rc=2)
                self.assertIn(f"{REPO} isn't public under this name any more", error)
                self.assertIn("use the new name in the settings and entries", error)
                self.assertEqual(self.outputs(), original)

    def test_an_entry_outside_the_tracked_repositories_names_the_repository(self):
        for link, message in (
            (
                "octo/gone!2",
                'octo/gone!2 is in octo/gone, which isn\'t in the "repositories" setting',
            ),
            (REPO + "#2", REPO + "#2 is the wrong kind of link here"),
        ):
            with self.subTest(link=link):
                self.config["entries"] = [
                    {
                        "issue": REPO + "#1",
                        "title": "A bug",
                        "implementations": [{"ref": link, "relation": "full"}],
                    }
                ]
                self.save()
                self.assertIn(message, self.cli("sync", rc=2))

    def test_missing_changed_and_reused_repository(self):
        self.cli("sync")
        original = self.outputs()
        for changes in (
            {"id": 999},
            {"visibility": "internal"},
            {"full_name": "octo/replacement"},
            {"default_branch": "trunk"},
            {"fork": True},
        ):
            with self.subTest(changes=changes):
                self.api.calls.clear()
                self.api.repo_end = dict(self.api.repo, **changes)
                self.cli("sync", rc=2)
                self.assertEqual(self.outputs(), original)

    def test_upgrade_preserves_occupied_legacy_records_instead_of_silently_dropping_them(self):
        self.cli("sync")
        self.entry["verification"] = {
            "implementation": REPO + "!9",
            "issue_comment_id": 88,
            "revision": SHA,
        }
        self.save()
        before = self.outputs()
        self.assertIn("retired independent attestations", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)
        del self.entry["verification"]
        self.save()
        path = self.root / "data" / "records.json"
        state = json.loads(path.read_bytes())
        state["verified"] = {REPO + "#4": {"reviewer": "other"}}
        path.write_text(json.dumps(state))
        before = self.outputs()
        for verb in ("build", "sync"):
            self.assertIn("retired independent attestations", self.cli(verb, rc=2))
            self.assertEqual(self.outputs(), before)
        state["verified"] = {}
        path.write_text(json.dumps(state))
        self.cli("build")
        self.cli("sync")
        self.assertNotIn("verified", json.loads(path.read_bytes()))
        self.cli("check")

    def test_duplicate_permuted_pages_each_once_and_refuse_holes(self):
        def page(rows, total=2):
            return {"items": rows, "incomplete_results": False, "total_count": total}

        a, b = issue(4), issue(5)
        self.api.responses["#", 1] = page([a]), True
        self.api.responses["#", 2] = page([b, a]), False
        self.assertEqual(
            set(search(self.api, REPO, "octo", 7, "#", None)), {REPO + "#4", REPO + "#5"}
        )
        self.cli("sync")
        before = self.outputs()
        self.api.responses["#", 1] = page([b, a]), True
        self.api.responses["#", 2] = page([a]), False
        self.cli("sync")
        self.assertEqual(self.outputs(), before)
        for replacement in ((page([]), False), (page([a], 1), False), (page([a], 1000), False)):
            self.api.responses["#", 1] = page([a]), True
            self.api.responses["#", 2] = replacement
            with self.assertRaises(Problem):
                search(self.api, REPO, "octo", 7, "#", None)
            self.cli("sync", rc=2)
            self.assertEqual(self.outputs(), before)

    def sync_on(self, date):
        with patch("fixlog.cli.utc_today", return_value=date):
            return self.cli("sync")

    def test_tip_only_churn_keeps_bytes_until_the_first_check_of_a_new_utc_month(self):
        self.sync_on("2026-12-09")
        original = self.outputs()
        self.assertIn(b"Last saved check: 2026-12-09 (UTC)", original[1])
        for when, tip in (("2026-12-15", "c" * 40), ("2026-12-31", "d" * 40)):
            self.api.calls.clear()
            self.api.tip = tip
            self.assertIn("the saved observations did not change", self.sync_on(when))
            self.assertEqual(self.outputs(), original)
            self.assertIn(f"/repos/{REPO}/compare/{SHA}...{tip}?per_page=1", self.api.calls)
        self.sync_on("2027-01-01")
        refreshed = self.outputs()
        saved = json.loads(refreshed[0])
        self.assertEqual(saved["checked"], "2027-01-01")
        self.assertEqual(saved["repos"][REPO]["default_tip"], "d" * 40)
        self.assertIn(b"Last saved check: 2027-01-01 (UTC)", refreshed[1])
        self.api.tip = "e" * 40
        self.sync_on("2027-01-02")
        self.assertEqual(self.outputs(), refreshed)
        self.cli("check")
        self.sync_on("2028-01-01")  # The same month, a year later.
        self.assertEqual(json.loads(self.outputs()[0])["checked"], "2028-01-01")

    def test_sync_keeps_real_change_without_waiting_for_next_month(self):
        self.sync_on("2026-01-01")
        self.api.tip = "c" * 40
        self.api.compare.update(status="diverged", merge_base_commit={"sha": "d" * 40})
        self.sync_on("2026-01-02")
        state, doc = self.outputs()
        self.assertEqual(json.loads(state)["checked"], "2026-01-02")
        self.assertEqual(json.loads(state)["repos"][REPO]["default_tip"], "c" * 40)
        self.assertIn(b"Historical merge only", doc)
        self.api.issues[42] = issue(42)
        self.sync_on("2026-01-03")
        self.assertEqual(json.loads(self.outputs()[0])["checked"], "2026-01-03")
        self.assertIn(f"{REPO}#42", self.cli("review", "--all"))

    def test_sync_records_a_first_default_pin_even_with_a_date_in_the_same_month(self):
        self.sync_on("2026-01-01")
        state = json.loads(self.outputs()[0])
        del state["repos"][REPO]["default_tip"]
        (self.root / "data/records.json").write_text(json.dumps(state))
        self.cli("check", rc=2)
        self.sync_on("2026-01-02")
        saved = json.loads(self.outputs()[0])
        self.assertEqual(saved["checked"], "2026-01-02")
        self.assertEqual(saved["repos"][REPO]["default_tip"], self.api.tip)
        self.cli("check")

    def test_legacy_snapshot_remains_offline_usable_and_first_sync_adds_the_date(self):
        self.sync_on("2026-01-01")
        state = json.loads(self.outputs()[0])
        del state["checked"]
        legacy = self.root / "data/records.json"
        legacy.write_text(json.dumps(state))
        before = legacy.read_bytes()
        self.api.calls.clear()
        self.cli("build")
        self.cli("check")
        self.assertEqual(self.api.calls, [])
        self.assertIn(b"Last saved check: no date saved yet", self.outputs()[1])
        self.assertEqual(legacy.read_bytes(), before)
        self.sync_on("2026-01-02")
        self.assertEqual(json.loads(legacy.read_bytes())["checked"], "2026-01-02")
        self.cli("check")

    def test_invalid_saved_date_is_not_a_new_check(self):
        self.sync_on("2026-01-01")
        state = json.loads(self.outputs()[0])
        state["checked"] = "2026-02-30"
        (self.root / "data/records.json").write_text(json.dumps(state))
        before = self.outputs()
        self.api.calls.clear()
        for cmd in ("build", "check", "sync"):
            self.assertIn("Invalid recorded check date", self.cli(cmd, rc=2))
        self.assertEqual(self.api.calls, [])
        self.assertEqual(self.outputs(), before)

    def test_bad_search_identity_never_becomes_public(self):
        self.api.responses["#", 1] = (
            {"items": [issue(4, user="other")], "total_count": 1, "incomplete_results": False},
            False,
        )
        self.cli("sync", rc=2)
        self.assertFalse((self.root / "data" / "records.json").exists())

    def test_edited_display_and_stale_lock_are_detected(self):
        self.cli("sync")
        readme = self.root / "README.md"
        readme.write_bytes(readme.read_bytes().replace(b"\n", b"\r\n"))
        self.cli("check", rc=2)
        for text in (
            "Personal notes, not generated",
            f"My notes about the line {MARK}\n",
            f"My notes about the line {MARK_BEFORE_RENAME}\n",
        ):
            readme.write_text(text)
            self.cli("check", rc=2)
            self.cli("build", rc=2)
            self.assertEqual(readme.read_text(), text)
        (self.root / ".fixlog.lock").touch()
        self.cli("sync", rc=2)

    def test_a_readme_from_before_the_rename_is_updated(self):
        """Until the end of 2026 the tool was called FixLog, also in the first line of the README it wrote."""
        self.cli("sync")
        records, readme = self.outputs()
        first_lines = (
            b"<!-- Generated by Fixlog. Edit fixlog.json, not this file. -->\n\n# Fixlog\n"
        )
        self.assertTrue(readme.startswith(first_lines))
        old_readme = readme.replace(b"Fixlog", b"FixLog")
        for command in (("build",), ("sync",), ("sync", "--changes-only")):
            with self.subTest(command=command):
                (self.root / "README.md").write_bytes(old_readme)
                self.cli("check", rc=2)
                self.cli(*command)
                self.assertEqual(self.outputs(), (records, readme))
                self.cli("check")

    def test_default_branch_was_reset_but_its_name_is_unchanged(self):
        self.save()
        self.cli("sync")
        before = self.outputs()[1]
        self.assertIn(b"**Merged**", before)
        self.api.compare.update(status="diverged", merge_base_commit={"sha": "d" * 40})
        self.cli("sync")
        after = self.outputs()[1]
        self.assertIn(b"**Historical merge only**", after)
        self.assertNotIn(b"Verification attested", after)
        self.assertIn(b"historically merged", after)

    def test_original_other_branch_does_not_imply_absence_from_default(self):
        self.api.pulls[9]["base"]["ref"] = "integration"
        self.entry["implementations"].append({"ref": REPO + "@" + SHA, "relation": "reference"})
        self.save()
        self.cli("sync")
        state, doc = self.outputs()
        facts = json.loads(state)["items"]
        self.assertEqual(facts[REPO + "!9"]["state"], "merged-default")
        self.assertEqual(facts[REPO + "@" + SHA]["state"], "default")
        self.assertIn(b"**Merged**", doc)
        self.assertNotIn(b"**Outside default branch**", doc)
        self.api.compare.update(status="diverged", merge_base_commit={"sha": "d" * 40})
        self.cli("sync")
        state, doc = self.outputs()
        self.assertEqual(json.loads(state)["items"][REPO + "!9"]["state"], "merged-other")
        self.assertIn(b"**Merged into another branch**", doc)
        self.assertNotIn(b"**Historical merge only**", doc)

    def test_change_without_issue_and_no_fabricated_report(self):
        self.entry["change"] = self.entry.pop("issue").replace("#4", "@" + SHA)
        self.entry["implementations"] = [{"ref": self.entry["change"], "relation": "full"}]
        self.save()
        self.cli("sync")
        doc = self.outputs()[1]
        self.assertIn(b"**On default branch**", doc)
        self.assertIn(b"No linked issue", doc)
        self.assertNotIn(b"Issue closed", doc)
        self.entry["change"] = REPO + "!9"
        self.entry["implementations"] = [{"ref": REPO + "!9", "relation": "full"}]
        self.save()
        self.cli("sync")
        self.assertIn(b"**Merged**", self.outputs()[1])

    def test_excluded_reversal_not_rendered(self):
        self.entry["implementations"][0]["reverted_by"] = REPO + "!10"
        self.config["exclude"] = [REPO + "!10"]
        self.save()
        self.cli("sync", rc=2)
        self.assertFalse((self.root / "README.md").exists())

    def test_offline_old_snapshot_cannot_claim_current_tip(self):
        self.cli("sync")
        path = self.root / "data" / "records.json"
        old = json.loads(path.read_bytes())
        del old["repos"][REPO]["default_tip"]
        path.write_text(json.dumps(old))
        self.cli("build", rc=2)
        self.cli("sync")
        self.cli("check")

    def test_facts_that_only_github_knows_are_restored_by_a_sync_and_by_no_other_command(self):
        self.cli("sync")
        path = self.root / "data" / "records.json"
        complete = self.outputs()
        for missing in ("user_id", "author_id", "default_tip"):
            with self.subTest(missing=missing):
                records = json.loads(complete[0])
                if missing == "default_tip":
                    del records["repos"][REPO]["default_tip"]
                if missing == "user_id":
                    del records["user_id"]
                if missing != "default_tip":
                    for facts in records["items"].values():
                        del facts["author_id"]
                path.write_text(json.dumps(records))
                before = self.outputs()
                for command in ("build", "check", "review"):
                    self.assertIn("run sync", self.cli(command, rc=2))
                    self.assertEqual(self.outputs(), before)
                self.cli("sync")
                self.assertEqual(self.outputs(), complete)

    def test_external_file_never_used_as_generated_data(self):
        self.cli("sync")
        out = self.root / "README.md"
        original = out.read_bytes()
        out.unlink()
        source = self.root / "notes.txt"
        source.write_bytes(original)
        out.symlink_to(source)
        self.cli("sync", rc=2)
        self.assertEqual(source.read_bytes(), original)
        out.unlink()
        elsewhere = (self.root / "data").rename(self.root / "elsewhere")
        (self.root / "data").symlink_to(elsewhere)
        self.assertIn("must not be symbolic links", self.cli("sync", rc=2))

    def test_profile_login_reused_never_inherits_old_history(self):
        self.cli("sync")
        original = self.outputs()
        self.api.uid = 77
        self.cli("sync", rc=2)
        self.assertEqual(self.outputs(), original)

    def test_foreign_numeric_author_having_same_login_never_earns_credit(self):
        self.cli("sync")
        self.api.pulls[9]["user"]["id"] = 999
        self.api.responses["!", 1] = (
            {"items": [], "total_count": 0, "incomplete_results": False},
            False,
        )
        self.cli("sync")
        self.assertIn(b"**Reported**", self.outputs()[1])
        self.assertNotIn(b"**Merged**", self.outputs()[1])
        self.api.pulls[9]["user"]["id"] = 7
        self.cli("sync")
        self.assertIn(b"**Merged**", self.outputs()[1])

    def set_author(self, ref, author):
        """Give an artifact another author in GitHub's answer about it. The searches find nothing."""
        for kind in "!#@":
            self.api.responses[kind, 1] = (
                {"items": [], "total_count": 0, "incomplete_results": False},
                False,
            )
        if "@" in ref:
            self.api.commit_author = author
        else:
            (self.api.pulls[9] if "!" in ref else self.api.issues[4])["user"] = author

    def test_an_answer_that_names_no_account_takes_the_credit_away(self):
        # GitHub documents null for all three, and an empty object for a commit alone.
        for ref, no_account in (
            (REPO + "!9", None),
            (REPO + "@" + SHA, None),
            (REPO + "@" + SHA, {}),
        ):
            with self.subTest(ref=ref, answer=no_account):
                self.entry["implementations"] = [{"ref": ref, "relation": "full"}]
                self.save()
                self.set_author(ref, {"login": "octo", "id": 7})
                self.cli("sync")
                self.assertEqual(json.loads(self.outputs()[0])["counted"], [REPO + "#4"])
                self.set_author(ref, no_account)
                self.cli("sync")
                saved = json.loads(self.outputs()[0])
                self.assertEqual(saved["counted"], [])
                self.assertIsNone(saved["items"][ref]["author_id"])

    def test_a_new_snapshot_without_an_author_id_is_not_saved(self):
        self.cli("sync")
        saved = self.outputs()

        def collect_without_author_id(*arguments):
            snapshot = collect(*arguments)
            del snapshot["items"][REPO + "!9"]["author_id"]
            return snapshot

        with patch("fixlog.cli.collect", collect_without_author_id):
            self.assertIn("Missing numeric account identity of an author", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), saved)

    def test_a_malformed_author_stops_the_sync_and_keeps_the_saved_fix(self):
        # None of these says that there is no account, so none of them may take a credit away.
        malformed = (
            False,
            True,
            0,
            7,
            "",
            "octo",
            [],
            [7],
            {"login": "octo"},
            {"id": None},
            {"id": 0},
            {"id": True},
            {"id": "7"},
        )
        for ref in (REPO + "!9", REPO + "@" + SHA, REPO + "#4"):
            self.entry["implementations"] = [
                {"ref": ref if "#" not in ref else REPO + "!9", "relation": "full"}
            ]
            self.save()
            self.set_author(ref, {"login": "octo", "id": 7})
            self.cli("sync")
            before = self.outputs()
            self.assertEqual(json.loads(before[0])["counted"], [REPO + "#4"])
            for author in malformed if "@" in ref else (*malformed, {}):
                with self.subTest(ref=ref, author=author):
                    self.set_author(ref, author)
                    self.assertIn("author identity", self.cli("sync", rc=2))
                    self.assertEqual(self.outputs(), before)
            self.set_author(ref, {"login": "octo", "id": 7})

    def test_saved_author_claim_must_match_numeric_identity(self):
        self.api.pulls[9] = pr(9, "another-author")
        self.cli("sync")
        self.cli("build")
        self.cli("check")
        state, doc = self.outputs()
        self.assertIn(b"**Reported**", doc)
        corrupt = json.loads(state)
        corrupt["items"][REPO + "!9"]["own"] = True
        path = self.root / "data" / "records.json"
        path.write_text(json.dumps(corrupt))
        before = self.outputs()
        for cmd in ("build", "check", "sync"):
            with self.subTest(command=cmd):
                error = self.cli(cmd, rc=2)
                self.assertIn("does not match the author's identity", error)
                self.assertEqual(self.outputs(), before)
        path.write_bytes(state)
        self.cli("build")
        self.cli("check")
        self.assertEqual(self.outputs(), (state, doc))

    def test_truncated_http_is_a_clean_failure(self):
        real = GitHub()
        from unittest.mock import MagicMock

        response = MagicMock()
        response.__enter__.return_value.read.side_effect = [
            IncompleteRead(b"do-not-publish", 3)
        ] * 3
        with (
            patch.object(real._client, "open", return_value=response),
            patch("fixlog.github.time.sleep"),
            redirect_stderr(io.StringIO()) as stderr,
        ):
            with self.assertRaises(Problem) as raised:
                real.get("/users/octo")
        self.assertNotIn("do-not-publish", stderr.getvalue())
        self.assertNotIn("do-not-publish", str(raised.exception))

    def test_curated_test_link_uses_exact_revision_and_never_earns_verification(self):
        self.entry.update(
            tests=["tests/test_case.py#L7-L11"],
            test_source={"change": REPO + "!9", "revision": SHA},
        )
        self.assert_test_link_follows_the_revision()

    def test_a_test_link_in_the_earlier_format_follows_the_revision_too(self):
        self.entry["regression_tests"] = [
            {
                "implementation": REPO + "!9",
                "revision": SHA,
                "path": "tests/test_case.py",
                "lines": [7, 11],
            }
        ]
        self.assert_test_link_follows_the_revision()

    def assert_test_link_follows_the_revision(self):
        self.save()
        self.cli("sync")
        doc = self.outputs()[1]
        link = f"{BASE}/blob/{SHA}/tests/test_case.py#L7-L11".encode()
        self.assertIn(link, doc)
        self.assertIn(b"**Merged**", doc)
        self.assertNotIn(b"Verification attested", doc)
        self.assertIn(b"source only; not a test run", doc)
        # The same PR ID can now point to a different revision. The old test link no longer binds.
        self.api.pulls[9]["merge_commit_sha"] = "e" * 40
        self.api.compare.update(base_commit={"sha": "e" * 40}, merge_base_commit={"sha": "e" * 40})
        self.cli("sync")
        doc = self.outputs()[1]
        self.assertNotIn(link, doc)
        self.assertIn(b"**Merged**", doc)
        self.assertNotIn(b"Verification attested", doc)
        self.assertIn(
            f"Test links need review for {REPO}#4: tests/test_case.py#L7-L11.", self.cli("review")
        )

    def test_unmerged_pr_cache_cannot_supply_a_source_revision(self):
        self.entry.update(
            tests=["tests/test_case.py"], test_source={"change": REPO + "!9", "revision": SHA}
        )
        self.entry["regression_tests"] = [
            {"implementation": REPO + "!9", "revision": SHA, "path": "tests/earlier_format.py"}
        ]
        self.save()
        path = self.root / "data" / "records.json"
        for state in ("open", "closed"):
            with self.subTest(state=state):
                self.api.pulls[9].update(state=state, merged=False, merged_at=None)
                self.cli("sync")
                self.cli("check")
                self.assertNotIn(f"/blob/{SHA}/tests/".encode(), self.outputs()[1])
                cache = json.loads(path.read_bytes())
                cache["items"][REPO + "!9"]["sha"] = SHA
                path.write_text(json.dumps(cache))
                before = self.outputs()
                try:
                    for cmd in ("build", "check"):
                        self.assertIn(
                            "Unexpected or missing implementation revision", self.cli(cmd, rc=2)
                        )
                        self.assertEqual(before, self.outputs())
                finally:
                    del cache["items"][REPO + "!9"]["sha"]
                    path.write_text(json.dumps(cache))

    def test_invalid_source_link_cannot_change_published_files(self):
        self.cli("sync")
        before = self.outputs()
        source = {"change": REPO + "!9", "revision": SHA}
        for tests, test_source in (
            (["https://elsewhere.example/test.py"], source),
            (["../test.py"], source),
            (["/tests/test_case.py"], source),
            (["tests/test_case.py#L11-L7"], source),
            (["tests/test_case.py#L0"], source),
            ([], source),
            ([True], source),
            (["tests/a.py", "tests/a.py"], source),
            (["tests/a.py"], None),
            (["tests/a.py"], dict(source, change="other/project!9")),
            (["tests/a.py"], dict(source, change=REPO + "#4")),
            (["tests/a.py"], dict(source, revision="main")),
        ):
            with self.subTest(tests=tests, test_source=test_source):
                self.entry.update(tests=tests, test_source=test_source)
                self.save()
                self.cli("sync", rc=2)
                self.assertEqual(before, self.outputs())

    def test_invalid_test_link_in_the_earlier_format_cannot_change_published_files(self):
        self.cli("sync")
        before = self.outputs()
        good = {
            "implementation": REPO + "!9",
            "revision": SHA,
            "path": "tests/test_case.py",
            "lines": [7, 11],
        }
        for bad in (
            {"path": "https://elsewhere.example/test.py"},
            {"path": "../test.py"},
            {"path": "tests/a.py#L1"},
            {"path": "/tests/test_case.py"},
            {"lines": [11, 7]},
            {"lines": [True, 11]},
            {"lines": [7]},
            {"implementation": REPO + "!10"},
            {"revision": "main"},
            {"title": "an unknown field"},
        ):
            with self.subTest(bad=bad):
                self.entry["regression_tests"] = [dict(good, **bad)]
                self.save()
                self.cli("sync", rc=2)
                self.assertEqual(before, self.outputs())
        for bad_list in ({}, [good, good]):
            with self.subTest(bad_list=bad_list):
                self.entry["regression_tests"] = bad_list
                self.save()
                self.cli("sync", rc=2)
                self.assertEqual(before, self.outputs())

    def test_transport_failure_identifies_scoped_object_without_disclosing_url_query(self):
        transport = GitHub()
        path = "/search/issues?q=repo%3Aocto%2Fproject&example=omit-this-query-value"
        with (
            patch.object(transport._client, "open", side_effect=[OSError("omit-this-cause")] * 3),
            patch("fixlog.github.time.sleep"),
            redirect_stderr(io.StringIO()) as stderr,
        ):
            with self.assertRaises(Problem) as caught:
                transport.get(path)
        self.assertNotIn("omit-this", stderr.getvalue())
        error = str(caught.exception)
        self.assertIn("octo/project", error)
        self.assertNotIn("omit-this", error)
        failure = HTTPError("https://api.github.com/x", 500, "omit-this-reason", Message(), None)
        with patch.object(transport._client, "open", side_effect=failure):
            with self.assertRaises(Problem) as caught:
                transport.get("/repos/octo/project/commits/omit-this-branch")
        self.assertIn("octo/project", str(caught.exception))
        self.assertNotIn("omit-this", str(caught.exception))

    def test_a_new_log_explains_the_missing_snapshot_until_first_sync(self):
        self.root = self.root / "new-log"
        self.cli("init", "--user", "octo", "--repo", REPO)
        config = (self.root / "fixlog.json").read_bytes()
        self.assertEqual(json.loads(config)["user"], "octo")
        for cmd in ("review", "build", "check", "today"):
            with self.subTest(cmd=cmd):
                self.assertEqual(
                    self.cli(cmd, rc=2), "fixlog: No records yet; run fixlog sync first.\n"
                )
                self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["fixlog.json"])
        self.assertEqual(self.api.calls, [])
        self.cli("sync")
        self.assertEqual((self.root / "fixlog.json").read_bytes(), config)
        self.assertEqual(json.loads(self.outputs()[0])["user_id"], 7)
        self.assertIn(b"[@octo]", self.outputs()[1])
        self.cli("check")
        self.cli("review")
        self.cli("today")

    def test_settings_written_by_hand_get_a_message_that_says_what_to_fix(self):
        path = self.root / "fixlog.json"
        good = path.read_text()
        missing_comma = '{\n  "version": 1\n  "user": "octo"\n}\n'
        for text, expected in (
            (None, "There is no fixlog.json"),
            (missing_comma, "fixlog.json isn't valid JSON: line 3"),
            (good.replace('"octo"', '"Octo"'), "lowercase"),
        ):
            with self.subTest(expected=expected):
                path.unlink(missing_ok=True) if text is None else path.write_text(text)
                for cmd in ("sync", "build", "check", "today", "review"):
                    message = self.cli(cmd, rc=2)
                    self.assertIn(expected, message)
                    self.assertNotIn(str(self.root), message)
        self.assertEqual(self.api.calls, [])

    def test_files_that_change_during_a_sync_are_not_overwritten(self):
        self.cli("sync")
        for name in ("fixlog.json", "data/records.json"):
            with self.subTest(name=name):
                path, original_get = self.root / name, self.api.get
                content = path.read_text()

                def change_the_file_and_get(github_path):
                    path.write_text(content + "\n")
                    return original_get(github_path)

                readme = (self.root / "README.md").read_bytes()
                with patch.object(self.api, "get", side_effect=change_the_file_and_get):
                    self.assertIn("changed during processing", self.cli("sync", rc=2))
                self.assertEqual(
                    (path.read_text(), (self.root / "README.md").read_bytes()),
                    (content + "\n", readme),
                )
                path.write_text(content)

    def test_a_push_to_the_default_branch_during_a_sync_stops_it_and_keeps_the_log(self):
        self.cli("sync")
        before, original_get = self.outputs(), self.api.get

        def push_after_the_first_look(path):
            answer = original_get(path)
            if path == f"/repos/{REPO}/commits/main":
                self.api.tip = "e" * 40
            return answer

        with patch.object(self.api, "get", side_effect=push_after_the_first_look):
            self.assertIn("Default branch moved", self.cli("sync", rc=2))
        self.assertEqual(self.outputs(), before)

    def test_a_comparison_that_contradicts_itself_stops_the_sync(self):
        self.api.compare["merge_base_commit"] = {"sha": "d" * 40}  # The status still says "ahead".
        self.assertIn("Contradictory ancestry", self.cli("sync", rc=2))

    def test_a_readme_written_by_hand_during_a_sync_is_kept(self):
        original_get = self.api.get

        def write_a_readme_and_get(github_path):
            (self.root / "README.md").write_text("My own README\n")
            return original_get(github_path)

        for already_synced in (False, True):
            with self.subTest(already_synced=already_synced):
                if already_synced:
                    (self.root / "README.md").unlink()
                    self.cli("sync")
                    (self.root / "README.md").unlink()
                records = self.root / "data/records.json"
                before = records.read_bytes() if already_synced else None
                with patch.object(self.api, "get", side_effect=write_a_readme_and_get):
                    self.assertIn("non-generated README", self.cli("sync", rc=2))
                self.assertEqual((self.root / "README.md").read_text(), "My own README\n")
                self.assertEqual(records.read_bytes() if records.exists() else None, before)

    def test_corrupt_snapshot_is_not_described_as_missing(self):
        self.cli("sync")
        (self.root / "data/records.json").write_text("{")
        before = self.outputs()
        for cmd in ("review", "build", "check", "today"):
            with self.subTest(cmd=cmd):
                self.assertIn("malformed input", self.cli(cmd, rc=2))
        self.assertEqual(self.outputs(), before)

    def test_init_accepts_the_names_people_paste(self):
        for n, (user, repo) in enumerate(
            (
                ("octo", "octo/tool.git"),
                ("@Octo", "https://github.com/Octo/Tool"),
                ("octo", "git@github.com:octo/tool.git"),
                ("https://github.com/octo/", "github.com/octo/tool/"),
                (" octo ", "http://www.github.com/octo/tool.git/"),
            )
        ):
            with self.subTest(user=user, repo=repo):
                folder = self.root / str(n)
                self.cli("--root", str(folder), "init", "--user", user, "--repo", repo)
                saved = json.loads((folder / "fixlog.json").read_text())
                self.assertEqual((saved["user"], saved["repositories"]), ("octo", ["octo/tool"]))

    def test_init_keeps_the_rules_for_logins_and_repository_names_apart(self):
        # Only a login is written with @, and only a repository's address ends in .git.
        for n, (user, repo) in enumerate((("octo.git", "octo/tool"), ("octo", "@octo/tool"))):
            with self.subTest(user=user, repo=repo):
                folder = self.root / f"refused-{n}"
                self.cli("--root", str(folder), "init", "--user", user, "--repo", repo, rc=2)
                self.assertFalse((folder / "fixlog.json").exists())

    def test_init_without_a_repository_says_how_to_add_one(self):
        next_step = "No repository is tracked yet"
        self.assertIn(
            next_step, self.cli("--root", str(self.root / "none"), "init", "--user", "octo")
        )
        self.assertNotIn(
            next_step,
            self.cli("--root", str(self.root / "one"), "init", "--user", "octo", "--repo", REPO),
        )

    def test_init_refuses_overwrite(self):
        self.cli("init", "--user", "octo", rc=2)
        self.assertTrue((self.root / "fixlog.json").exists())

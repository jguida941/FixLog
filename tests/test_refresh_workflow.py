"""Exercise the action's publishing script against an isolated local Git remote."""

import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from fixlog.charts import CHART_FILES, OLD_CHART_FILES
from fixlog.render import MARK
from fixlog.workflow_settings import SETTING_PARSERS

ROOT = Path(__file__).resolve().parents[1]
CALLABLE_WORKFLOW = ROOT / ".github/workflows/fixlog.yml"


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "the action's script needs Bash")
class ActionScript(unittest.TestCase):
    """Run the refresh step of action.yml with a stand-in for Python that records its token and ends as told."""

    def run_refresh_step(self, sync_exit_code, **tokens):
        action = (ROOT / "action.yml").read_text()
        script = textwrap.dedent(action.split("      run: |\n", 1)[1].split("\n    - ", 1)[0])
        with tempfile.TemporaryDirectory() as folder:
            python3 = Path(folder) / "python3"
            python3.write_text(
                '#!/bin/bash\necho "$FIXLOG_GITHUB_TOKEN" >> "$TOKENS"\n'
                f'if [[ " $* " == *" sync "* ]]; then exit {sync_exit_code}; fi\n'
            )
            python3.chmod(0o755)
            env = {
                "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
                "TOKENS": f"{folder}/tokens",
                "GITHUB_ACTION_PATH": folder,
                "GITHUB_WORKSPACE": folder,
                "GITHUB_OUTPUT": f"{folder}/output",
            }
            # GitHub runs a step with `shell: bash` this way.
            result = subprocess.run(
                ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
                env={**env, **tokens},
                capture_output=True,
                text=True,
            )
            return result.returncode, (Path(folder) / "tokens").read_text().split()

    def test_a_refresh_that_stops_fails_the_step(self):
        self.assertEqual(self.run_refresh_step(0, FIXLOG_WORKFLOW_TOKEN="workflow")[0], 0)
        self.assertEqual(self.run_refresh_step(2, FIXLOG_WORKFLOW_TOKEN="workflow")[0], 2)

    def test_the_workflow_token_is_used_when_the_callers_own_is_missing_or_empty(self):
        for own_token, used in (
            ({}, "workflow"),
            ({"FIXLOG_GITHUB_TOKEN": ""}, "workflow"),
            ({"FIXLOG_GITHUB_TOKEN": "own"}, "own"),
        ):
            with self.subTest(own_token=own_token):
                _, tokens = self.run_refresh_step(0, FIXLOG_WORKFLOW_TOKEN="workflow", **own_token)
                self.assertEqual(set(tokens), {used})


class LocalRefresh:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.origin, self.writer, self.job = [
            self.root / name for name in ("origin.git", "writer", "job")
        ]
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            {
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_ALLOW_PROTOCOL": "file",
                "LC_ALL": "C",
                "GITHUB_REF": "refs/heads/main",
                "FIXLOG_DEFAULT_BRANCH": "main",
                "GITHUB_WORKFLOW": "My log",
            }
        )
        self.git("init", "--bare", "--initial-branch=main", str(self.origin))
        self.git("clone", str(self.origin), str(self.writer))
        self.git("config", "user.name", "Fixture maintainer", cwd=self.writer)
        self.git("config", "user.email", "maintainer@example.invalid", cwd=self.writer)
        (self.writer / "data").mkdir()
        (self.writer / "README.md").write_text("Earlier view\n")
        (self.writer / "data/records.json").write_text("{}\n")
        self.git("add", "--all", cwd=self.writer)
        self.git("commit", "-m", "Initial log", cwd=self.writer)
        self.git("push", cwd=self.writer)
        self.git("clone", str(self.origin), str(self.job))
        self.original = self.remote_head()

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.root,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def remote_head(self):
        return self.git("--git-dir", str(self.origin), "rev-parse", "HEAD")

    def step(self, mode, **overrides):
        return subprocess.run(
            ["bash", str(ROOT / "publish.sh"), mode],
            cwd=self.job,
            env={**self.env, **overrides},
            capture_output=True,
            text=True,
        )

    def check_checkout(self, **overrides):
        return self.step("check", **overrides)

    def commit_generated_files(self, **overrides):
        return self.step("commit", **overrides)

    def advance(self, *, push=True):
        (self.writer / "human-change.txt").write_text("Intentional new work\n")
        self.git("add", "human-change.txt", cwd=self.writer)
        self.git("commit", "-m", "Advance default branch", cwd=self.writer)
        if push:
            self.git("push", cwd=self.writer)
        return self.git("rev-parse", "HEAD", cwd=self.writer)

    def generate(self):
        (self.job / "data/records.json").write_text('{"changed": true}\n')
        (self.job / "README.md").write_text("Refreshed view\n")

    def commit_unrelated_file(self):
        (self.writer / "tracked.txt").write_text("Committed before the workflow runs\n")
        self.git("add", "tracked.txt", cwd=self.writer)
        self.git("commit", "-m", "Add a file that Fixlog doesn't own", cwd=self.writer)
        self.git("push", cwd=self.writer)
        self.git("pull", cwd=self.job)
        self.original = self.remote_head()

    def stage_unrelated_files(self):
        """An earlier step of the caller's workflow stages a new and a changed file, then edits both again."""
        self.commit_unrelated_file()
        for name in ("tracked.txt", "new.txt"):
            (self.job / name).write_text(f"{name} as staged by an earlier step\n")
            self.git("add", name, cwd=self.job)
            (self.job / name).write_text(f"{name} as edited after that\n")

    def path_with_git_push(self, command):
        """Return a PATH on which `git push` runs this command first."""
        wrapper = self.root / "commands"
        wrapper.mkdir(exist_ok=True)
        script = wrapper / "git"
        script.write_text(
            f'#!/bin/bash\nset -eu\nif [[ "$1" == push ]]; then\n  {command}\nfi\n'
            f'exec {shlex.quote(shutil.which("git"))} "$@"\n'
        )
        script.chmod(0o755)
        return f"{wrapper}{os.pathsep}{self.env['PATH']}"


@unittest.skipUnless(
    os.name == "posix" and shutil.which("bash") and shutil.which("git"),
    "workflow checks require Bash and Git",
)
class WorkflowRefresh(LocalRefresh, unittest.TestCase):
    def assert_ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def assert_stale(self, result, remote):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Stale refresh", result.stderr)
        self.assertIn(self.original, result.stderr)
        self.assertIn(remote, result.stderr)
        self.assertIn("Actions > My log > Run workflow", result.stderr)
        self.assertNotIn("No generated changes", result.stdout)
        self.assertEqual(self.remote_head(), remote)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.job), self.original)

    def test_settings_that_are_not_in_the_commit_are_refused(self):
        def edit():
            (self.job / "fixlog.json").write_text('{"layout": "list"}\n')

        def edit_and_stage():
            edit()
            self.git("add", "fixlog.json", cwd=self.job)

        def stage_and_put_back():
            committed = (self.job / "fixlog.json").read_text()
            edit_and_stage()
            (self.job / "fixlog.json").write_text(committed)

        def delete():
            (self.job / "fixlog.json").unlink()

        def make_and_ignore():
            edit()
            (self.job / ".git/info/exclude").write_text("fixlog.json\n")

        # Without the file in the repository, an earlier step can still make one.
        for change in (edit, edit_and_stage, make_and_ignore):
            for mode in ("check", "commit"):
                with self.subTest(change=change.__name__, mode=mode, committed=False):
                    self.assert_settings_refused(change, mode)
        (self.writer / "fixlog.json").write_text('{"layout": "table"}\n')
        self.git("add", "fixlog.json", cwd=self.writer)
        self.git("commit", "-m", "Add settings", cwd=self.writer)
        self.git("push", cwd=self.writer)
        self.git("pull", cwd=self.job)
        for change in (edit, edit_and_stage, stage_and_put_back, delete):
            for mode in ("check", "commit"):
                with self.subTest(change=change.__name__, mode=mode, committed=True):
                    self.assert_settings_refused(change, mode)
        self.assert_ok(self.check_checkout())
        self.generate()
        self.assert_ok(self.commit_generated_files())
        self.assertEqual(self.git("show", "HEAD:README.md", cwd=self.job), "Refreshed view")

    def assert_settings_refused(self, change, mode):
        remote = self.remote_head()
        change()
        self.generate()
        result = self.step(mode)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("fixlog.json has changes that aren't committed", result.stderr)
        self.assertEqual(self.remote_head(), remote)
        self.git("reset", "--hard", cwd=self.job)
        self.git("clean", "-fdx", cwd=self.job)
        (self.job / ".git/info/exclude").unlink(missing_ok=True)

    def test_action_checks_before_the_sync_and_again_before_it_publishes(self):
        action = (ROOT / "action.yml").read_text()
        check, sync, commit = [
            action.index(part)
            for part in ('publish.sh" check', " sync --changes-only", 'publish.sh" commit')
        ]
        self.assertLess(check, sync)
        self.assertLess(sync, commit)

    def test_action_publishes_only_when_asked(self):
        action = (ROOT / "action.yml").read_text()
        self.assertIn('default: "false"', action)
        steps = action[action.index("  steps:\n") :].split("\n    - ")[1:]
        publishing = [step for step in steps if "publish.sh" in step]
        self.assertEqual(len(publishing), 2)
        for step in publishing:
            self.assertTrue(step.startswith("if: inputs.commit == 'true'\n"), step)

    def test_the_callable_workflow_hands_over_the_settings_that_fixlog_reads(self):
        workflow = CALLABLE_WORKFLOW.read_text()
        inputs = workflow[workflow.index("    inputs:\n") : workflow.index("\npermissions:")]
        self.assertEqual(re.findall(r"(?m)^      (\w+):$", inputs), list(SETTING_PARSERS))
        self.assertEqual(inputs.count("description:"), len(SETTING_PARSERS))
        self.assertNotIn("required: true", inputs)
        self.assertIn("settings: ${{ toJSON(inputs) }}", workflow)
        self.assertIn(
            "FIXLOG_WORKFLOW_INPUTS: ${{ inputs.settings }}", (ROOT / "action.yml").read_text()
        )

    def test_the_callable_workflow_runs_the_version_that_the_log_names(self):
        self.assertIn(
            "repository: ${{ job.workflow_repository }}\n          ref: ${{ job.workflow_sha }}\n",
            CALLABLE_WORKFLOW.read_text(),
        )

    def test_current_noop_does_not_create_a_commit(self):
        self.assert_ok(self.check_checkout())
        result = self.commit_generated_files()
        self.assert_ok(result)
        self.assertIn("No generated changes to publish", result.stdout)
        self.assertEqual(self.remote_head(), self.original)

    def test_fresh_changed_refresh_only_commits_generated_files(self):
        self.assert_ok(self.check_checkout())
        self.generate()
        (self.job / "unrelated").write_text("Keep this local\n")
        self.assert_ok(self.commit_generated_files())
        self.assertNotEqual(self.remote_head(), self.original)
        self.assertEqual(self.git("rev-parse", "HEAD^", cwd=self.job), self.original)
        self.assertEqual(
            self.git(
                "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD", cwd=self.job
            ).splitlines(),
            ["README.md", "data/records.json"],
        )
        self.assertFalse(self.git("ls-files", "--", "unrelated", cwd=self.job))

    def test_charts_are_published_when_they_are_new_changed_or_gone(self):
        self.assert_pictures_are_published(
            [path.as_posix() for path in (*CHART_FILES, *OLD_CHART_FILES)]
        )

    def test_cards_are_published_when_they_are_new_changed_or_gone(self):
        self.assert_pictures_are_published(
            [
                "data/card-gap.svg",
                *(
                    f"data/card-{name}{ending}.svg"
                    for name in ("octo.lamp.issue-4", "button-commit-aaaaaaaaa-1-of-1")
                    for ending in ("-light", "-dark", "")
                ),
            ]
        )

    def assert_pictures_are_published(self, pictures):
        """Pictures of the caller's own next to them are left alone, and so are the files staged by an earlier step."""
        self.stage_unrelated_files()
        own_pictures = [
            self.job / "data" / name for name in ("own.svg", "card-own-light.svg", "card-own.svg")
        ]
        pictures.sort()
        for description, texts in (
            ("all are new", dict.fromkeys(pictures, "first")),
            ("two change", dict.fromkeys(pictures[:2], "second")),
            ("one is gone and one changes", {pictures[0]: None, pictures[3]: "second"}),
            ("the others are gone", dict.fromkeys(pictures[1:])),
            ("one comes back", {pictures[2]: "third"}),
        ):
            with self.subTest(description):
                for own_picture in own_pictures:
                    own_picture.write_text(f"own picture while {description}\n")
                (self.job / "README.md").write_text(f"README while {description}\n")
                for name, text in texts.items():
                    if text is None:
                        (self.job / name).unlink()
                    else:
                        (self.job / name).write_text(f"{MARK}\n{text}")
                self.assert_ok(self.commit_generated_files())
                self.assertEqual(self.remote_head(), self.git("rev-parse", "HEAD", cwd=self.job))
                self.assertEqual(
                    self.git("diff", "--name-only", "HEAD^", "HEAD", cwd=self.job).splitlines(),
                    ["README.md", *sorted(texts)],
                )
                published = self.git("ls-files", "--", "data", cwd=self.job).splitlines()
                on_disk = [name for name in pictures if (self.job / name).exists()]
                self.assertEqual(published, sorted([*on_disk, "data/records.json"]))
                for name in on_disk:
                    self.assertEqual(
                        self.git("show", f"HEAD:{name}", cwd=self.job),
                        (self.job / name).read_text(),
                    )
                self.assert_unrelated_files_unchanged()
        self.assertIn("No generated changes to publish", self.commit_generated_files().stdout)

    def test_a_picture_of_the_callers_own_with_the_name_of_a_generated_one_is_not_published(self):
        """Fixlog's pictures start with its mark. This holds for a file that is in the log already and for a new one."""
        committed, new = "data/fixes-by-project-dark.svg", "data/card-octo.lamp.issue-4-light.svg"
        nowhere = self.job / "data/card-nowhere-dark.svg"
        (self.writer / committed).write_text("own picture\n")
        self.git("add", committed, cwd=self.writer)
        self.git("commit", "-m", "Add a picture", cwd=self.writer)
        self.git("push", cwd=self.writer)
        self.git("pull", cwd=self.job)
        self.assert_ok(self.check_checkout())
        self.generate()
        for name in (committed, new):
            (self.job / name).write_text(f"own picture, changed by an earlier step\n{MARK}\n")
        nowhere.symlink_to("missing.svg")
        self.assert_ok(self.commit_generated_files())
        self.assertEqual(
            self.git("diff", "--name-only", "HEAD^", "HEAD", cwd=self.job).splitlines(),
            ["README.md", "data/records.json"],
        )
        (self.job / committed).unlink()
        self.assertIn("No generated changes to publish", self.commit_generated_files().stdout)

    def assert_unrelated_files_unchanged(self):
        """Neither unrelated file's committed, staged or working-tree content is another than before the refresh."""
        self.assertEqual(
            self.git(
                "ls-tree", "--name-only", "HEAD", "--", "new.txt", "tracked.txt", cwd=self.job
            ),
            "tracked.txt",
        )
        self.assertEqual(
            self.git("show", "HEAD:tracked.txt", cwd=self.job), "Committed before the workflow runs"
        )
        for name in ("tracked.txt", "new.txt"):
            self.assertEqual(
                self.git("show", f":{name}", cwd=self.job), f"{name} as staged by an earlier step"
            )
            self.assertEqual((self.job / name).read_text(), f"{name} as edited after that\n")

    def assert_only_generated_files_published(self):
        self.assertEqual(self.remote_head(), self.git("rev-parse", "HEAD", cwd=self.job))
        self.assertEqual(
            self.git("diff", "--name-only", self.original, "HEAD", cwd=self.job).splitlines(),
            ["README.md", "data/records.json"],
        )
        for name in ("README.md", "data/records.json"):
            generated = (self.job / name).read_text().strip()
            self.assertEqual(self.git("show", f"HEAD:{name}", cwd=self.job), generated)
            self.assertEqual(self.git("show", f":{name}", cwd=self.job), generated)
        self.assert_unrelated_files_unchanged()

    def test_a_file_staged_by_an_earlier_step_is_not_published_without_a_refresh(self):
        self.stage_unrelated_files()
        self.assert_ok(self.check_checkout())
        result = self.commit_generated_files()
        self.assert_ok(result)
        self.assertIn("No generated changes to publish", result.stdout)
        self.assertEqual(self.remote_head(), self.original)
        self.assert_unrelated_files_unchanged()

    def test_a_file_staged_by_an_earlier_step_is_not_published_with_a_refresh(self):
        self.stage_unrelated_files()
        self.assert_ok(self.check_checkout())
        self.generate()
        self.assert_ok(self.commit_generated_files())
        self.assert_only_generated_files_published()

    def test_a_file_staged_by_an_earlier_step_is_not_published_with_the_first_refresh(self):
        self.git("rm", "README.md", "data/records.json", cwd=self.writer)
        self.git("commit", "-m", "A log before its first refresh", cwd=self.writer)
        self.git("push", cwd=self.writer)
        self.stage_unrelated_files()
        self.assert_ok(self.check_checkout())
        (self.job / "data").mkdir(exist_ok=True)
        self.generate()
        self.assert_ok(self.commit_generated_files())
        self.assert_only_generated_files_published()

    def test_refresh_commit_keeps_the_successful_sync_summary(self):
        self.assert_ok(self.check_checkout())
        self.generate()
        lines = "Added: https://github.com/octo/one/issues/4\nNo longer counted: https://github.com/octo/two/issues/42"
        self.assert_ok(self.commit_generated_files(FIXLOG_SUMMARY=lines))
        self.assertEqual(self.git("log", "-1", "--format=%b", cwd=self.job), lines)

    def test_stale_at_start(self):
        remote = self.advance()
        self.assert_stale(self.check_checkout(), remote)

    def test_changed_remote_after_generation_is_not_a_noop(self):
        self.assert_ok(self.check_checkout())
        remote = self.advance()
        self.assert_stale(self.commit_generated_files(), remote)

    def test_changed_remote_after_generation_is_not_published(self):
        self.assert_ok(self.check_checkout())
        self.generate()
        remote = self.advance()
        self.assert_stale(self.commit_generated_files(), remote)
        self.assertFalse(self.git("diff", "--cached", "--name-only", cwd=self.job))

    def test_wrong_case_or_tag_ref_is_not_the_default_branch(self):
        for ref in ("refs/heads/Main", "refs/tags/main"):
            with self.subTest(ref=ref):
                result = self.check_checkout(GITHUB_REF=ref)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("not the exact default branch", result.stderr)
                self.assertNotIn("Stale refresh", result.stderr)

    def test_origin_can_change_default_branch_without_changing_the_sha(self):
        self.git(
            "--git-dir", str(self.origin), "update-ref", "refs/heads/new-default", self.original
        )
        self.git("--git-dir", str(self.origin), "symbolic-ref", "HEAD", "refs/heads/new-default")
        result = self.check_checkout()
        self.assert_stale(result, self.original)
        self.assertIn("refs/heads/new-default", result.stderr)

    def test_failed_or_missing_head_lookup_is_not_staleness_or_success(self):
        self.git("--git-dir", str(self.origin), "symbolic-ref", "HEAD", "refs/heads/missing")
        for mode in ("missing", "unreachable"):
            with self.subTest(mode=mode):
                if mode == "unreachable":
                    self.git(
                        "remote",
                        "set-url",
                        "origin",
                        str(self.root / "does-not-exist"),
                        cwd=self.job,
                    )
                for step in (self.check_checkout, self.commit_generated_files):
                    result = step()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Could not verify origin's default head", result.stderr)
                    self.assertNotIn("Stale refresh", result.stderr)
                    self.assertNotIn("No generated changes", result.stdout)

    def test_normal_competing_push_after_the_check_is_not_overwritten(self):
        self.assert_ok(self.check_checkout())
        self.generate()
        competing = self.advance(push=False)
        result = self.commit_generated_files(
            PATH=self.path_with_git_push(
                f"{shlex.quote(shutil.which('git'))} -C "
                f"{shlex.quote(str(self.writer))} push origin main"
            )
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rejected", result.stderr)
        self.assertIn("Publication was not confirmed", result.stderr)
        self.assertIn("Run workflow", result.stderr)
        self.assertEqual(self.remote_head(), competing)
        self.assertNotEqual(self.git("rev-parse", "HEAD", cwd=self.job), competing)

    def test_works_when_the_default_branch_has_another_name(self):
        self.git("--git-dir", str(self.origin), "update-ref", "refs/heads/trunk", self.original)
        self.git("--git-dir", str(self.origin), "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.git("--git-dir", str(self.origin), "update-ref", "-d", "refs/heads/main")
        trunk = {"GITHUB_REF": "refs/heads/trunk", "FIXLOG_DEFAULT_BRANCH": "trunk"}
        self.assert_ok(self.check_checkout(**trunk))
        self.generate()
        self.assert_ok(self.commit_generated_files(**trunk))
        self.assertEqual(self.remote_head(), self.git("rev-parse", "HEAD", cwd=self.job))
        self.assertNotEqual(self.remote_head(), self.original)

    def test_a_missing_checkout_is_named(self):
        shutil.rmtree(self.job)
        self.job.mkdir()
        result = self.check_checkout()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Add actions/checkout before Fixlog", result.stderr)

    def test_a_push_without_write_access_names_the_permission(self):
        # Both errors were recorded on GitHub's runner: a read-only token, and a checkout without stored credentials.
        for push_error in (
            "remote: Permission to octo/log.git denied to github-actions[bot].\n"
            "fatal: unable to access 'https://github.com/octo/log/': The requested URL returned error: 403",
            "fatal: could not read Username for 'https://github.com': No such device or address",
        ):
            with self.subTest(push_error=push_error):
                self.generate()
                result = self.commit_generated_files(
                    PATH=self.path_with_git_push(f"echo {shlex.quote(push_error)} >&2; exit 128")
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(push_error, result.stderr)
                self.assertIn("contents: write", result.stderr)
                self.assertNotIn("branch advanced", result.stderr)
                self.assertEqual(self.remote_head(), self.original)
                self.git("reset", "--hard", self.original, cwd=self.job)

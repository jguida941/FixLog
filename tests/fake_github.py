"""A small GitHub in memory. It answers what Fixlog reads and applies the terms of a search."""

import hashlib
import json
import re
from urllib.parse import parse_qs, urlsplit

from fixlog.model import NotPublicOnGitHub

RESULTS_PER_PAGE = 100
SEARCH_RESULT_CAP = 1000


class FakeGitHub:
    """Accounts own repositories, which hold issues, pull requests and commits. requested_paths keeps every read."""

    def __init__(self):
        self.accounts, self.repositories, self.issues, self.pulls, self.commits = {}, {}, {}, {}, {}
        self.commits_off_main, self.commits_of_pulls, self.closing_records = {}, {}, {}
        self.commits_brought_in, self.commits_in_pulls = {}, {}
        self.requested_paths, self.requested_closings = [], []
        self.token = "token"
        self.last_id = 100
        self.token_reads_private = False

    def new_id(self):
        self.last_id += 1
        return self.last_id

    # What a test puts on this GitHub.

    def add_account(self, login, account_type="User"):
        self.accounts[login] = {"login": login, "id": self.new_id(), "type": account_type}

    def add_repository(self, name, *, fork=False, public=True):
        self.repositories[name] = {
            "id": self.new_id(),
            "full_name": name,
            "fork": fork,
            "default_branch": "main",
        }
        self.set_public(name, public)
        self.add_commit(name, name.split("/")[0], "First commit", at="2020-01-01T00:00:00Z")

    def set_public(self, name, public):
        self.repositories[name].update(
            private=not public, visibility="public" if public else "private"
        )

    def rename_repository(self, old_name, new_name):
        """GitHub keeps the ID of a renamed repository and everything in it. This GitHub then knows no old name."""
        by_repository = (
            self.issues,
            self.pulls,
            self.commits,
            self.commits_off_main,
            self.commits_of_pulls,
            self.commits_brought_in,
            self.commits_in_pulls,
        )
        for artifacts in by_repository:
            for key in [key for key in artifacts if key[0] == new_name]:
                del artifacts[key]  # From a deleted repository that had this name before.
            for name, ident in [key for key in artifacts if key[0] == old_name]:
                artifacts[new_name, ident] = artifacts.pop((name, ident))
        self.repositories[new_name] = self.repositories.pop(old_name)
        self.repositories[new_name]["full_name"] = new_name
        for artifacts in (self.issues, self.pulls, self.commits, self.closing_records):
            for key, artifact in artifacts.items():
                text = json.dumps(artifact).replace(f"/{old_name}/", f"/{new_name}/")
                artifacts[key] = json.loads(text)
        for (name, _), commit in self.commits.items():
            commit["repository"]["full_name"] = name
        for (name, _), pull in self.pulls.items():
            pull["base"]["repo"] = self.repositories[name]

    def add_issue(self, repository, number, *, by, labels=("bug",), at="2026-01-01T12:00:00Z"):
        self.issues[repository, number] = {
            "number": number,
            "title": f"DO-NOT-EXPORT: title of issue {number}",
            "html_url": f"https://github.com/{repository}/issues/{number}",
            "user": self.accounts[by],
            "state": "open",
            "state_reason": None,
            "labels": [{"name": label} for label in labels],
            "created_at": at,
            "closed_at": None,
            "timeline": [],
        }

    def add_commit(
        self,
        repository,
        by,
        message,
        *,
        at="2026-01-10T12:00:00Z",
        committer=None,
        branch="main",
        is_merge=False,
        merged_authors=None,
    ):
        """Push a commit. As on GitHub, "Fixes #4" in its message closes issue 4 once the default branch has it.
        by is None for an author whose email belongs to no account.
        A merge brings in one commit by each of merged_authors, or by its own author if nobody is named.
        """
        sha = hashlib.sha1(
            f"{repository} {by} {message} {at} {len(self.commits)}".encode()
        ).hexdigest()
        self.commits[repository, sha] = {
            "sha": sha,
            "html_url": f"https://github.com/{repository}/commit/{sha}",
            "author": self.accounts.get(by),
            "committer": self.accounts[committer or by],
            "commit": {"message": message, "author": {"date": at}, "committer": {"date": at}},
            "parents": [{"sha": "0" * 40}],
            "repository": {"full_name": repository},
        }
        if is_merge:
            brought_in = self.commits_by(merged_authors or [by], f"{sha} brings in")
            self.commits_brought_in[repository, sha] = brought_in
            self.commits[repository, sha]["parents"].append({"sha": brought_in[-1]["sha"]})
        if branch == "main":
            self.close_named_issues(repository, message, by=committer or by, at=at, commit_sha=sha)
        else:
            self.commits_off_main[repository, sha] = branch
        return sha

    def commits_by(self, authors, name):
        """Commits as GitHub lists those of a pull request or a merge. None is an author without an account."""
        return [
            {
                "sha": hashlib.sha1(f"{name} {position}".encode()).hexdigest(),
                "author": self.accounts.get(author),
                "parents": [{"sha": "0" * 40}],
            }
            for position, author in enumerate(authors)
        ]

    def close_named_issues(self, repository, text, *, by, at, **closer):
        for number in re.findall(r"\bFixes #(\d+)", text):
            if self.issues[repository, int(number)]["state"] == "open":
                self.close_issue(repository, int(number), by=by, at=at, **closer)

    def add_pull(self, repository, number, *, by, title="A change", body="", closed_at=None):
        """Open a pull request, and close it again without a merge if closed_at is given."""
        opened_at = "2026-01-02T12:00:00Z"
        self.pulls[repository, number] = {
            "number": number,
            "title": title,
            "html_url": f"https://github.com/{repository}/pull/{number}",
            "user": self.accounts[by],
            "state": "closed" if closed_at else "open",
            "merged": False,
            "merged_at": None,
            "closed_at": closed_at,
            "created_at": opened_at,
            "updated_at": closed_at or opened_at,
            "merge_commit_sha": None,
            "body": body,
            "pull_request": {},
            "head": {"sha": hashlib.sha1(f"{repository} pull {number}".encode()).hexdigest()},
            "base": {"ref": "main", "repo": self.repositories[repository]},
        }
        self.commits_of_pulls[repository, number] = set()
        self.commits_in_pulls[repository, number] = self.commits_by([by], f"{repository} {number}")

    def merge_pull(
        self,
        repository,
        number,
        *,
        by,
        body,
        at="2026-01-10T12:00:00Z",
        message=None,
        base="main",
        head=None,
        title="A change",
        merged_by=None,
        commits_by=None,
    ):
        """Merge a pull request into base, with a commit that has the same text unless message is another one.
        With merged_by, that account pressed the button for a merge commit. GitHub makes it the commit's author.
        With head, it brings the commits of that branch along. Into main, it closes the issues that its text names.
        commits_by names the author of each commit in it, if that isn't whoever opened it.
        """
        self.add_pull(repository, number, by=by, title=title, body=body)
        if commits_by:
            self.commits_in_pulls[repository, number] = self.commits_by(
                commits_by, f"{repository} {number}"
            )
        pull = self.pulls[repository, number]
        commits_of_pull, commits_from_branch = self.commits_of_pulls[repository, number], []
        for (name, sha), branch in list(self.commits_off_main.items()):
            if (name, branch) == (repository, head):
                del self.commits_off_main[name, sha]
                commits_of_pull.add(sha)
                commits_from_branch.append(self.commits[name, sha])
                commit = self.commits[name, sha]["commit"]
                self.close_named_issues(repository, commit["message"], by=by, at=at, commit_sha=sha)
        if merged_by and message is None:
            message = f"Merge pull request #{number} from {by}/fix\n\n{title}"
        merge_sha = self.add_commit(
            repository,
            merged_by or by,
            body if message is None else message,
            at=at,
            branch=base,
            is_merge=bool(merged_by),
            merged_authors=commits_by or [by],
        )
        if merged_by:
            self.commits_in_pulls[repository, number] = self.commits_brought_in[
                repository, merge_sha
            ]
            pull["head"]["sha"] = self.commits[repository, merge_sha]["parents"][1]["sha"]
        if commits_from_branch:
            self.commits_in_pulls[repository, number] = commits_from_branch
        if base == "main":
            self.close_named_issues(repository, body, by=by, at=at, pull_url=pull["html_url"])
        pull.update(
            state="closed",
            merged=True,
            merged_at=at,
            closed_at=at,
            created_at=at,
            updated_at=at,
            merge_commit_sha=merge_sha,
        )
        pull["base"]["ref"] = base

    def close_issue(self, repository, number, *, by, at, commit_sha=None, pull_url=None):
        """Close an issue. The timeline names only a commit, the GraphQL record of the closing also a pull request."""
        issue = self.issues[repository, number]
        issue.update(state="closed", state_reason="completed", closed_at=at)
        event_id = self.new_id()
        closer = None
        if commit_sha:
            closer = {"__typename": "Commit"}
        elif pull_url:
            closer = {"__typename": "PullRequest", "url": pull_url}
        self.closing_records[f"CE_{event_id}"] = {
            "closable": {"url": issue["html_url"]},
            "closer": closer,
        }
        issue["timeline"].append(
            {
                "event": "closed",
                "id": event_id,
                "node_id": f"CE_{event_id}",
                "created_at": at,
                "actor": self.accounts[by],
                "commit_id": commit_sha,
                "commit_url": commit_sha
                and f"https://api.github.com/repos/{repository}/commits/{commit_sha}",
            }
        )

    def reopen_issue(self, repository, number, *, by, at):
        issue = self.issues[repository, number]
        issue.update(state="open", state_reason="reopened", closed_at=None)
        issue["timeline"].append(
            {
                "event": "reopened",
                "id": self.new_id(),
                "created_at": at,
                "actor": self.accounts[by],
            }
        )

    # What Fixlog reads.

    def has_token(self):
        return bool(self.token)

    def graphql(self, query, variables, request_description):
        assert self.token, "GitHub answers no GraphQL request without a token."
        self.requested_closings.append(request_description)
        return {"node": json.loads(json.dumps(self.closing_records[variables["closing"]]))}

    def get(self, path):
        self.requested_paths.append(path)
        url_parts = urlsplit(path)
        query = {name: values[0] for name, values in parse_qs(url_parts.query).items()}
        if url_parts.path in ("/search/issues", "/search/commits"):
            response_body, has_next_page = self.search_page(url_parts.path.rsplit("/", 1)[1], query)
        else:
            response_body, has_next_page = self.read_one(url_parts.path), False
            if isinstance(response_body, list):
                size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
                has_next_page = len(response_body) > page * size
                response_body = response_body[(page - 1) * size : page * size]
        return json.loads(json.dumps(response_body)), has_next_page

    def read_one(self, path):
        collection, *names = path.strip("/").split("/")
        if collection == "users" and names[0] in self.accounts:
            return self.accounts[names[0]]
        repository_name, below_repository = "/".join(names[:2]), names[2:]
        if collection == "repositories":
            named_by_id = {str(facts["id"]): name for name, facts in self.repositories.items()}
            repository_name, below_repository = named_by_id.get(names[0]), names[1:]
        repository = self.repositories.get(repository_name)
        if (
            collection not in ("repos", "repositories")
            or repository is None
            or repository["private"]
            and not self.token_reads_private
        ):
            raise NotPublicOnGitHub(f"GitHub returned HTTP 404 for {repository_name}.")
        if not below_repository:
            return repository
        artifact_type, ident = below_repository[:2]
        if artifact_type == "commits":
            newest_sha = [
                sha
                for name, sha in self.commits
                if name == repository_name and (name, sha) not in self.commits_off_main
            ][-1]
            if ident != "main" and (repository_name, ident) not in self.commits:
                raise NotPublicOnGitHub(
                    f"GitHub returned HTTP 422 for {repository_name}/commits/{ident}."
                )
            if below_repository[2:] == ["pulls"]:
                return [
                    pull
                    for (name, number), pull in self.pulls.items()
                    if name == repository_name
                    and ident in {pull["merge_commit_sha"], *self.commits_of_pulls[name, number]}
                ]
            return self.commits[repository_name, newest_sha if ident == "main" else ident]
        if artifact_type == "compare":
            sha, head = ident.split("...")
            on_main = (repository_name, sha) not in self.commits_off_main
            commits = [
                *self.commits_brought_in.get((repository_name, head), []),
                self.commits[repository_name, head],
            ]
            return {
                "status": "ahead" if on_main else "diverged",
                "base_commit": {"sha": sha},
                "merge_base_commit": {"sha": sha if on_main else "f" * 40},
                "total_commits": len(commits),
                "commits": commits[-250:],
            }
        artifacts = {"issues": self.issues, "pulls": self.pulls}[artifact_type]
        if (repository_name, int(ident)) not in artifacts:
            raise NotPublicOnGitHub(
                f"GitHub returned HTTP 404 for {repository_name}/{artifact_type}/{ident}."
            )
        if below_repository[2:] == ["commits"]:
            return self.commits_in_pulls[repository_name, int(ident)][:250]
        artifact = artifacts[repository_name, int(ident)]
        return artifact["timeline"] if below_repository[2:] == ["timeline"] else artifact

    def search_page(self, endpoint, query):
        terms = re.findall(r'(\S+?):((?:"[^"]*",?)+|\S+)', query["q"])
        artifacts = self.commits if endpoint == "commits" else {**self.issues, **self.pulls}
        matches = [
            artifact
            for (repository_name, _), artifact in artifacts.items()
            if all(self.fits(repository_name, artifact, name, value) for name, value in terms)
        ]
        end = min(int(query["page"]) * RESULTS_PER_PAGE, SEARCH_RESULT_CAP)
        return (
            {
                "total_count": len(matches),
                "incomplete_results": False,
                "items": matches[int(query["page"]) * RESULTS_PER_PAGE - RESULTS_PER_PAGE : end],
            },
            end < min(len(matches), SEARCH_RESULT_CAP),
        )

    def fits(self, repository_name, artifact, term, value):
        repository = self.repositories[repository_name]
        if term == "repo":
            return not repository["private"] and repository_name == value
        if term == "user":
            return (
                not repository["private"]
                and not repository["fork"]
                and repository_name.split("/")[0] == value
            )
        if term == "author":
            account = artifact.get("author") or artifact.get("user")
            return account is not None and account["login"] == value
        if term == "is":
            return {
                "public": not repository["private"],
                "issue": "timeline" in artifact,
                "pr": "pull_request" in artifact,
                "closed": artifact.get("state") == "closed",
            }[value]
        if term == "reason":
            return artifact["state_reason"] == value
        if term == "label":
            return any(
                f'"{label["name"].lower()}"' in value.lower().split(",")
                for label in artifact["labels"]
            )
        date = (
            artifact["commit"]["author"]["date"]
            if term == "author-date"
            else artifact[f"{term}_at"]
        )
        return date is not None and date[:10] >= value.removeprefix(">=")

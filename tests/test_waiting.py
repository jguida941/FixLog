"""FixLog waits and asks again when GitHub is briefly unavailable or its search limit is used up, and only then."""

from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from fixlog.github import GitHub
from fixlog.model import Problem
from tests.test_recorded import RECORDED

PATH = "/repos/octo/compass/issues/4"
SEARCH_PATH = "/search/issues?q=repo%3Aocto%2Fcompass+is%3Aissue&per_page=100&page=1"


def failure(status, headers=()):
    message = Message()
    for name, value in dict(headers).items():
        message[name] = value
    return HTTPError("https://api.github.com/x", status, "do-not-print", message, io.BytesIO())


def recorded_failure(name, status=None):
    return failure(status or RECORDED[name]["status"], RECORDED[name]["headers"])


def answer():
    response = io.BytesIO(json.dumps({"number": 4}).encode())
    response.headers = Message()
    return response


class Waiting(unittest.TestCase):
    def read(self, *responses, path=PATH):
        """Ask GitHub for one path. The result has the answer or the message, the waits in seconds and the printed lines."""
        api, stdout, stderr = GitHub(), io.StringIO(), io.StringIO()
        with (
            patch.object(api._client, "open", side_effect=responses) as opened,
            patch("fixlog.github.time.sleep") as sleep,
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            try:
                result, _ = api.get(path)
            except Problem as problem:
                result = str(problem)
        self.assertEqual(opened.call_count, len(responses))
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn("do-not-print", f"{result}{stderr.getvalue()}")
        waits = [call.args[0] for call in sleep.call_args_list]
        return result, waits, stderr.getvalue().splitlines()

    def test_a_brief_outage_is_waited_out(self):
        for status in (502, 503, 504):
            with self.subTest(status=status):
                self.assertEqual(
                    self.read(failure(status), failure(status), answer()),
                    (
                        {"number": 4},
                        [2, 6],
                        [
                            f"GitHub returned HTTP {status} for octo/compass/issues/4. "
                            f"Trying again in {seconds} seconds."
                            for seconds in (2, 6)
                        ],
                    ),
                )

    def test_a_longer_outage_stops_the_command_as_before(self):
        result, waits, _ = self.read(*[failure(503) for _ in range(3)])
        self.assertIn("GitHub returned HTTP 503 for octo/compass/issues/4", result)
        for artifact in (
            f"octo/compass/commits/{'a' * 40}/pulls",
            "octo/compass/pulls/9/commits",
        ):
            result, _, _ = self.read(
                *[failure(503) for _ in range(3)], path=f"/repos/{artifact}?per_page=100&page=1"
            )
            self.assertIn(f"GitHub returned HTTP 503 for {artifact}", result)
        self.assertEqual(waits, [2, 6])

    def test_a_used_up_search_limit_is_waited_out_for_a_minute(self):
        for status in (403, 429):
            with self.subTest(status=status):
                self.assertEqual(
                    self.read(
                        recorded_failure("search limit used up", status), answer(), path=SEARCH_PATH
                    ),
                    (
                        {"number": 4},
                        [60],
                        [
                            "GitHub's search limit is used up (reading octo/compass). "
                            "Trying again in 60 seconds."
                        ],
                    ),
                )

    def test_a_search_limit_that_stays_used_up_stops_the_command(self):
        used_up = [recorded_failure("search limit used up") for _ in range(2)]
        result, waits, _ = self.read(*used_up, path=SEARCH_PATH)
        self.assertIn("request limit is used up (reading octo/compass)", result)
        self.assertEqual(waits, [60])

    def test_an_outage_and_the_search_limit_have_their_own_waits(self):
        result, waits, _ = self.read(
            failure(502),
            recorded_failure("search limit used up"),
            failure(502),
            answer(),
            path=SEARCH_PATH,
        )
        self.assertEqual((result, waits), ({"number": 4}, [2, 60, 6]))

    def test_every_request_has_waits_of_its_own(self):
        used_up = [recorded_failure("search limit used up") for _ in range(3)]
        api = GitHub()
        with (
            patch.object(
                api._client,
                "open",
                side_effect=[used_up[0], answer(), used_up[1], failure(502), answer()],
            ),
            patch("fixlog.github.time.sleep") as sleep,
            redirect_stderr(io.StringIO()),
        ):
            api.get(SEARCH_PATH)
            api.get(SEARCH_PATH)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [60, 60, 2])

    def test_any_other_failure_stops_at_once(self):
        for problem in (
            *map(failure, (301, 400, 401, 403, 404, 410, 422, 429, 500, 501)),
            failure(403, {"X-RateLimit-Remaining": "7", "X-RateLimit-Resource": "search"}),
            recorded_failure("anonymous limit used up"),
            recorded_failure("anonymous limit used up", 429),
            OSError("do-not-print"),
        ):
            with self.subTest(problem=repr(problem)):
                result, waits, lines = self.read(problem)
                self.assertIsInstance(result, str)
                self.assertEqual((waits, lines), ([], []))


if __name__ == "__main__":
    unittest.main()

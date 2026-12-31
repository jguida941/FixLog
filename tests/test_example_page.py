"""The example page and its charts are what Fixlog writes from the saved records, below a note that says what it is."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from fixlog.cli import main

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "gvanrossum-mypy"


class ExamplePage(unittest.TestCase):
    def setUp(self):
        self.page = (EXAMPLE / "README.md").read_text(encoding="utf-8")
        self.records = json.loads((EXAMPLE / "data/records.json").read_text(encoding="utf-8"))

    def test_below_the_note_stands_exactly_what_fixlog_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "log"
            shutil.copytree(EXAMPLE, log, ignore=shutil.ignore_patterns("README.md"))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--root", str(log), "build"]), 0)
            written = (log / "README.md").read_text(encoding="utf-8")
            data, written_data = [
                {path.name: path.read_bytes() for path in (folder / "data").iterdir()}
                for folder in (EXAMPLE, log)
            ]
        self.assertEqual(data, written_data)
        self.assertTrue(self.page.endswith("\n\n" + written))
        note = self.page.removesuffix(written)
        self.assertTrue(all(line.startswith(">") for line in note.rstrip().splitlines()))

    def test_the_note_comes_first_and_says_what_the_page_is_not(self):
        note, _, _ = self.page.partition("\n\n")
        for text in [
            "not Guido van Rossum's own page",
            "it isn't an endorsement",
            "from public GitHub records",
            f"in one run on {self.records['checked']} (UTC)",
            "No schedule updates it",
            "It isn't a list of all Guido's fixes",
        ]:
            with self.subTest(text=text):
                self.assertIn(text, note)

    def test_nobody_added_or_hid_an_entry(self):
        settings = json.loads((EXAMPLE / "fixlog.json").read_text(encoding="utf-8"))
        self.assertEqual((settings["entries"], settings["exclude"]), ([], []))


if __name__ == "__main__":
    unittest.main()

"""Settings from the workflow file of a log.

On GitHub, the Fixlog workflow hands over the values that stand under "with:". The records keep them, so that a
computer uses the same ones, and keep a fingerprint of the workflow file, so that a computer notices a newer file.
"""

import hashlib
import json
import os
import re

from .model import (
    Problem,
    is_login,
    need,
    need_fields,
    normalize_github_login,
    normalize_repository_name,
    validate_saved_records,
    validated_config,
)
from .themes import COLOR_SETTINGS

SCHEDULE_OR_VERSION_LINE = re.compile(r"\s*(?:-\s+)?(?:cron|timezone|uses):")


def split_list(text, separators):
    return [part.strip() for part in re.split(separators, text) if part.strip()]


def number_or_text(text):
    """The whole number that the text stands for, or the text as it is, which validated_config refuses."""
    return int(text) if re.fullmatch(r"\s*\d{1,9}\s*", text) else text


def true_false_or_text(text):
    """True or false if the text says so, or the text as it is, which validated_config refuses."""
    return {"true": True, "false": False}.get(text.strip().lower(), text)


# How the text of each value under "with:" becomes the setting of the same name in fixlog.json.
SETTING_PARSERS = {
    "user": normalize_github_login,
    "repositories": lambda text: [
        normalize_repository_name(name) for name in split_list(text, r"[\s,]+")
    ],
    "since": str.strip,
    "bug_labels": lambda text: split_list(text, r"[,\n]"),
    "months": number_or_text,
    "issue_titles": true_false_or_text,
    "skip_if_all_commits_by_others": true_false_or_text,
    "layout": lambda text: text.strip().lower(),
    "charts": true_false_or_text,
    "theme": lambda text: text.strip().lower(),
    **dict.fromkeys(COLOR_SETTINGS, str.strip),
}

# A setting whose whole value YAML takes for a comment, since it starts with the # of a color and has no quotes.
COLOR_WITHOUT_QUOTES = re.compile(
    r"\s*(\w+):\s+(#(?:[0-9a-f]{3}){1,2}(?: *, *#?\w+)*)\s*(?:#.*)?", re.IGNORECASE
)


def fingerprint(workflow_file):
    """A hash of the workflow file without its schedule and versions, since a new one of those isn't a new setting."""
    lines = workflow_file.read_text(encoding="utf-8").splitlines()
    settings_text = "\n".join(
        line.rstrip() for line in lines if not SCHEDULE_OR_VERSION_LINE.match(line)
    )
    return hashlib.sha256(settings_text.encode()).hexdigest()


def need_quotes_around_colors(workflow_file, unset_names):
    """Refuse a color that YAML took for a comment. GitHub hands over such a setting as if it weren't there."""
    for line in workflow_file.read_text(encoding="utf-8").splitlines():
        found = COLOR_WITHOUT_QUOTES.fullmatch(line)
        if found and found[1] in unset_names:
            raise Problem(
                f'Put the value of "{found[1]}" in quotes: {found[1]}: "{found[2]}". '
                "Without them, YAML reads the # as the start of a comment."
            )


def workflow_record_from_inputs(root, workflow_inputs):
    """What the records keep of a run on GitHub: the workflow file, the account that owns the log, and the values set."""
    input_texts = {
        name: text for name, text in json.loads(workflow_inputs).items() if text not in ("", None)
    }
    for name in input_texts:
        need(name in SETTING_PARSERS, f'The workflow sets "{name}", which isn\'t a Fixlog setting.')
    path = os.environ["GITHUB_WORKFLOW_REF"].split("@")[0].split("/", 2)[2]
    need_quotes_around_colors(root / path, {"theme", *COLOR_SETTINGS} - input_texts.keys())
    return {
        "path": path,
        "fingerprint": fingerprint(root / path),
        "owner": os.environ["GITHUB_REPOSITORY_OWNER"].lower(),
        "values": {name: SETTING_PARSERS[name](text) for name, text in input_texts.items()},
    }


def saved_workflow_record(root, records):
    """What GitHub's last run left in the records, or None if it left nothing or its workflow file is gone."""
    workflow_record = (records or {}).get("workflow")
    if workflow_record is None:
        return None
    need_fields(workflow_record, ("path", "fingerprint", "owner", "values"))
    path, values = workflow_record["path"], workflow_record["values"]
    need(
        isinstance(path, str)
        and re.fullmatch(r"\.github/workflows/[^/\\]+\.ya?ml", path)
        and is_login(workflow_record["owner"])
        and isinstance(values, dict)
        and set(values) <= set(SETTING_PARSERS),
        "Invalid saved workflow settings.",
    )
    if not (root / path).is_file():
        return None
    need(
        fingerprint(root / path) == workflow_record["fingerprint"],
        f"{path} has changed since the run on GitHub that made these records. "
        "Push it, let GitHub run it and pull the result.",
    )
    return workflow_record


def settings_in_force(root, fixlog_json, records):
    """Return the checked configuration, and what the records keep of the workflow (None without one).

    The action always sets FIXLOG_WORKFLOW_INPUTS, and leaves it empty if the workflow hands over nothing.
    """
    workflow_inputs = os.environ.get("FIXLOG_WORKFLOW_INPUTS")
    if workflow_inputs is None:
        workflow_record = saved_workflow_record(root, records)
    else:
        workflow_record = (
            workflow_record_from_inputs(root, workflow_inputs) if workflow_inputs else None
        )
    config = (
        {"version": 1, "entries": [], "exclude": []} if fixlog_json is None else dict(fixlog_json)
    )
    if workflow_record:
        for name, value in workflow_record["values"].items():
            need(
                config.setdefault(name, value) == value,
                f'"{name}" has one value in '
                f"{workflow_record['path']} and another in fixlog.json. Keep the right one and delete the other.",
            )
        config.setdefault("user", workflow_record["owner"])
        config.setdefault("repositories", [workflow_record["owner"] + "/*"])
    missing = " and ".join(f'"{name}"' for name in ("user", "repositories") if name not in config)
    advice = "let GitHub run it once and pull the result."
    if missing and workflow_inputs is None and records is not None:
        try:
            validate_saved_records(records, before_sync=True)
        except Problem as exc:
            advice = f"Fixlog can't read their copy in the records. {exc}"
    need(
        not missing,
        (
            "There is no fixlog.json here."
            if fixlog_json is None
            else f"fixlog.json has no {missing}."
        )
        + " If a workflow file holds the settings, "
        + advice
        + (
            " If not, create fixlog.json with fixlog init, or by hand as GUIDE.md shows."
            if fixlog_json is None
            else ""
        ),
    )
    return validated_config(config), workflow_record

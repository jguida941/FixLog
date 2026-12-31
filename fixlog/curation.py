"""The changes that the add and exclude commands make to the settings, without asking GitHub."""

from copy import deepcopy
import re

from .model import (
    credited_changes,
    entry_subject,
    visible_entries,
    need,
    neutral_title,
    need_tracked_ref,
    ref_parts,
    tests_in_earlier_format,
    validated_config,
    validated_test_path,
)

GITHUB_LINK = re.compile(r"https://github\.com/([^/]+/[^/]+)/(issues|pull|commit)/([^/]+)(?:/)?\Z")
KIND_BY_LINK_PART = {"issues": "#", "pull": "!", "commit": "@"}
DETAILS = ("title", "description", "category", "featured")
RELATIONS = ("full", "partial", "reference")


def ref_from_argument(text, sources, kinds="#!@"):
    """The ID that a command's argument names, as an ID or as a GitHub link."""
    text = text.lower()
    match = GITHUB_LINK.fullmatch(text)
    if match:
        text = match[1] + KIND_BY_LINK_PART[match[2]] + match[3]
    return need_tracked_ref(text, sources, kinds)


def config_after_exclude(config, args):
    """The settings with the named issue or change excluded, or with its exclusion undone."""
    config = deepcopy(config)
    ref, excluded_refs = ref_from_argument(args.target, config["repositories"]), config["exclude"]
    if args.undo and ref in excluded_refs:
        excluded_refs.remove(ref)
    elif not args.undo and ref not in excluded_refs:
        excluded_refs.append(ref)
        excluded_refs.sort()
    return validated_config(config)


def config_after_add(config, args, snapshot):
    """The settings with what the command says about one issue or change. Only --test needs a snapshot."""
    config = deepcopy(config)
    issue_or_change = ref_from_argument(args.target, config["repositories"])
    need(
        issue_or_change not in config["exclude"],
        "Restore the excluded subject with 'fixlog exclude TARGET --undo' before editing it.",
    )
    entry = next(
        (entry for entry in config["entries"] if entry_subject(entry) == issue_or_change), None
    )
    if entry is None:
        shown_entries = visible_entries(config, snapshot) if snapshot else ()
        title = args.title
        if title is None and issue_or_change in map(entry_subject, shown_entries):
            title = neutral_title(issue_or_change)
        need(title is not None, "A new entry needs an explicit --title.")
        entry = {
            "issue" if ref_parts(issue_or_change)[1] == "#" else "change": issue_or_change,
            "title": title,
            "implementations": [],
        }
        config["entries"].append(entry)
    for name in DETAILS:
        if getattr(args, name) is not None:
            entry[name] = getattr(args, name)
    requested_relations = {}
    for relation in RELATIONS:
        for value in getattr(args, relation):
            change = ref_from_argument(value, config["repositories"], "!@")
            need(
                requested_relations.setdefault(change, relation) == relation,
                "Conflicting implementation relationships in one command.",
            )
    links = {link["ref"]: link for link in entry["implementations"]}
    for change, relation in requested_relations.items():
        links.setdefault(change, {"ref": change})["relation"] = relation
    if len(links) > len(entry["implementations"]):
        entry["implementations"] = [links[change] for change in sorted(links)]
    if args.test:
        shown_entry = next(
            shown_entry
            for shown_entry in visible_entries(config, snapshot)
            if entry_subject(shown_entry) == issue_or_change
        )
        link_tests(
            entry,
            {validated_test_path(value) for value in args.test},
            requested_relations,
            dict(credited_changes(shown_entry, snapshot)),
        )
    return validated_config(config)


def link_tests(entry, test_paths, requested_relations, facts_by_credited_change):
    """Add test paths to an entry, at the revision of the one credited change that they belong to."""

    def requested_as(relation):
        return [
            change for change, requested in requested_relations.items() if requested == relation
        ]

    # A reference is no fix, so naming one says nothing about the test.
    tested_changes = (
        requested_as("full") or requested_as("partial") or list(facts_by_credited_change)
    )
    need(
        len(tested_changes) == 1 and tested_changes[0] in facts_by_credited_change,
        "Name the one credited change this test belongs to in the same command, "
        "such as --full owner/repo!7 --test PATH. If none is credited yet, sync first.",
    )
    (change,) = tested_changes
    test_source = {"change": change, "revision": facts_by_credited_change[change]["sha"]}
    existing_test_source = entry.get("test_source", test_source)
    change_already_tested = existing_test_source["change"]
    need(
        existing_test_source == test_source
        or change_already_tested not in facts_by_credited_change
        or facts_by_credited_change[change_already_tested]["sha"]
        != existing_test_source["revision"],
        f"This record already links tests for {change_already_tested}; it can hold tests for one change.",
    )
    tests_of_other_changes = []
    paths_in_earlier_format = set()
    for regression_test, (tested_change, revision, path) in zip(
        entry.get("regression_tests", []), tests_in_earlier_format(entry)
    ):
        if {"change": tested_change, "revision": revision} == test_source:
            paths_in_earlier_format.add(path)
        elif path not in test_paths:
            tests_of_other_changes.append(regression_test)
    entry.pop("regression_tests", None)
    if tests_of_other_changes:
        entry["regression_tests"] = tests_of_other_changes
    # A pull request and its merge commit are one change, so tests of either stay when the other becomes the fix.
    same_revision = existing_test_source["revision"] == test_source["revision"]
    paths_already_linked = entry.get("tests", []) if same_revision else []
    entry["tests"] = sorted(test_paths.union(paths_in_earlier_format, paths_already_linked))
    entry["test_source"] = test_source

#!/usr/bin/env python3
"""Build a local engineering review evidence packet."""

import argparse
import csv
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

from assessment import ASSESSMENT_SCHEMA, validate_assessment
from blind import blind_packets
from category_scenario import build_category_scenario, category_scenario_scorecard
from evidence import (
    ROLES, SCHEMA, SOURCES, STATES, collect, day, mapping, read_json, require, sequence, text, web_url,
)
from report import category_scenario_html, communication, comparison_html, goals, inventory, scorecard_html, self_assessment
from rubric import compare_scorecards, fingerprint, load_guide, load_weights, make_scorecard


def write_atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}-", delete=False,
    ) as output:
        temp = Path(output.name)
        try:
            output.write(value)
            output.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def json_document(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def init_case(args):
    start, end = day(args.start, "start"), day(args.end, "end")
    require(start <= end, "Start must be on or before the end")
    subject = {key: text(value, key) for key, value in
               (("id", args.id), ("name", args.name), ("role_family", args.role_family))}
    args.directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    config = {
        "version": SCHEMA, "subject": subject, "period": {"start": args.start, "end": args.end},
        "identity": {"git_authors": [], "git_reviewers": []}, "repos": [], "jira": [], "notes": ["evidence.json"],
    }
    assessment = {"version": ASSESSMENT_SCHEMA, "attribution": {}, "overall": {},
                  "categories": {}, "goals": [], "sections": []}
    write_atomic(args.directory / "review.json", json_document(config))
    write_atomic(args.directory / "evidence.json", json_document([]))
    write_atomic(args.directory / "assessment.json", json_document(assessment))
    print(args.directory)


def collect_case(args):
    bundle = collect(args.config)
    write_atomic(args.output, json_document(bundle))
    print(f"{len(bundle['records'])} evidence records → {args.output}")


def versioned(path, label):
    data = mapping(read_json(path), label)
    require(data.get("version") == SCHEMA, f"{path}: unsupported {label} version")
    return data


def profile_fields(data):
    subject = mapping(data.get("subject"), "subject")
    for key in ("id", "name", "role_family"):
        text(subject.get(key), f"subject {key}")
    if "role" in subject:
        text(subject["role"], "subject role")
    period = mapping(data.get("period"), "period")
    require(day(period.get("start"), "period start") <= day(period.get("end"), "period end"), "Invalid review period")


def read_bundle(path):
    bundle = versioned(path, "evidence bundle")
    profile_fields(bundle)
    found = set()
    sequence(bundle.get("sources"), "sources")
    for value in sequence(bundle.get("records"), "evidence records"):
        row = mapping(value, "evidence row")
        key = text(row.get("id"), "evidence ID")
        require(key not in found, f"Duplicate evidence ID: {key}")
        found.add(key)
        require(text(row.get("source"), key) in SOURCES and text(row.get("state"), key) in STATES
                and text(row.get("role"), key) in ROLES, f"Unknown source, state or role for {key}")
        day(row.get("date"), f"{key} date")
        text(row.get("title"), f"{key} title")
        web_url(row.get("url"), f"{key} source URL")
        for link in sequence(row.get("references", []), f"{key} references"):
            web_url(mapping(link, "reference").get("url"), f"{key} reference URL")
    return bundle


def build_case(args):
    bundle = read_bundle(args.bundle)
    guide = load_guide(args.rubric)
    weights = load_weights(guide, args.weights)
    assessment = validate_assessment(read_json(args.assessment), bundle, guide)
    card = make_scorecard(bundle, assessment, guide, weights)
    records = {row["id"]: row for row in bundle["records"]}
    reports = {
        "inventory.md": inventory(bundle),
        "communication.md": communication(bundle),
        "goals.md": goals(bundle, assessment, records),
        "self-assessment.md": self_assessment(bundle, assessment, records, guide),
        "scorecard.html": scorecard_html(card),
        "scorecard.json": json_document(card),
    }
    for filename, content in reports.items():
        write_atomic(args.output / filename, content)
    print(f"{len(reports)} review files → {args.output}")


def read_scorecard(path):
    card = versioned(path, "scorecard")
    profile_fields(card)
    for field in ("guide", "model", "overall", "categories"):
        mapping(card.get(field), f"scorecard {field}")
    if "baseline_period" in card:
        baseline = mapping(card["baseline_period"], "Baseline period")
        require(day(card["period"]["start"], "Evidence start") <= day(baseline.get("start"), "Baseline start")
                <= day(baseline.get("end"), "Baseline end") <= day(card["period"]["end"], "Evidence end"),
                "Evidence period must include the baseline review period")
    guide = card["guide"]["criteria"]
    for category, item in card["categories"].items():
        picked = mapping(item, category).get("grade")
        require(category in guide and (picked is None or isinstance(picked, str) and picked in guide[category]["descriptions"]),
                f"{path}: invalid category or grade for {category}")
    return card


def scorecard_link(path, output):
    report_path = path.with_suffix(".html")
    if report_path.is_file():
        relative = Path(os.path.relpath(report_path.resolve(), output.resolve()))
        return quote(relative.as_posix())
    return None


def apply_cohort_changes(scorecards, change_paths):
    baseline = {card["subject"]["id"]: card for card in scorecards}
    changes = {}
    period = None
    for path in change_paths:
        raw = versioned(path, "category scenario")
        subject = text(raw.get("subject_id"), "Scenario subject ID")
        require(subject in baseline, f"{path}: no baseline scorecard for {subject}")
        require(subject not in changes, f"{path}: duplicate category scenario for {subject}")
        scenario = build_category_scenario(baseline[subject], raw)
        window = scenario["scenario_period"]
        require(period is None or period == window, "Use the same evidence window for all category scenarios")
        period = window
        changes[subject] = scenario
    return [category_scenario_scorecard(card, period, changes.get(card["subject"]["id"], {}))
            for card in scorecards]


def compare_cases(args):
    baseline_cards = [read_scorecard(path) for path in args.scorecards]
    scorecards = baseline_cards
    comparison_path = args.output / "comparison.json"
    if args.category_changes:
        if comparison_path.exists():
            require("baseline_period" in mapping(read_json(comparison_path), "Existing comparison"),
                    "Use a separate output directory for the extended evidence stack")
        scorecards = apply_cohort_changes(scorecards, args.category_changes)
    comparison = compare_scorecards(scorecards, delivered_scope=args.delivered_scope or bool(args.category_changes))
    baseline_links = {card["subject"]["id"]: scorecard_link(path, args.output)
                      for path, card in zip(args.scorecards, baseline_cards)}
    scorecard_links = baseline_links.copy()
    reports = {}
    if args.category_changes:
        comparison["baseline"] = compare_scorecards(baseline_cards, delivered_scope=True)
        for path, card in zip(args.scorecards, scorecards):
            directory = args.output / "scorecards" / fingerprint([card, str(path.resolve())])[:20]
            reports[directory / "scorecard.json"] = json_document(card)
            reports[directory / "scorecard.html"] = scorecard_html(
                card, baseline_link=scorecard_link(path, directory))
            scorecard_links[card["subject"]["id"]] = (directory / "scorecard.html").relative_to(args.output).as_posix()
    page = comparison_html(comparison, scorecard_links=scorecard_links, manager_cards=scorecards,
                           baseline_links=baseline_links, baseline_cards=baseline_cards if args.category_changes else ())
    for path, content in reports.items():
        write_atomic(path, content)
    write_atomic(args.output / "comparison.html", page)
    write_atomic(comparison_path, json_document(comparison))
    print(f"{len(scorecards)} profiles compared → {args.output}")


def run_category_scenario(args):
    card = read_scorecard(args.scorecard)
    scenario = build_category_scenario(card, versioned(args.changes, "category scenario"))
    inputs = {path.resolve() for path in (args.scorecard, args.scorecard.with_suffix(".html"), args.changes)}
    html = args.output / "category-scenario.html"
    data = args.output / "category-scenario.json"
    require(not inputs.intersection({html.resolve(), data.resolve()}), "Scenario outputs must be separate from the inputs")
    rendered = category_scenario_html(scenario, baseline_link=scorecard_link(args.scorecard, args.output))
    write_atomic(html, rendered)
    write_atomic(data, json_document(scenario))
    print(f"{len(scenario['categories'])} scenario categories → {args.output}")


def blind_cases(args):
    require(not args.key.resolve().is_relative_to(args.output.resolve()),
            "Keep the identity key outside the blind packet directory")
    cards = [versioned(path, "scorecard") for path in args.scorecards]
    for card in cards:
        profile_fields(card)
        require(card["period"] == cards[0]["period"], "Review scorecards from the same period")
    raw = mapping(read_json(args.aliases), "Name aliases") if args.aliases else {}
    aliases = {text(name, "Canonical name"): [text(value, "Name alias") for value in sequence(values, name)]
               for name, values in raw.items()}
    packets, key = blind_packets(cards, aliases)
    packet_id = fingerprint(packets)
    write_atomic(args.output / "evidence.json", json_document({"packet_id": packet_id, "period": cards[0]["period"],
                                                               "cases": packets}))
    write_atomic(args.key, json_document({"packet_id": packet_id, "cases": key}))
    print(f"{len(packets)} blind evidence packets → {args.output}")


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="initialize a new local review directory")
    init.add_argument("directory", type=Path)
    for field in ("id", "name", "role-family", "start", "end"):
        init.add_argument(f"--{field}", required=True)
    init.set_defaults(handler=init_case)

    gather = commands.add_parser("collect", help="collect local Git, Jira CSV and curated evidence")
    gather.add_argument("config", type=Path)
    gather.add_argument("--output", required=True, type=Path)
    gather.set_defaults(handler=collect_case)

    build = commands.add_parser("build", help="render review drafts and a scorecard from reviewed evidence")
    build.add_argument("bundle", type=Path)
    build.add_argument("assessment", type=Path)
    build.add_argument("--rubric", required=True, type=Path, help="Mozilla CLG CSV supplied for this review")
    build.add_argument("--weights", type=Path, help="optional JSON weight profiles")
    build.add_argument("--output", required=True, type=Path)
    build.set_defaults(handler=build_case)

    compare = commands.add_parser("compare", help="compare scorecards built with the same rubric, period and role family")
    compare.add_argument("scorecards", nargs="+", type=Path)
    compare.add_argument("--output", required=True, type=Path)
    compare.add_argument("--delivered-scope", action="store_true",
                         help="include the experimental delivered-scope scale and evidence gap comparison")
    compare.add_argument("--category-changes", nargs="+", type=Path,
                         help="apply evidence-linked category scenario inputs to a separate cohort stack")
    compare.set_defaults(handler=compare_cases)

    scenario = commands.add_parser("scenario", help="compare evidence-linked category grades with a baseline scorecard")
    scenario.add_argument("scorecard", type=Path)
    scenario.add_argument("changes", type=Path, help="JSON with the scenario period, category grades and evidence links")
    scenario.add_argument("--output", required=True, type=Path)
    scenario.set_defaults(handler=run_category_scenario)

    blind = commands.add_parser("blind", help="prepare identity-masked evidence without prior grades or scores")
    blind.add_argument("scorecards", nargs="+", type=Path)
    blind.add_argument("--output", required=True, type=Path)
    blind.add_argument("--key", required=True, type=Path)
    blind.add_argument("--aliases", type=Path, help="optional JSON mapping names to handles and alternate names")
    blind.set_defaults(handler=blind_cases)
    return cli


def main(argv=None):
    cli = parser()
    arguments = cli.parse_args(argv)
    try:
        arguments.handler(arguments)
    except (ValueError, OSError, KeyError, TypeError, csv.Error) as error:
        cli.error(str(error))


if __name__ == "__main__":
    main()

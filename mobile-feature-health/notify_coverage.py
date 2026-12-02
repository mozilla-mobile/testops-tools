#!/usr/bin/env python3
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

"""Post the iOS unit-test coverage to Slack, with the change since the previous run.

Reads site/data/coverage.json, which collect.py just wrote: the feature-code and shared-code line coverage, each with
its change since the previous run in the trend. Run by the dashboard workflow when it notices a new coverage run.

Needs SLACK_WEBHOOK_URL (an incoming webhook for the channel). Percentages and line counts only.

Usage:
    python notify_coverage.py --dry-run             # print the Slack payload instead of posting it
    python notify_coverage.py --data-dir site/data
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DASHBOARD = "https://mte-mobile-feature-health.quick.mozilla.cloud/#coverage"
DASHBOARD_NAME = "Firefox Mobile — Feature Health"   # the dashboard's title
# What each column counts, with an example: the same number of short lines in both, so the columns stay aligned
# (a line over ~26 characters wraps in Slack's two-column fields).
DESC_FEATURES = ["Code mapped to features", "e.g. tab tray, bookmarks"]
DESC_SHARED = ["Used by other features", "e.g. routing, Redux, theme"]


def pct(executable, covered):
    return 100 * covered / executable if executable else None


def fmt_change(now, before):
    """":large_green_circle: *▲ +0.4 pts*" (up), red for down, white for under 0.05 pts. Slack can't colour text."""
    if now is None or before is None:
        return ""
    d = now - before
    if d >= 0.05:
        return f":large_green_circle: *▲ +{d:.1f} pts*"
    if d <= -0.05:
        return f":red_circle: *▼ −{abs(d):.1f} pts*"
    return ":white_circle: *= no change*"


def run_date(entry):
    """"Nov 25" from the run's finish date."""
    import datetime

    day = (entry["build"].get("finished_at") or "")[:10]
    try:
        return datetime.date.fromisoformat(day).strftime("%b %-d")
    except ValueError:
        return day


def build_message(coverage):
    ios = coverage["platforms"]["ios"]
    history = ios.get("history") or []
    latest = history[0] if history else {"build": ios["build"], "totals": ios["totals"]}
    previous = history[1] if len(history) > 1 else None

    def total_line(label, key, what):
        t = latest["totals"][key]
        now = pct(t["executable"], t["covered"])
        if now is None:
            return f"*{label}:* no lines"
        # Always the same three lines, so every message reads the same way.
        if previous:
            p = previous["totals"][key]
            change = f"{fmt_change(now, pct(p['executable'], p['covered']))} since {run_date(previous)}"
        else:
            change = "– no previous run to compare"
        # Short lines, the description on its own line, the same length in both columns: a longer line wraps in
        # Slack's two-column fields and the columns no longer line up.
        desc = "\n".join(f"_{line}_" for line in what)
        return f"*{label}: {now:.1f}%*\n{desc}\n{t['covered']:,} of {t['executable']:,} lines\n{change}"

    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"iOS unit-test coverage · {run_date(latest)}"}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": total_line("Feature code", "features", DESC_FEATURES)},
            {"type": "mrkdwn", "text": total_line("Shared code", "shared", DESC_SHARED)}]},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"<{DASHBOARD}|{DASHBOARD_NAME} › iOS unit test coverage>"}]},
    ]
    t = latest["totals"]["features"]
    return {"text": f"iOS unit-test coverage: {pct(t['executable'], t['covered']):.1f}% of feature code", "blocks": blocks}


def post(webhook, payload):
    import requests

    r = requests.post(webhook, json=payload, timeout=30)
    r.raise_for_status()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", default=os.path.join(HERE, "site", "data"))
    parser.add_argument("--dry-run", action="store_true", help="print the payload instead of posting it")
    args = parser.parse_args(argv)

    with open(os.path.join(args.data_dir, "coverage.json")) as f:
        coverage = json.load(f)
    payload = build_message(coverage)
    webhook = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    if args.dry_run or not webhook:
        if not webhook and not args.dry_run:
            print("SLACK_WEBHOOK_URL not set: printing the message instead of posting it.", file=sys.stderr)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    post(webhook, payload)
    print(f"Posted: {payload['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

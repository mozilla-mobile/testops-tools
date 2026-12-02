# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

"""Tests for notify_coverage.py on a synthetic coverage.json. No network."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import collect_coverage  # noqa: E402
import notify_coverage  # noqa: E402

def run(number, date, features, shared=(1000, 500)):
    totals = {"executable": sum(e for k, (e, c) in features.items() if k.startswith("L1:")),
              "covered": sum(c for k, (e, c) in features.items() if k.startswith("L1:"))}
    return {"build": {"number": number, "url": f"https://app.bitrise.io/build/{number}", "branch": "main",
                      "finished_at": f"{date}T10:00:00Z"},
            "totals": {"features": totals, "shared": {"executable": shared[0], "covered": shared[1]}},
            "features": features}


LATEST = run(81400, "2026-12-01", {"L1:TABS": [1000, 600], "TABS.TRAY": [1000, 600], "L1:LIB": [500, 200],
                                   "LIB.BMK": [500, 200], "BRW.FIND": [50, 50], "SHARED.UI": [800, 700]},
             shared=(1000, 520))
PREVIOUS = run(81353, "2026-11-25", {"L1:TABS": [1000, 550], "TABS.TRAY": [1000, 550], "L1:LIB": [500, 250],
                                     "LIB.BMK": [500, 250], "BRW.FIND": [50, 10], "SHARED.UI": [800, 100]})


def coverage(history):
    return {"platforms": {"ios": {"build": history[0]["build"], "totals": history[0]["totals"], "history": history}}}


class MessageTest(unittest.TestCase):
    def text(self, payload):
        return json.dumps(payload, ensure_ascii=False)

    def test_totals_with_change_since_the_previous_run(self):
        t = self.text(notify_coverage.build_message(coverage([LATEST, PREVIOUS])))
        self.assertIn("iOS unit-test coverage · Dec 1", t)
        self.assertIn("Feature code: 53.3%", t)                       # 800 of 1,500
        self.assertIn("800 of 1,500 lines\\n", t)                    # no description after it: keeps columns aligned
        self.assertIn(":white_circle: *= no change* since Nov 25", t)
        self.assertIn("Shared code: 52.0%", t)
        self.assertIn(":large_green_circle: *▲ +2.0 pts* since Nov 25", t)

    def test_no_bitrise_details_or_features(self):
        t = self.text(notify_coverage.build_message(coverage([LATEST, PREVIOUS])))
        for word in ("Bitrise", "81400", "81353", "app.bitrise.io", "TABS.TRAY", "main"):
            self.assertNotIn(word, t)
        self.assertIn("mte-mobile-feature-health.quick.mozilla.cloud/#coverage|Firefox Mobile — Feature Health › iOS unit test coverage>", t)

    def test_first_run_keeps_the_same_lines(self):
        payload = notify_coverage.build_message(coverage([LATEST]))
        fields = payload["blocks"][1]["fields"]
        self.assertTrue(all(f["text"].count("\n") == 4 for f in fields))      # same five lines as usual
        self.assertIn("– no previous run to compare", fields[0]["text"])

    def test_descriptions_line_up(self):
        a, b = notify_coverage.DESC_FEATURES, notify_coverage.DESC_SHARED
        self.assertEqual(len(a), len(b))                                    # same number of lines in both columns
        self.assertTrue(all(len(line) <= 26 for line in a + b))            # none wraps

    def test_down_is_red(self):
        before = run(1, "2026-11-25", dict(LATEST["features"]), shared=(1000, 600))
        t = self.text(notify_coverage.build_message(coverage([LATEST, before])))
        self.assertIn(":red_circle: *▼ −8.0 pts* since Nov 25", t)       # shared 60.0% → 52.0%

    def test_dry_run_prints_and_never_posts(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "coverage.json"), "w") as f:
                json.dump(coverage([LATEST, PREVIOUS]), f)
            out = io.StringIO()
            with mock.patch.object(notify_coverage, "post") as post, \
                    mock.patch.dict(os.environ, {"SLACK_WEBHOOK_URL": "https://hooks.example/x"}), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(notify_coverage.main(["--data-dir", tmp, "--dry-run"]), 0)
            post.assert_not_called()
            self.assertIn('"blocks"', out.getvalue())


class LatestBuildTest(unittest.TestCase):
    def test_newest_finished_build_with_the_artifact(self):
        builds = {"data": [{"slug": "a", "build_number": 3, "finished_at": None},
                           {"slug": "b", "build_number": 2, "finished_at": "x"},
                           {"slug": "c", "build_number": 1, "finished_at": "x"}]}
        arts = {"b": {"data": [{"title": "other.json"}]},
                "c": {"data": [{"title": collect_coverage.ARTIFACT}]}}

        def fake_get(path, token, params=None):
            if path.endswith("/builds"):
                return builds
            return arts[path.split("/builds/")[1].split("/")[0]]

        with mock.patch.object(collect_coverage, "_get", side_effect=fake_get):
            self.assertEqual(collect_coverage.latest_build("t", "app", "main"), 1)


if __name__ == "__main__":
    unittest.main()

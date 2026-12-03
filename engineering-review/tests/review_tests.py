import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL))

from assessment import validate_assessment
from blind import blind_packets
from evidence import collect, curated_record, day
from report import comparison_html, scorecard_html
from rubric import ANCHORS, DEFAULT_WEIGHTS, compare_scorecards, load_guide, load_weights, make_scorecard, score_categories


PERIOD = {"start": "2026-07-01", "end": "2026-12-03"}
SUBJECT = {"id": "engineer-a", "name": "Engineer A", "role_family": "developer-productivity"}
TRACE = {
    "id": "pilot-1", "date": "2026-10-02", "source": "slack", "role": "led", "state": "decision",
    "title": "Pilot ownership", "url": "https://example.com/threads/pilot-1",
    "communication": {"message": "Proposed a staged rollout.", "response": "Both owners agreed.",
                      "change": "The first pilot was scheduled."},
    "references": [{"label": "Decision", "url": "https://example.com/decisions/1"}],
}
LANDING = {
    "id": "pilot-landing", "date": "2026-10-05", "source": "git", "role": "authored",
    "state": "landed", "title": "Landed pilot", "url": "https://example.com/commits/pilot",
}


def pilot_attribution():
    return {
        "title": "Diagnostics pilot",
        "stages": {
            "contribution": {"text": "Engineer A proposed a staged rollout.", "evidence": ["pilot-1"]},
            "decision": {"text": "Both owners agreed to the first pilot.", "evidence": ["pilot-1"]},
            "review": {"gap": "Pre-review guidance is unverified."},
            "outcome": {"text": "The first pilot configuration landed.", "state": "landed",
                        "evidence": ["pilot-landing"]},
        },
    }


def save_json(path, contents):
    path.write_text(json.dumps(contents), encoding="utf-8")


def save_guide(path):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["", *(f"Level {code}" for code in ANCHORS)])
        writer.writerow(["", *ANCHORS])
        writer.writerow(["One Liner", *("Overall scope" for _ in ANCHORS)])
        writer.writerow(["Problems"])
        for category in DEFAULT_WEIGHTS:
            writer.writerow([category, *(f"{category} expectation at {code}" for code in ANCHORS)])


def git(path, *args, env=None):
    return subprocess.run(["git", "-C", str(path), *args], env=env, text=True, encoding="utf-8",
                          capture_output=True, check=True).stdout.strip()


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.case = Path(temp.name)
        self.guide_path = self.case / "guide.csv"
        save_guide(self.guide_path)
        self.guide = load_guide(self.guide_path)
        self.weights = load_weights(self.guide)
        self.bundle = {"version": 1, "subject": SUBJECT, "period": PERIOD, "sources": [], "records": [TRACE]}

    def write_config(self, **overrides):
        path = self.case / "review.json"
        save_json(path, {"version": 1, "subject": SUBJECT, "period": PERIOD, **overrides})
        return path

    def test_git_refs_use_date_author_and_review_credit(self):
        repo = self.case / "repo"
        repo.mkdir()
        git(repo, "init", "--initial-branch=main", "-q")
        git(repo, "config", "user.name", "Engineer A")
        git(repo, "config", "user.email", "a@example.com")

        def commit(message, when, author="Engineer A <a@example.com>", body=None):
            command = ["commit", "--no-gpg-sign", "--allow-empty", "--author", author, "-qm", message]
            if body:
                command.extend(["-m", body])
            git(repo, *command, env={**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})

        commit("Before the window", "2026-06-30T23:55:00-05:00")
        commit("Harness change r=engineer-a", "2026-07-01T00:01:00+09:00", body=(
            "Differential Revision: https://phabricator.example.com/D17"
        ))
        commit("Ship reviewed change r=group,engineer-a", "2026-08-01T12:00:00Z", "Engineer B <b@example.com>")
        commit("Request only r?engineer-a", "2026-08-02T12:00:00Z", "Engineer B <b@example.com>")
        commit("Ship trailer credit", "2026-12-03T23:58:00-05:00", "Engineer B <b@example.com>",
               "Reviewed-by: Engineer A <a@example.com>")
        git(repo, "checkout", "-qb", "draft")
        commit("Draft investigation", "2026-12-03T23:59:00-05:00")
        commit("After the window", "2026-12-04T00:01:00-05:00")

        source = {"name": "product", "path": "repo", "web_url": "https://example.com/product"}
        config = self.write_config(identity={"git_authors": ["a@example.com"],
                                             "git_reviewers": ["engineer-a", "A@example.com"]},
                                   repos=[{**source, "ref": "draft", "kind": "branch"},
                                          {**source, "ref": "main", "kind": "landed-ref"}])
        result = collect(config)
        self.assertEqual([(item["role"], item["state"]) for item in result["records"][:2]],
                         [("authored", "landed"), ("reviewed", "landed")])
        by_title = {row["title"]: row for row in result["records"]}
        self.assertEqual(len(by_title), 4)
        self.assertEqual(by_title["Ship trailer credit"]["role"], "reviewed")
        self.assertEqual(by_title["Draft investigation"]["state"], "draft")
        self.assertEqual(by_title["Harness change r=engineer-a"]["references"][0]["url"],
                         "https://phabricator.example.com/D17")
        self.assertEqual(git(repo, "status", "--short", "--branch"), "## draft")

    def test_jira_preserves_history_signals_without_shipping_or_raw_comments(self):
        with (self.case / "snapshot.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Issue key", "Summary", "Status", "Parent key", "Comment"])
            writer.writerow(["DEMO-2", "Backlog, with comma", "Review", "DEMO-1", "Private raw comment"])
        (self.case / "later.csv").write_text("Issue key,Summary,Status\nDEMO-2,Reviewed work,Done\n", encoding="utf-8")
        source = {"base_url": "https://example.atlassian.net"}
        config = self.write_config(jira=[
            {**source, "path": "snapshot.csv", "as_of": "2026-12-02", "query": "Hierarchy"},
            {**source, "path": "later.csv", "as_of": "2026-12-03", "query": "Changed to Done", "signal": "reached-done"},
        ])
        row, = collect(config)["records"]
        self.assertEqual(row["state"], "tracked")
        self.assertEqual(row["role"], "tracked")
        self.assertEqual(row["date"], "2026-12-03")
        self.assertEqual({item["signal"] for item in row["observations"]}, {"snapshot", "reached-done"})
        self.assertNotIn("Private raw comment", json.dumps(row))
        with self.assertRaisesRegex(ValueError, "primary source"):
            curated_record({**TRACE, "source": "jira", "state": "landed"},
                           day(PERIOD["start"], "start"), day(PERIOD["end"], "end"))

    def test_unknown_references_and_missing_evidence_fail_before_build(self):
        raw = {"version": 1, "categories": {"Communication": {
            "grade": "IC5", "confidence": "moderate", "rationale": "Peers acted on the proposal.", "evidence": ["typo"],
        }}}
        with self.assertRaisesRegex(ValueError, "unknown evidence ID.*typo"):
            validate_assessment(raw, self.bundle, self.guide)
        raw["categories"]["Communication"]["evidence"] = []
        with self.assertRaisesRegex(ValueError, "supply evidence"):
            validate_assessment(raw, self.bundle, self.guide)

    def test_weighted_result_uses_coverage_and_sensitivity(self):
        categories = {category: {
            "grade": "IC5" if category in {"Complexity", "Domain Expertise", "Communication"} else "IC4",
        } for category in DEFAULT_WEIGHTS if category != "Diversity, Equity & Inclusion"}
        scores = {name: score_categories(categories, weights, 85) for name, weights in self.weights["profiles"].items()}
        self.assertEqual([item["score"] for item in scores.values()], [687, 694, 682])
        baseline = scores["General IC"]
        self.assertEqual((baseline["coverage"], baseline["band"], baseline["low"], baseline["high"]),
                         (97, "IC4", 677, 697))
        sparse = score_categories({"Domain Expertise": {"grade": "IC8"}},
                                  self.weights["profiles"]["General IC"], 85)
        self.assertEqual(sparse["coverage"], 14)
        self.assertFalse(sparse["rankable"])
        self.assertIsNone(sparse["band"])

    def test_new_grades_require_checked_attribution_and_sourced_outcomes(self):
        trace = pilot_attribution()
        grade = {"grade": "IC3", "confidence": "moderate", "rationale": "Scoped the rollout.",
                 "evidence": ["pilot-1"]}
        raw = {"version": 2, "overall": grade, "attribution": {"pilot": trace}}
        bundle = {**self.bundle, "records": [TRACE, LANDING]}
        with self.assertRaisesRegex(ValueError, "Overall assessment: supply checked attribution"):
            validate_assessment(raw, bundle, self.guide)
        grade["attribution"] = ["missing"]
        with self.assertRaisesRegex(ValueError, "unknown attribution ID.*missing"):
            validate_assessment(raw, bundle, self.guide)
        grade["attribution"] = ["pilot"]
        jira = {**LANDING, "source": "jira"}
        with self.assertRaisesRegex(ValueError, "outcome: cite a source that records landed"):
            validate_assessment(raw, {**bundle, "records": [TRACE, jira]}, self.guide)
        trace["stages"]["outcome"]["evidence"] = ["pilot-1"]
        with self.assertRaisesRegex(ValueError, "outcome: cite a source that records landed"):
            validate_assessment(raw, bundle, self.guide)
        trace["stages"]["outcome"] = {"gap": "No landing was verified."}
        raw["categories"] = {"Communication": {key: value for key, value in grade.items() if key != "attribution"}}
        with self.assertRaisesRegex(ValueError, "Communication: supply checked attribution"):
            validate_assessment(raw, bundle, self.guide)
        raw["categories"]["Communication"]["attribution"] = ["pilot"]
        validated = validate_assessment(raw, bundle, self.guide)
        self.assertEqual(validated["attribution"]["pilot"]["stages"]["outcome"], {"gap": "No landing was verified."})

    def test_delivery_distinguishes_peer_implementation_from_direction(self):
        trace = pilot_attribution()
        raw = {"version": 3, "attribution": {"pilot": trace}}
        peer = {**LANDING, "id": "peer-change", "role": "contributed", "url": "https://example.com/peer-change"}
        bundle = {**self.bundle, "records": [TRACE, LANDING, peer]}
        with self.assertRaisesRegex(ValueError, "name sourced participants or record a gap"):
            validate_assessment(raw, bundle, self.guide)
        lead = {"name": "Engineer A", "role": "decision", "text": "Chose the sequence.", "evidence": ["pilot-1"]}
        trace["delivery"] = {"participants": [lead]}
        with self.assertRaisesRegex(ValueError, "identify who implemented or rolled out"):
            validate_assessment(raw, bundle, self.guide)
        trace["delivery"]["participants"].append({
            "name": "Engineer B", "role": "implementation", "text": "Landed the first pilot.", "evidence": ["typo"],
        })
        with self.assertRaisesRegex(ValueError, "Engineer B: unknown evidence ID"):
            validate_assessment(raw, bundle, self.guide)
        trace["delivery"]["participants"][1]["evidence"] = [peer["id"]]
        trace["delivery"]["gap"] = "Long-term adoption is open."
        assessment = validate_assessment(raw, bundle, self.guide)
        card = make_scorecard(bundle, assessment, self.guide, self.weights)
        self.assertEqual(card["attribution"]["pilot"]["delivery"], trace["delivery"])
        self.assertEqual(card["records"][peer["id"]], peer)
        markup = scorecard_html(card)
        self.assertIn('href="https://example.com/peer-change"', markup)
        self.assertIn("<strong>Engineer B</strong> · Implementation.", markup)
        self.assertIn("Long-term adoption is open.", markup)
        self.assertIsNone(card["scores"]["General IC"]["score"])

    def test_principal_scope_needs_in_period_continuity_beyond_history(self):
        trace = pilot_attribution()
        trace["delivery"] = {"participants": [{
            "name": "Engineer B", "role": "implementation", "text": "Landed the pilot.", "evidence": ["pilot-landing"],
        }]}
        grade = {"grade": "IC5", "confidence": "moderate", "rationale": "Scoped the rollout.",
                 "evidence": ["pilot-1"], "attribution": ["pilot"]}
        scope = {
            "direction": {"text": "Proposed sequencing.", "evidence": ["pilot-1"]},
            "delivery": {"text": "A peer shipped the pilot.", "evidence": ["pilot-landing"]},
            "continuity": {"gap": "Later responsibility is open."},
        }
        history = {"date": "2025-08-04", "text": "The initiative began.", "url": "https://example.com/history"}
        bundle = {**self.bundle, "records": [TRACE, LANDING]}
        raw = {"version": 4, "overall": grade, "attribution": {"pilot": trace}, "scope_review": scope,
               "initiative_history": [history]}
        assessment = validate_assessment(raw, bundle, self.guide)
        card = make_scorecard(bundle, assessment, self.guide, self.weights)
        self.assertIsNone(card["scores"]["General IC"]["score"])
        self.assertIn("https://example.com/history", scorecard_html(card))
        grade["grade"] = "IC6"
        with self.assertRaisesRegex(ValueError, "Continuity.*supply observed in-period evidence"):
            validate_assessment(raw, bundle, self.guide)
        scope["continuity"] = {"text": "Completed the next linked milestone.", "evidence": ["pilot-landing"]}
        self.assertEqual(validate_assessment(raw, bundle, self.guide)["overall"]["grade"], "IC6")
        scope["delivery"]["evidence"] = ["pilot-1"]
        with self.assertRaisesRegex(ValueError, "Delivery and attribution.*primary record"):
            validate_assessment(raw, bundle, self.guide)
        scope["delivery"]["evidence"] = ["pilot-landing"]
        history["date"] = "2026-08-04"
        with self.assertRaisesRegex(ValueError, "Initiative history dates must be outside"):
            validate_assessment(raw, bundle, self.guide)

    def test_team_scope_requires_linked_multi_team_delivery_and_direction(self):
        other_landing = {**LANDING, "id": "build-landing", "url": "https://example.com/build"}
        direction = {"lead": "Engineer A", "credit": "subject", "text": "Set the rollout gate.",
                     "evidence": ["pilot-1"]}
        required = {"text": "The gate needs this change.", "evidence": ["pilot-1"]}
        test_row = {"team": "Test Engineering", "actor": "Engineer A", "role": "shipped",
                    "state": "landed", "text": "Landed the pilot.", "evidence": ["pilot-landing"],
                    "direction": direction, "required_work": required}
        build_row = {**test_row, "team": "Build Engineering", "actor": "Engineer B",
                     "evidence": ["build-landing"]}
        review = {"team": "Build Engineering", "actor": "Engineer B", "role": "review",
                  "text": "Commented on the plan.", "evidence": ["pilot-1"]}
        trace = pilot_attribution()
        trace["delivery"] = {"participants": [{
            "name": "Engineer A", "role": "implementation", "text": "Landed the pilot.", "evidence": ["pilot-landing"],
        }]}
        grade = {"grade": "IC5", "confidence": "moderate", "rationale": "Led interdependent work.",
                 "evidence": ["pilot-1"], "attribution": ["pilot"]}
        raw = {"version": 5, "overall": grade, "attribution": {"pilot": trace},
               "scope_review": {"direction": direction,
                                "delivery": {"text": "Delivered", "evidence": ["pilot-landing"]},
                                "continuity": {"gap": "Later outcomes unverified."}}}
        bundle = {**self.bundle, "records": [TRACE, LANDING, other_landing]}
        with self.assertRaisesRegex(ValueError, "record team delivery evidence or a team scope gap"):
            validate_assessment(raw, bundle, self.guide)
        for secondary in (
            review, {**build_row, "direction": {**direction, "credit": "independent"}},
            {**build_row, "team": "test engineering"},
        ):
            with self.subTest(secondary=secondary):
                trace["delivery"]["teams"] = [test_row, secondary]
                with self.assertRaisesRegex(ValueError, "required implementation shipped by multiple teams"):
                    validate_assessment(raw, bundle, self.guide)
        trace["delivery"]["teams"] = [test_row, {**build_row, "evidence": ["pilot-1"]}]
        with self.assertRaisesRegex(ValueError, "primary record matching the delivery state"):
            validate_assessment(raw, bundle, self.guide)
        trace["delivery"]["teams"] = [test_row, build_row, review]
        card = make_scorecard(bundle, validate_assessment(raw, bundle, self.guide), self.guide, self.weights)
        markup = scorecard_html(card)
        self.assertIn("Who directed the work", markup)
        self.assertIn("Review or advice", markup)
        self.assertIn(other_landing["url"], markup)
        comparison = compare_scorecards([card], delivered_scope=True)
        stack = comparison_html(comparison, manager_cards=[card])
        self.assertIn('"role": "Implementation shipped"', stack)
        self.assertIn('"role": "Review or advice"', stack)
        (packet,), _ = blind_packets([card], {})
        self.assertEqual(len(packet["traces"][0]["teams"]), 3)
        self.assertNotIn("Build Engineering", json.dumps(packet))
        self.assertNotIn("Engineer B", json.dumps(packet))

    def test_staff_scope_requires_attributed_peer_delivery_and_tracks_next_scope(self):
        trace = pilot_attribution()
        direction = {"lead": "Engineer A", "credit": "subject", "text": "Set the rollout gate.",
                     "evidence": ["pilot-1"]}
        delivery = {"team": "Test Engineering", "actor": "Engineer B", "role": "shipped", "state": "landed",
                    "text": "Implemented the gate.", "evidence": ["pilot-landing"], "direction": direction,
                    "required_work": {"text": "Required gate for the pilot.", "evidence": ["pilot-1"]}}
        trace["delivery"] = {"participants": [{"name": "Engineer B", "role": "implementation",
                                               "text": "Implemented the gate.", "evidence": ["pilot-landing"]}],
                             "teams": [delivery]}
        raw = {"version": 6, "overall": {"grade": "IC4", "confidence": "moderate", "evidence": ["pilot-landing"],
                                         "attribution": ["pilot"], "rationale": "Led the team pilot."},
               "attribution": {"pilot": trace},
               "scope_review": {"direction": direction,
                                "delivery": {"text": "The gate landed.", "evidence": ["pilot-landing"]},
                                "continuity": {"gap": "Longer-term delivery remains open."}},
               "next_scope": {"status": "open", "text": "Second team delivery is unverified.",
                              "evidence": ["extra"]}}
        bundle = {**self.bundle, "records": [TRACE, LANDING, {**TRACE, "id": "extra",
                                                            "url": "https://example.com/second-team"}]}
        for candidate in (
            {**delivery, "actor": "Engineer A"},
            {**delivery, "actor": "Engineer C"},
            {**delivery, "direction": {**direction, "credit": "independent"}},
            {key: value for key, value in delivery.items() if key != "required_work"},
            {key: value for key, value in delivery.items() if key not in ("state", "required_work")} | {"role": "adoption"},
        ):
            trace["delivery"]["teams"] = [candidate]
            with self.subTest(row=candidate), self.assertRaisesRegex(ValueError, "named teammate"):
                validate_assessment(raw, bundle, self.guide)
        trace["delivery"]["teams"] = [delivery]
        legacy = make_scorecard(bundle, validate_assessment({**raw, "version": 5}, bundle, self.guide),
                                self.guide, self.weights)
        card = make_scorecard(bundle, validate_assessment(raw, bundle, self.guide), self.guide, self.weights)
        self.assertEqual(card["scores"], legacy["scores"])
        self.assertTrue(card["peer_delivery_checked"])
        self.assertIn("extra", card["records"])
        self.assertIn("Staff attribution check pending", scorecard_html(legacy))
        gap = {"text": "The peer chose the design independently.", "evidence": ["extra"]}
        with self.assertRaisesRegex(ValueError, "retained legacy"):
            validate_assessment({**raw, "peer_delivery_gap": gap}, bundle, self.guide)
        audited = validate_assessment({**raw, "version": 5, "peer_delivery_gap": gap}, bundle, self.guide)
        gap_card = make_scorecard(bundle, audited, self.guide, self.weights)
        gap_html = comparison_html(compare_scorecards([gap_card]))
        self.assertIn("Staff attribution gap", gap_html)
        self.assertIn("https://example.com/second-team", gap_html)
        self.assertNotIn("Staff attribution check pending", gap_html)
        stack = compare_scorecards([card], delivered_scope=True)
        status = stack["scope_evidence"][SUBJECT["id"]]["next"]
        self.assertEqual((status["level"], status["status"], status["period"]), ("IC5", "open", PERIOD))
        self.assertIn("IC5 evidence open", comparison_html(stack))
        self.assertIn("https://example.com/second-team", scorecard_html(card))
        raw["next_scope"] = {**raw["next_scope"], "status": "reviewed", "evidence": []}
        with self.assertRaisesRegex(ValueError, "supply evidence"):
            validate_assessment(raw, bundle, self.guide)

    def test_blind_packet_keeps_distinct_actors_without_identity_or_score(self):
        trace = pilot_attribution()
        trace["stages"]["contribution"]["text"] = "Engineer A (Lead Engineer) proposed the rollout in Bug 100000."
        trace["delivery"] = {"participants": [{
            "name": "Engineer B", "role": "implementation", "text": "PeerB landed it; she verified rollout.",
            "evidence": ["pilot-landing"],
        }]}
        bundle = {**self.bundle, "subject": {**SUBJECT, "role": "Lead Engineer"}, "records": [TRACE, LANDING]}
        assessment = validate_assessment({"version": 3, "attribution": {"pilot": trace}}, bundle, self.guide)
        card = make_scorecard(bundle, assessment, self.guide, self.weights)
        (packet,), key = blind_packets([card], {"Engineer B": ["PeerB"]})
        self.assertEqual(key[packet["case"]]["subject"], SUBJECT["id"])
        self.assertEqual(packet["sources"]["Source 02"]["state"], "landed")
        entry, = packet["traces"][0]["participants"]
        self.assertEqual(entry["participant"], "Participant 1")
        self.assertEqual(entry["sources"], ["Source 02"])
        for secret in ("Engineer A", "Engineer B", "PeerB", "Lead Engineer", "Bug 100000", "https://", "scores", "engineer-a"):
            self.assertNotIn(secret, json.dumps(packet))

    def test_comparison_honors_ties_and_compatible_scope(self):
        draft = {"version": 1, "categories": {
            category: {"grade": "IC4", "confidence": "high", "rationale": "Supported by review.", "evidence": ["pilot-1"]}
            for category in DEFAULT_WEIGHTS
        }}
        graded = validate_assessment(draft, self.bundle, self.guide)
        card = make_scorecard(self.bundle, graded, self.guide, self.weights)
        self.assertIn("Attribution checks are unrecorded.", scorecard_html(card))
        duplicate_score = {**card, "subject": {**SUBJECT, "id": "engineer-b", "name": "Engineer B"}}
        sparse = {**card, "subject": {**SUBJECT, "id": "engineer-c"}, "categories": {}}
        comparison = compare_scorecards([sparse, duplicate_score, card])
        result = comparison["comparisons"]["General IC"]
        self.assertEqual([row["rank"] for row in result], [1, 1, None])
        self.assertEqual([row["grade"] for row in comparison["category_comparisons"]["Communication"]],
                         ["IC4", "IC4", None])
        self.assertEqual([row["score"] for row in result], [650, 650, None])
        with self.assertRaisesRegex(ValueError, "same review period"):
            compare_scorecards([card, {**duplicate_score, "period": {"start": "2026-01-01", "end": "2026-06-30"}}])
        with self.assertRaisesRegex(ValueError, "same role family"):
            compare_scorecards([card, {**duplicate_score, "subject": {**SUBJECT, "role_family": "other"}}])
        with self.assertRaisesRegex(ValueError, "same scoring model"):
            compare_scorecards([card, {**duplicate_score, "model": {**card["model"], "minimum_coverage": 95}}])

    def test_cli_builds_a_linked_packet_and_a_comparison(self):
        def cli(*args):
            return subprocess.run([sys.executable, str(TOOL / "review.py"), *map(str, args)], check=True,
                                  text=True, encoding="utf-8", capture_output=True)

        case = self.case / "case"
        cli("init", case, "--id", SUBJECT["id"], "--name", SUBJECT["name"], "--role-family", SUBJECT["role_family"],
            "--start", PERIOD["start"], "--end", PERIOD["end"])
        draft = json.loads((case / "assessment.json").read_text())
        self.assertEqual(draft["version"], 6)
        self.assertEqual(draft["attribution"], {})
        save_json(case / "evidence.json", [TRACE, LANDING, {**TRACE, "id": "unverified-result", "communication": {
            "message": "Asked about the second pilot.", "response": "The owner acknowledged the question.",
        }}])
        cli("collect", case / "review.json", "--output", case / "bundle.json")
        save_json(case / "assessment.json", {
            "version": 2,
            "attribution": {"pilot": pilot_attribution()},
            "overall": {"grade": "IC4", "confidence": "moderate",
                        "rationale": "I scoped the pilot.", "evidence": ["pilot-1"], "attribution": ["pilot"]},
            "goals": [{"title": "Pilot <draft>", "objective": "Improve diagnostics.",
                       "deliverables": [{"text": "Named owners and validation.", "evidence": ["pilot-1"]}]}],
            "hypotheses": [{"kind": "next-scope", "grade": "IC5", "confidence": "limited",
                            "rationale": "The pilot could extend across teams.", "evidence": ["pilot-1"],
                            "limit": "The rollout is still pending.", "next_test": "Verify adoption across both teams."}],
            "communication_evidence": ["pilot-1"],
            "external_ladders": [{"name": "Example employer", "url": "https://example.com/ladder", "scope": "Team scope",
                                  "fit": "One initiative is evidenced.", "evidence": ["pilot-1"]}],
            "sections": [{"title": "Technical direction", "items": [
                {"text": "I agreed the pilot plan with the owners.", "evidence": ["pilot-1"]},
            ]}],
        })
        packet = case / "packet"
        cli("build", case / "bundle.json", case / "assessment.json", "--rubric", self.guide_path, "--output", packet)
        self.assertEqual(len(list(packet.iterdir())), 6)
        self.assertIn("[Pilot ownership](<https://example.com/threads/pilot-1>)", (packet / "goals.md").read_text())
        self.assertIn("Pilot &lt;draft&gt;", (packet / "goals.md").read_text())
        self.assertIn("Outcome unverified.", (packet / "communication.md").read_text())
        self.assertIn("https://example.com/decisions/1", (packet / "communication.md").read_text())
        narrative = (packet / "self-assessment.md").read_text()
        self.assertIn("Both owners agreed.", narrative)
        self.assertNotIn("Asked about the second pilot.", narrative)
        html = (packet / "scorecard.html").read_text()
        self.assertIn("650", html)
        self.assertIn('href="https://example.com/ladder"', html)
        self.assertIn("Who made the key decision", html)
        self.assertIn("Pre-review guidance is unverified.", html)
        self.assertIn('href="https://example.com/commits/pilot"', html)
        self.assertIn('href="#attribution-1"', html)
        self.assertIn('data-manager-default', html)
        self.assertIn('data-manager-category="Risk Management"', html)
        self.assertIn('id="manager-export"', html)
        card = json.loads((packet / "scorecard.json").read_text())
        self.assertIsNone(card["scores"]["General IC"]["score"])
        self.assertEqual(set(card["records"]), {"pilot-1", "pilot-landing"})
        self.assertEqual(card["attribution"]["pilot"]["stages"]["outcome"]["state"], "landed")
        comparison = case / "comparison"
        cli("compare", packet / "scorecard.json", "--output", comparison)
        stack_html = (comparison / "comparison.html").read_text()
        self.assertIn('href="../packet/scorecard.html"', stack_html)
        self.assertIn('id="manager-import"', stack_html)
        self.assertIn('id="anonymous-stack"', stack_html)
        self.assertIn("Overall CLG assessment", stack_html)
        self.assertIn("Weighted score", stack_html)
        self.assertNotIn("Illustrative band", stack_html)
        self.assertIn('data-manager-weight="General IC"', stack_html)
        self.assertIn('data-manager-category-score="Risk Management"', stack_html)
        row, = json.loads((comparison / "comparison.json").read_text())["comparisons"]["General IC"]
        self.assertIsNone(row["rank"])
        self.assertEqual(row["overall"], "IC4")
        cli("compare", packet / "scorecard.json", "--delivered-scope", "--output", comparison)
        data = json.loads((comparison / "comparison.json").read_text())
        weighted_row, = data["comparisons"]["General IC"]
        scope_row, = data["delivered_scope"]["comparisons"]["General IC"]
        self.assertEqual(weighted_row, row)
        self.assertEqual(scope_row["coverage"], row["coverage"])
        self.assertIsNone(scope_row["score"])
        scope_html = (comparison / "comparison.html").read_text()
        script_data = scope_html.split('<script id="delivered-scope-data" type="application/json">', 1)[1]
        profile = json.loads(script_data.split("</script>", 1)[0])["people"][SUBJECT["id"]]
        self.assertEqual(profile["overall"]["rationale"], "I scoped the pilot.")
        self.assertEqual(profile["records"]["pilot-1"]["url"], TRACE["url"])
        blind_output = case / "blind"
        identity_key = case / "identity-key.json"
        cli("blind", packet / "scorecard.json", "--output", blind_output, "--key", identity_key)
        masked = json.loads((blind_output / "evidence.json").read_text())
        key = json.loads(identity_key.read_text())
        self.assertEqual(masked["packet_id"], key["packet_id"])
        self.assertEqual(key["cases"]["Case 01"]["subject"], SUBJECT["id"])
        self.assertNotIn(SUBJECT["name"], json.dumps(masked))

    def test_weighted_comparison_ranks_provisional_scores_and_flags_low_coverage(self):
        draft = validate_assessment({"version": 2}, self.bundle, self.guide)
        base = make_scorecard(self.bundle, draft, self.guide, self.weights)

        def card(name, grade=None, *, partial=False):
            categories = ["Domain Expertise"] if partial else DEFAULT_WEIGHTS
            return {**base, "subject": {**SUBJECT, "id": name, "name": name, "role": "Private title"},
                    "categories": {category: {"grade": grade} for category in categories}}

        stack = compare_scorecards([
            card("First eligible", "IC4"), card("Tied eligible", "IC4"), card("Last eligible", "IC2"),
            card("High provisional", "IC5", partial=True), card("Middle provisional", "IC3", partial=True),
            card("Tied provisional", "IC4", partial=True),
            card("No score"),
        ])
        rows = stack["comparisons"]["General IC"]
        self.assertEqual([(row["score"], row["rank"], row["rankable"]) for row in rows], [
            (750, 1, False), (650, 2, True), (650, 2, True), (650, 2, False),
            (550, 5, False), (450, 6, True), (None, None, False),
        ])
        html = comparison_html(stack)
        weighted_panel = html.split("</section>", 1)[0]
        self.assertLess(weighted_panel.index("High provisional"), weighted_panel.index("First eligible"))
        self.assertLess(weighted_panel.index("Middle provisional"), weighted_panel.index("Last eligible"))
        self.assertIn('<tr class="low-coverage"><th scope="row">1</th>'
                      '<td><span data-stack-name>High provisional</span>', weighted_panel)
        self.assertIn('<td>Ungraded</td><td>750</td><td>14% '
                      '<strong class="coverage-warning">Low evidence coverage</strong>', weighted_panel)
        self.assertNotIn("coverage-warning", html.split('aria-label="Domain Expertise"', 1)[1].split("</section>", 1)[0])
        self.assertNotIn("Private title", html)
        aliases = re.findall(r'<span data-stack-name>High provisional</span>'
                             r'<span data-stack-alias>(Engineer \d+)</span>', html)
        self.assertEqual(len(aliases), len(stack["comparisons"]) + len(stack["category_comparisons"]))
        self.assertEqual(len(set(aliases)), 1)

    def test_delivered_scope_reorders_tied_weighted_scores_with_the_same_coverage(self):
        draft = validate_assessment({"version": 2}, self.bundle, self.guide)
        weights = {"profiles": {"Pair": {category: 50 if category in ("Strategy", "Communication") else 0
                                        for category in DEFAULT_WEIGHTS}}, "minimum_coverage": 85}
        base = make_scorecard(self.bundle, draft, self.guide, weights)

        def card(name, strategy, communication):
            return {**base, "subject": {**SUBJECT, "id": name, "name": name},
                    "overall": {"grade": "IC3"},
                    "categories": {"Strategy": {"grade": strategy}, "Communication": {"grade": communication}}}

        cohort = [card("Balanced", "IC3", "IC3"), card("Mixed", "IC2", "IC4"), card("Provisional", "IC5", None)]
        original = compare_scorecards(cohort)
        comparison = compare_scorecards(cohort, delivered_scope=True)
        scope = comparison.pop("delivered_scope")
        self.assertEqual(original, comparison)
        rows = scope["comparisons"]["Pair"]
        self.assertEqual([(row["subject"]["id"], row["score"], row["coverage"], row["rank"]) for row in rows],
                         [("Provisional", 650, 50, 1), ("Mixed", 238, 100, 2), ("Balanced", 200, 100, 3)])
        self.assertTrue(all(row["overall"] == "IC3" for row in rows))

    def test_extended_category_scenario_keeps_baseline_and_compares_both_scales(self):
        draft = validate_assessment({"version": 2}, self.bundle, self.guide)
        card = make_scorecard(self.bundle, draft, self.guide, self.weights)
        card["overall"]["grade"] = "IC5"
        card["categories"]["Risk Management"]["grade"] = "IC5"
        baseline = self.case / "scorecard.json"
        changes = self.case / "changes.json"
        output = self.case / "reports"
        output.mkdir()
        protected = [baseline, baseline.with_suffix(".html"), output / "comparison.json", output / "comparison.html"]
        for path in protected[1:]:
            path.write_text(f"Existing report {path.name}")
        save_json(baseline, card)
        before = {path: path.read_bytes() for path in protected}
        observation = {"grade": "IC6", "rationale": "Kept rollouts safe across teams.",
                       "evidence": [{"title": "Early rollout", "url": TRACE["url"], "date": "2026-03-01"}]}
        data = {"version": 1, "subject_id": SUBJECT["id"], "period": {**PERIOD, "start": "2026-01-01"},
                "categories": {"Risk Management": observation, "Communication": {**observation, "grade": "IC4"}}}
        save_json(changes, data)

        command = [sys.executable, str(TOOL / "review.py"), "scenario", str(baseline), str(changes),
                   "--output", str(output)]
        subprocess.run(command, check=True, text=True, capture_output=True)
        result = json.loads((output / "category-scenario.json").read_text())
        self.assertEqual(result["overall_grade"], "IC5")
        self.assertEqual(result["baseline_period"], PERIOD)
        self.assertEqual(result["scenario_period"], data["period"])
        self.assertIsNone(result["categories"]["Communication"]["baseline_grade"])
        general = result["scores"]["General IC"]
        self.assertEqual((general["baseline_coverage"], general["scenario_coverage"]), (10, 20))
        self.assertEqual(general["scales"], {
            "weighted": {"baseline": 750, "scenario": 750, "delta": 0},
            "delivered_scope": {"baseline": 650, "scenario": 638, "delta": -12},
        })
        report = (output / "category-scenario.html").read_text()
        self.assertIn(f'href="{TRACE["url"]}"', report)
        self.assertIn('href="../scorecard.html"', report)
        self.assertIn("Low evidence coverage", report)
        self.assertEqual({path: path.read_bytes() for path in protected}, before)

        previous_result = (output / "category-scenario.json").read_bytes()
        for invalid, message in (
            ({**data, "subject_id": "different-person"}, "must match"),
            ({**data, "categories": {"Risk Management": {**observation, "evidence": []}}}, "at least one evidence link"),
            ({**data, "categories": {"Risk Management": {**observation, "grade": "IC9"}}}, "no rubric description"),
            ({**data, "period": {**PERIOD, "end": "2026-11-30"}}, "must include the baseline"),
            ({**data, "window_review": {"summary": "Older work", "sources": [
                {"title": "Earlier rollout", "url": TRACE["url"], "date": "2025-12-31"},
            ]}}, "must be within the scenario period"),
        ):
            with self.subTest(message=message):
                save_json(changes, invalid)
                failure = subprocess.run(command, text=True, capture_output=True)
                self.assertNotEqual(failure.returncode, 0)
                self.assertIn(message, failure.stderr)
                self.assertEqual((output / "category-scenario.json").read_bytes(), previous_result)

    def test_category_changes_feed_the_standard_stack_and_linked_scorecards(self):
        draft = validate_assessment({"version": 2}, self.bundle, self.guide)
        card = make_scorecard(self.bundle, draft, self.guide, self.weights)
        card["overall"]["grade"] = "IC4"
        card["categories"]["Risk Management"]["grade"] = "IC5"
        card["categories"]["Task Size"]["grade"] = "IC3"
        baseline = self.case / "scorecard.json"
        baseline_html = baseline.with_suffix(".html")
        baseline_html.write_text("Original scorecard")
        save_json(baseline, card)
        peer = self.case / "peer.json"
        save_json(peer, {**card, "subject": {**SUBJECT, "id": "engineer-b", "name": "Engineer B"}})
        changes = self.case / "changes.json"
        evidence = {"title": "Rollout verification", "url": LANDING["url"], "date": "2026-03-01"}
        window = {**PERIOD, "start": "2026-01-01"}
        adjustment = {"version": 1, "subject_id": SUBJECT["id"], "period": window, "categories": {
            "Risk Management": {"grade": "IC6", "rationale": "Managed recurring risk across teams.",
                                "evidence": [evidence]},
        }}
        save_json(changes, adjustment)
        compare = [sys.executable, str(TOOL / "review.py"), "compare", str(baseline), str(peer)]
        original_stack = self.case / "original"
        subprocess.run([*compare, "--output", str(original_stack)], capture_output=True, check=True)
        protected = [baseline, baseline_html, peer, *original_stack.iterdir()]
        before = {path: path.read_bytes() for path in protected}
        peer_changes = self.case / "peer-review.json"
        next_scope = {"status": "reviewed", "text": "Earlier work supports direction within one team."}
        note = {"summary": "Early work supports the existing grade.", "sources": [evidence],
                "next_scope": next_scope}
        save_json(peer_changes, {"version": 1, "subject_id": "engineer-b", "period": window,
                                 "window_review": note})
        extended = [*compare, "--category-changes", str(changes), str(peer_changes)]
        refused = subprocess.run([*extended, "--output", str(original_stack)], capture_output=True, text=True)
        self.assertIn("separate output directory", refused.stderr)

        annual = self.case / "annual"
        subprocess.run([*extended, "--output", str(annual)], capture_output=True, check=True)
        self.assertEqual({path: path.read_bytes() for path in protected}, before)
        result = json.loads((annual / "comparison.json").read_text())
        self.assertEqual(result["period"], window)
        self.assertEqual(result["baseline_period"], PERIOD)
        original = json.loads((original_stack / "comparison.json").read_text())
        for field in ("period", "comparisons", "category_comparisons"):
            self.assertEqual(result["baseline"][field], original[field])
        self.assertIn("delivered_scope", result["baseline"])
        self.assertEqual([row["grade"] for row in result["category_comparisons"]["Risk Management"]], ["IC6", "IC5"])
        scoped = result["delivered_scope"]["comparisons"]["General IC"]
        self.assertEqual([(row["overall"], row["rank"], row["coverage"]) for row in scoped],
                         [("IC4", 1, 14), ("IC4", 2, 14)])
        self.assertGreater(scoped[0]["score"], scoped[1]["score"])
        updated = [json.loads(path.read_text()) for path in annual.glob("scorecards/*/scorecard.json")]
        by_id = {item["subject"]["id"]: item for item in updated}
        changed = by_id[SUBJECT["id"]]
        self.assertEqual(changed["overall"], card["overall"])
        self.assertEqual(changed["categories"]["Task Size"], card["categories"]["Task Size"])
        self.assertEqual(by_id["engineer-b"]["categories"], card["categories"])
        self.assertEqual(by_id["engineer-b"]["window_review"],
                         {**note, "next_scope": {**next_scope, "sources": [evidence]}})
        scope = result["scope_evidence"]["engineer-b"]["next"]
        self.assertEqual((scope["status"], scope["period"]), ("reviewed", window))
        peer_html = next(path.with_suffix(".html") for path in annual.glob("scorecards/*/scorecard.json")
                         if json.loads(path.read_text())["subject"]["id"] == "engineer-b").read_text()
        self.assertIn("Extended evidence review", peer_html)
        self.assertIn(f'href="{evidence["url"]}"', peer_html)
        self.assertEqual(result["comparisons"]["General IC"][0]["score"], changed["scores"]["General IC"]["score"])
        record = changed["records"][changed["categories"]["Risk Management"]["evidence"][0]]
        self.assertEqual({key: record[key] for key in evidence}, evidence)
        report = (annual / "comparison.html").read_text()
        self.assertIn("Anonymous calibration view", report)
        self.assertIn("Low evidence coverage", report)
        self.assertIn('value="baseline"> H2', report)
        self.assertIn('value="current" checked> Full year', report)
        self.assertIn('href="../scorecard.html"', report)
        self.assertNotIn('id="score-period"', (original_stack / "comparison.html").read_text())
        self.assertNotIn("Annual category changes", report)
        manager = json.loads(re.search(r'<script id="manager-data" type="application/json">(.*?)</script>', report)[1])
        current = manager["profiles"][SUBJECT["id"]]
        previous = manager["baselineProfiles"][SUBJECT["id"]]
        self.assertNotEqual(current["key"], previous["key"])
        self.assertEqual((current["grades"]["Risk Management"], previous["grades"]["Risk Management"]), ("IC6", "IC5"))
        links = re.findall(r'href="(scorecards/[^"]+)"', report)
        self.assertEqual(len(set(links)), 2)
        self.assertTrue(all((annual / link).is_file() for link in links))


if __name__ == "__main__":
    unittest.main()

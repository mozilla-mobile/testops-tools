# Engineering review toolkit

Collect attributable work evidence, draft goals and a self-assessment, and calibrate an engineering review against Mozilla's IC Career Leveling Guide. The command-line tool runs locally with Python 3.9+ and Git. It collects local inputs and writes review files. It does not make network calls or update source systems.

Start with the skill that matches the work.

- [Gather and verify evidence](../skills/engineering-review-evidence/SKILL.md)
- [Draft goals and a self-assessment](../skills/engineering-review-writing/SKILL.md)
- [Calibrate and compare](../skills/engineering-review-calibration/SKILL.md)

## Run a review

From the repository root, initialize a **new** case directory outside this checkout. Review cases can contain personal material. Keep them outside version control and share only the outputs and sources appropriate for the audience.

~~~sh
python3 engineering-review/review.py init /path/to/review-case \
  --id engineer-a --name "Engineer A" --role-family developer-productivity \
  --start 2026-07-01 --end 2026-12-03
~~~

Edit the generated **review.json** to point at selected inputs. Add source-grounded notes to **evidence.json**. Run collection.

~~~sh
python3 engineering-review/review.py collect /path/to/review-case/review.json \
  --output /path/to/review-case/evidence-bundle.json
~~~

Review the resulting evidence IDs, scope and provenance. Start the attribution checks in **assessment.json** before assigning grades. Then add any goals, narrative claims and grades tied to the appropriate sources. Supply your authorized copy of the Mozilla Engineering IC Career Leveling Guide CSV for the review.

~~~sh
python3 engineering-review/review.py build /path/to/review-case/evidence-bundle.json \
  /path/to/review-case/assessment.json --rubric "/path/to/career-guide.csv" \
  --output /path/to/review-case/packet
~~~

The packet contains the contribution inventory and source ledger, communication traces, goal options and recorded commitments, a long-form self-assessment, and an interactive HTML scorecard with a machine-readable record. Open **scorecard.html** locally to see the work attribution, then expand each grade to follow its evidence and attribution links. The Markdown documents can be reviewed or pasted into an authorized shared document. The source ledger lists individual evidence rows, which may describe overlapping aspects of one outcome.

## Evidence inputs

Paths in **review.json** resolve relative to that file. Dates use YYYY-MM-DD. The review window is inclusive.

- **Git.** List exact author names or emails in **identity.git_authors** and reviewer aliases, names or emails in **identity.git_reviewers**. The collector recognizes Mozilla's subject-line reviewer credits and Git Reviewed-by trailers. It uses the Git committer date and commit reachability. A ref is considered landed when the caller explicitly labels it **landed-ref** and uses a ref that establishes landing. Use **branch** for draft work. A commit reachable through multiple configured refs under the same repo name is reported once. The manifest retains each ref and tip. Repositories with a different commit URL convention can supply a **commit_url_template** containing **{sha}**.
- **Jira.** Use native CSV exports with **Issue key** and **Summary** columns. **Status** and **Parent key** are optional. Record the actual query or scope and the snapshot date. Use **status-moved** or **reached-done** only for exports filtered to that historical signal, and **snapshot** for current fields. Repeated issues retain distinct observations. Descriptions, comments and contact fields in the CSV are not imported. Verify important delivery claims using a linked landing, merge, publication or handoff.
- **Slack, documents and other sources.** Use authorized access to review relevant source material. Add a concise record to **evidence.json** with a stable direct link. For communication evidence, use a thread link and add a separate reference to the resulting work or decision. Preserve the distinction between a note, a draft handoff and an implemented outcome.

Example selections in **review.json**.

~~~json
{
  "version": 1,
  "subject": {"id": "engineer-a", "name": "Engineer A", "role_family": "developer-productivity"},
  "period": {"start": "2026-07-01", "end": "2026-12-03"},
  "identity": {
    "git_authors": ["Engineer A", "engineer-a@example.com"],
    "git_reviewers": ["engineer-a"]
  },
  "repos": [
    {"name": "product", "path": "/path/to/product", "ref": "origin/main",
     "kind": "landed-ref", "web_url": "https://github.com/example/product"}
  ],
  "jira": [
    {"path": "jira.csv", "base_url": "https://example.atlassian.net", "as_of": "2026-12-03",
     "signal": "snapshot", "query": "Current descendants of the review initiative"}
  ],
  "notes": ["evidence.json"]
}
~~~

Example **evidence.json**. Add a new stable ID per independently sourced observation. Curated dates must be within the review window. A Jira export's snapshot date can differ from the review end.

~~~json
[
  {
    "id": "handoff-01",
    "date": "2026-10-03",
    "source": "slack",
    "title": "Pilot ownership decision",
    "url": "https://example.com/thread/123",
    "role": "led",
    "state": "decision",
    "project": "CI diagnostics",
    "communication": {
      "message": "I proposed splitting the rollout into two pilots and named the dependencies.",
      "response": "The two owners agreed to start with the first pilot.",
      "change": "The first pilot was scheduled with an owner and validation criteria."
    },
    "references": [{"label": "Pilot ticket", "url": "https://example.com/browse/DEMO-4"}]
  }
]
~~~

Supported curated sources are **git**, **jira**, **slack**, **docs**, **review** and **other**. Roles are **authored**, **contributed**, **led**, **reviewed** and **tracked**. States are **blocked**, **decision**, **draft**, **in-review**, **landed**, **merged**, **prototype**, **published**, **tracked**, **unknown** and **verified**. Optional **detail** adds context. For a verified landing, use a primary source rather than assigning a delivery state to a Jira tracking record. Omit an unobserved response or change.

## Draft and calibrate

For each material example, compare the first available proposal or diff, the substantive review, and the resulting decision or implementation. Record who did the work, who made the decision and what reviewers or leads supplied. Credit the observed contribution at the engineer's actual scope. A finished patch can demonstrate strong execution and review follow-through even when others supplied a key design decision. Check a later comparable change for carryover when that evidence exists.

Each graded category and overall grade references at least one attribution check by ID. An attribution check has four stages. Each observed stage contains **text** and **evidence** IDs. Use **gap** on the decision, review or outcome stage when that part is unverified. An observed outcome also has a **state** that matches a cited record, such as **decision**, **draft**, **merged** or **published**. Claims of shipment require a matching source beyond Jira. A decision on scope, a completed implementation and post-launch impact can require different sources. Grade only the behavior that the available records support.

For technical direction and influence, follow the decision through the response, handoff, and work others delivered. Check planning discussions and incident timelines as well as authored diffs. In version 3 of **assessment.json**, each trace includes **delivery**. Give **participants** entries with a **name**, **role**, **text** describing the action, and **evidence** IDs. Roles are **decision**, **adoption**, **implementation**, **validation**, and **rollout**. Use one entry per observed action. Include **gap** if attribution or a follow-through step is unknown. A shipped outcome calls for an implementation or rollout entry or an explicit gap. Checking delivery adds evidence to a grade. Scoring still uses the reviewer-entered category levels.

Example **assessment.json** using the sample evidence above. The pilot was scheduled, so the example records a decision.

~~~json
{
  "version": 3,
  "context": "The initial assignment was the diagnostics pilot. Additional goals are proposals for review.",
  "attribution": {
    "pilot": {
      "title": "Diagnostics pilot scope",
      "stages": {
        "contribution": {"text": "Engineer A proposed two pilots and named dependencies.", "evidence": ["handoff-01"]},
        "decision": {"text": "The two owners agreed to start with the first pilot.", "evidence": ["handoff-01"]},
        "review": {"gap": "Pre-proposal guidance is unverified."},
        "outcome": {"state": "decision", "text": "The first pilot was scheduled.", "evidence": ["handoff-01"]}
      },
      "delivery": {
        "participants": [
          {"name": "Engineer A", "role": "decision", "text": "Proposed staging the pilot.", "evidence": ["handoff-01"]},
          {"name": "Pilot owners", "role": "adoption", "text": "Agreed on the first pilot.", "evidence": ["handoff-01"]}
        ],
        "gap": "Implementation and rollout are unverified."
      }
    }
  },
  "overall": {
    "grade": "IC4",
    "confidence": "moderate",
    "rationale": "I turned the pilot proposal into owned work and defined its validation.",
    "limit": "This record covers the first pilot decision.",
    "next_test": "Confirm the shared rollout and results with both owner teams.",
    "evidence": ["handoff-01"],
    "attribution": ["pilot"]
  },
  "categories": {
    "Communication": {
      "grade": "IC5",
      "confidence": "moderate",
      "rationale": "The owners acted on the written proposal and agreed on the scope.",
      "limit": "The record covers this exchange.",
      "evidence": ["handoff-01"],
      "attribution": ["pilot"]
    }
  },
  "goals": [
    {
      "kind": "candidate",
      "title": "CI diagnostics",
      "objective": "Make failures easier to reproduce and diagnose.",
      "deliverables": [{"text": "Defined pilot ownership and validation criteria.", "evidence": ["handoff-01"]}]
    }
  ],
  "sections": [
    {"title": "Technical direction",
     "items": [{"text": "I proposed a staged rollout and agreed on the first pilot with its owners.",
                "evidence": ["handoff-01"]}]}
  ],
  "communication_evidence": ["handoff-01"],
  "growth": "Communicate success criteria and owners earlier during rollout planning."
}
~~~

The example demonstrates the file shape. Use a wider record and the actual criterion to justify any grade. **kind** defaults to **candidate**. Use **assignment** or **agreed** with evidence only when that commitment was recorded. Each graded category and substantive statement needs known evidence IDs. Omit a category or set its **grade** to null when evidence is insufficient. Confidence can be **high**, **moderate** or **limited**. Use **communication_evidence** to choose which traces appear in the long-form self-assessment. The communication evidence report lists all collected traces.

New cases use assessment version 6. Versions 1 through 5 still build. Review configuration and evidence bundle versions stay at 1. To upgrade, add **delivery** to each attribution trace if needed and record team evidence or a team scope gap.

From version 4, an overall IC5 or higher assessment includes **scope_review** with **direction**, **delivery**, and **continuity** entries. Each observed entry has **text** and in-period **evidence** IDs. **delivery** cites a primary record of a landed or verified outcome. **continuity** may be an explicit **gap** at IC5. At IC6 and above, link observations of continuing domain responsibility during the period, including milestones in work that began earlier. Unverified scope can remain a gap in an ungraded assessment. Optional **initiative_history** entries contain an outside-period **date**, **text**, and **url**. They give context for a longer initiative and are excluded from weighted scoring. Keep overall judgments modest when ownership, coordination, or adoption is unverified.

### Check team delivery and direction

From version 5, each attribution trace records team evidence in **delivery.teams** or explains the gap in **delivery.team_gap**. Use the actual delivery team or owner group. A repository, component, review group, or potential user base alone gives insufficient evidence of a separate implementer team.

Each row has **team**, **actor**, **role**, **text**, and in-period **evidence** IDs. Use **shipped** for a delivered change, **review** for advice or approval, **adoption** for use or uptake, **validation** for testing or verification, and **open** for pending or unverified work. For a shipped row, set **state** to the stage the source establishes: **landed**, **merged**, **published**, or **verified**. Include a primary source for that stage. Use **validation** for a Try run or other test of work that has yet to ship.

Add sourced **direction** when you can identify who made the decision. Set **lead** to the name or names of the people responsible and **credit** to **subject**, **shared**, or **independent**. Add sourced **required_work** when a shipped change was a necessary part of the initiative. The example shows a shipped team row within **delivery.teams**.

~~~json
{
  "team": "Build Engineering",
  "actor": "Build Owner",
  "role": "shipped",
  "state": "landed",
  "text": "Landed the artifact publication task.",
  "evidence": ["artifact-landing"],
  "direction": {
    "lead": "Engineer A and Build Owner",
    "credit": "shared",
    "text": "Agreed on the artifact format and acceptance criteria.",
    "evidence": ["format-decision"]
  },
  "required_work": {
    "text": "Publishing the artifact was required to enable the planned release gate.",
    "evidence": ["release-plan"]
  }
}
~~~

For an overall IC5 or higher assessment, version 5 checks that at least one initiative referenced by the overall grade has required, shipped implementation by multiple teams with direction attributable to the subject, including shared direction. Review, adoption, independent changes and work on unrelated initiatives carry their own credit. Apply the exact CLG criterion for each category. For example, technical complexity and proposal writing can support higher category grades within one team. The validation checks evidence structure. The reviewer judges scope, independence and whether the cited record proves the claim. Scores use the existing category weights and anchors.

Version 6 also requires observed **scope_review.direction** and **scope_review.delivery** for IC4. Reference an initiative where a named teammate delivered required work and the linked record attributes technical direction or shared direction to the subject. Record that same teammate and source in the trace’s implementation or rollout participants. A subject’s own implementation, general review, and independent adoption do not fill this check. Keep the teammate's ownership of implementation and any reviewer-supplied design explicit. Older IC4+ packets can still be compared. The report flags that the version 6 check is pending. When a reviewer has attempted the check but cannot verify the link, a legacy assessment can record **peer_delivery_gap** with **text** and in-period **evidence** IDs. The report shows an explicit Staff attribution gap and keeps the earlier assessment visible.

For a graded version 6 assessment below IC8, include **next_scope** with **status**, **text**, and **evidence**. Use **open** when the available record cannot resolve a material attribution or scope question. Use **reviewed** when linked evidence of the relevant work supports the current scope after checking the next criterion. Explain the difference with in-period evidence IDs when available. This is an evidence status for the review period and has no effect on scores or coverage. The stack displays it next to the overall assessment. In an extended-period scenario, **window_review.next_scope** can supply the status and text for the extended period using the linked **window_review.sources**. Otherwise the original evidence status retains its original dates.

Optional **hypotheses** use the same grade fields as **overall**, plus **kind** set to **next-scope** or **long-range**, with a specific **limit** and **next_test**. Optional **external_ladders** each take **name**, published **url**, **scope**, an evidence-based **fit**, and **evidence** IDs. These are qualitative sections in the scorecard and carry no weight in the score or comparison.

## Weights and cohort comparison

The default General IC, Architecture and reliability, and Cross-team delivery profiles use weights that total 100%. The 1,000-point scale uses CLG category anchors and computes the weighted average of graded categories. The scorecard shows evidence coverage and a possible full-score range for ungraded categories. The reviewer assesses overall CLG scope separately. Reports show the weighted score and overall assessment in separately labeled fields. Machine-readable legacy band fields remain available for compatibility.

### Review the evidence blind

Run `review.py blind` with the scorecard JSON files, `--output` for the review directory, and `--key` for the identity key kept outside that directory. Use `--aliases` with a JSON map of names to handles or alternate spellings when they appear in the narratives. The packet contains attributed actions, states, source codes, and optional historical context. Names, direct source links, explicit role captions, and prior ratings are withheld. Inspect the free text for identifying details before sharing. A reviewer may recognize technical work even when names are masked.

Record an overall CLG judgment with the case’s evidence codes and gaps before opening the key. After reveal, match the **packet_id** in the key and evidence packet, verify the evidence against the original sources, record scope checks, and report any differences. Any changes to category grades require their own evidence review.

Use **--weights** when building to supply a JSON object with **profiles** mapping profile names to category weights, and optionally **minimum_coverage**. Each profile must include every rubric category and total 100 whole percentage points. The default comparison threshold is 85% of weighted evidence. Choose weights for the role before comparing cases.

Compare compiled scorecards built with the same period, role family, rubric and scoring model.

~~~sh
python3 engineering-review/review.py compare \
  /path/to/case-a/packet/scorecard.json /path/to/case-b/packet/scorecard.json \
  --output /path/to/restricted-review/comparison
~~~

Open **comparison.html** and select a weight profile or CLG category. Weighted views sort every available score from highest to lowest. Rows below the coverage threshold appear in red with a **Low evidence coverage** label and keep any provisional score. Every scored row receives a rank, including provisional rows. Ties share a rank. Entries without a score come last and have no rank. Category views sort by grade. Use **comparison.json** for an auditable record of the calculation. Compare within the authorized review group and look at the evidence and opportunities behind the ranks before drawing a personnel conclusion.

Use **Anonymous calibration view** to replace names with consistent engineer aliases and hide individual scorecard links across every stack view. The alias assignment is independent of score and rank. The switch is for on-screen calibration. The HTML and JSON files still contain identities.

### Compare delivered-scope scores

Add **--delivered-scope** to the same `compare` command. In **Compare by**, select **Delivered scope** for a weight profile. The table shows the original weighted score alongside the delivered-scope score and sorts by the latter. The original views and manager scenarios remain available.

Both scores use the same category grades, weights, and coverage rule. The experimental scale assigns 100, 200, 375, 650, and 900 points to IC2 through IC6 respectively. Open the anchor table in the report for the complete scale and the number of observations at each grade. The point spacing is a prototype useful for comparing supported scope profiles. The overall CLG assessment still uses the guide and the linked work.

In **Evidence behind a score gap**, select two engineers to see which shared grades drive the gap on each scale. When the evidence pools differ, a separate row accounts for the effect of differences in graded categories. Expand the overall and category evidence for decisions, delivery, limits, and source links. The anonymous view keeps the numerical comparison visible under aliases and hides identifying excerpts and source links. **comparison.json** includes the optional results and anchors under **delivered_scope**.

### Test an extended-period category scenario

Use `scenario` to test category grades supported by a longer evidence window, such as a year-to-date category review against an H2 scorecard. The scenario uses the baseline subject, overall CLG grade, and weights. It carries forward grades for categories outside the scenario.

Save the input as **changes.json**. Specify the scorecard’s **subject_id**, a **period** that includes its review window, and the category changes. Each change needs a rubric **grade**, **rationale**, and at least one evidence link with a **title** and HTTP(S) **url**. Include a source **date**, a category **limit**, or a reviewed **confidence** (high, moderate, or limited) when useful. In the rationale, explain whose decisions drove the work and what the evidence shows was delivered.

~~~json
{
  "version": 1,
  "subject_id": "engineer-a",
  "period": {"start": "2026-01-01", "end": "2026-12-03"},
  "categories": {
    "Risk Management": {
      "grade": "IC6",
      "rationale": "The engineer set risk controls that two teams adopted across successive rollouts.",
      "evidence": [
        {"title": "Rollout decision and verification", "url": "https://example.com/review/rollout", "date": "2026-04-10"}
      ],
      "limit": "Continuing ownership beyond the documented rollouts remains open."
    }
  }
}
~~~

~~~sh
python3 engineering-review/review.py scenario \
  /path/to/packet/scorecard.json /path/to/changes.json \
  --output /path/to/restricted-review/annual-scenario
~~~

Open **category-scenario.html** to compare original and scenario scores on both scales and inspect the linked evidence. **category-scenario.json** records the calculation and identifies its baseline. Grading a previously ungraded category increases only the scenario’s coverage by that category’s weight. The command writes its own files and leaves the scorecard and cohort stack intact.

### Build the year-end stack

For year-end calibration with an H2 target, keep that target packet and comparison as the reference. Sweep both halves through the calibration cutoff. Search authored and reviewed code, landing and release records, Jira history, Slack, and accessible design, planning and handoff documents. Use the decision-to-delivery checks above and record coverage gaps by source. Treat work outside the window as context.

Use the same reviewed **changes.json** files to generate the standard cohort view with updated category grades. Use the same extended evidence window throughout. A subject’s scenario file can include an optional **window_review** object with a **summary** and linked **sources** (the same title, URL and date fields as category evidence). This lets the selected scorecard show the follow-up evidence or coverage gaps even when category grades stay the same. Include all baseline scorecards so the cohort stays comparable.

~~~sh
python3 engineering-review/review.py compare \
  /path/to/case-a/packet/scorecard.json /path/to/case-b/packet/scorecard.json \
  --category-changes /path/to/case-a/annual/changes.json \
  --output /path/to/restricted-review/annual-comparison
~~~

The annual stack includes the weighted and delivered-scope views, category rankings, coverage warnings, anonymous view and manager scenarios. Use **Score period** to switch between **H2** and **Full year** without changing **Compare by**. Each name links to the scorecard for the selected period. Download manager scenarios from that period’s scorecard. **comparison.json** includes the original results under **baseline**. The overall CLG assessment still comes from the baseline packet and requires its own review to change. Original inputs and the H2 stack stay available for comparison. Adding evidence to an ungraded category changes the averaging denominator, so a better-covered score may rise or fall.

### Try a manager scenario

In **scorecard.html**, open a CLG category to set a manager grade and enter a justification. To model a baseline for missing evidence, set an optional justified default under **Manager scenario**. The default applies only to ungraded categories for which the guide defines that level. Category overrides take priority. To clear an entry, select **No override** and save.

Use **Download scenario for the stack** and import that JSON file in **comparison.html**. You can import several profiles at once. The **Manager scenario** column shows the calculated score for the chosen weight profile or category. Evidence scores, coverage, order and rank continue to use the reviewer’s original grades. The report checks that the file matches its person, review period, rubric and evidence grades. The separate file works across local reports even when the browser isolates each file’s storage. Keep scenario files with the evidence packet as they include reviewer justifications. **scorecard.json** and **comparison.json** remain evidence-only artifacts.

## Validation

~~~sh
python3 -m unittest discover -s engineering-review/tests -p '*tests.py' -v
~~~

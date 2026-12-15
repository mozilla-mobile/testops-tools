---
name: xcuitest-review
description: Pre-commit / pre-PR review of XCUITest UI automation work in the firefox-ios repo. Checks Page Object compliance, selector reuse, test plan inclusion, pbxproj wiring, diff hygiene and PR template. Use before `git add`/commit or before opening the PR.
---

Review the XCUITest work below against the checklist. This is a **review**, not a fix: report
findings and let the user decide. Do not edit any file without explicit authorization.

Repo conventions (layering, selector shortcuts, waits, plans) are defined in `CLAUDE.local.md`.
This skill does not restate them: it says what to check and how to report. If `CLAUDE.local.md`
and this checklist disagree, `CLAUDE.local.md` governs; mention the conflict under **Notes**. If a
convention source is unavailable, list the dependent check under **Unverified**.

## What counts as a finding

Report an item only if you can state **one** of:

- the concrete rule it breaks (cite the section here or the line in `CLAUDE.local.md`/`AGENTS.md`), or
- a concrete failure scenario: "this test still passes if X breaks because Y".

"Could be", "might collide", "consider" without a scenario is not a finding. If a check cannot be
completed because the evidence is unavailable (TestRail, CI logs, a run on iPad), list it under
**Unverified**, never as a defect. A pattern match (`sleep`, `print`, `XCTContext`) is a lead:
read the line and report it only if it is actually the problem. `XCTContext.runActivity` used to
group steps is legitimate.

Do not report cosmetic churn (pbxproj reordering) except as one line under **Notes**.

## 0. Pin the snapshot

State at the top of the report which snapshot you reviewed.

**Pending work** (default). Before a commit the target is the index; otherwise review both sides:

```bash
git status --short
git diff --cached          # what a commit would include
git diff                   # unstaged
git diff --cached --stat; git diff --stat
```

If a file appears in both, say which version contains each finding. Untracked files are not in
`git diff`: read them in full. Cover every changed file, including test plans and `project.pbxproj`.

**PR (number/URL given)** — review head against the PR's real base, without creating a local branch.
`origin` may be a fork: take the base repository from the PR metadata.

```bash
gh pr view <N> --json title,body,baseRefName,baseRepository,headRefOid,files,statusCheckRollup
git fetch -q origin "pull/<N>/head" && HEAD_SHA=$(git rev-parse FETCH_HEAD)
git fetch -q origin "<baseRefName>" && BASE_SHA=$(git rev-parse FETCH_HEAD)
git diff "$BASE_SHA...$HEAD_SHA"
git show "$HEAD_SHA:<path>"      # file as on the PR head, for line numbers
```

Check that `HEAD_SHA` equals `headRefOid`; if not, the PR changed during the review: report it and
restart. Record `BASE_SHA` and `HEAD_SHA` in the report. Never check out the PR branch.

**Independent second opinion.** Run it in a context that does not contain the first report, with the
same captured diff, supporting files and convention text. Reconcile afterwards: mark each finding of
the other report *confirmed*, *not reproduced* (say why) or *second-review only*. If the first report
is already in the conversation, say so: the second review is not independent. Agreement alone is
not evidence.

## 1. Page Object compliance

- No raw element lookups (`app.buttons[...]`, `app.staticTexts[...]`, `app.tables[...]`) in the
  test file; they belong in `PageScreens/<Name>Screen.swift` through a selector.
- Every new selector: entry in the `...SelectorsSet` protocol, the `let`, **and an entry in `all`**.
- Literal IDs/labels live in the private `IDs` enum.
- Screens are constructed once in `setUp()`.

## 2. Selectors

- Reuse: grep `Selectors/` for the id/label before accepting a new selector.
- Always built through a `SelectorShortcuts` factory; a raw inline `Selector(strategy:...)` in a
  `*Selectors.swift` file is a finding. No shortcut fits → add the shortcut; no strategy → add it in
  `SelectorHelper.swift` handled in both `element(in:)` and `query(in:)`.
- Name trap: strategy `.staticTextLabelContains` uses `.containing()` (broader); the shortcut of the
  same name is the intended one (it takes `description:`/`groups:`).
- Fragment matchers (`labelContains`): a finding **only if** you can name another element that is
  on screen at the moment of that assertion and matches the fragment.
- Web view selectors must target content visible at the assertion; below-the-fold text is not in the
  accessibility tree.
- Prefer accessibility identifiers over labels.

## 3. Shared code is additive

- Never change the waiting/failure behaviour of an existing `assert*`; add a non-failing variant.
- Before accepting any change to a shared screen/helper:
  `grep -rn "methodName" firefox-ios/firefox-ios-tests/Tests/XCUITests/`
- Read a helper's body on the reviewed snapshot before stating how it behaves.

## 4. Duplication

- The same retry/wait/setup block repeated per test should be one private helper.
- Shared multi-step preambles belong in a named private helper.

## 5. Test integrity

For each new or changed test, answer: **what single change in the app would make this test fail?**
If you cannot name one, it is a finding.

- Symmetric/wrapping actions need a fixture where swapping them fails (three tabs, not two).
- A retry must fire only after a no-op; for non-idempotent actions assert the resulting count.
- No `sleep`/`Thread.sleep` (except the documented `tabPersistenceThrottleWait`).

## 6. Test metadata

- TestRail link comment and `// Smoketest` / `// Regression` label above each test.
- The label decides the plan; check it against §7.
- Whether the case id matches TestRail cannot be verified here: ask the user, list under Unverified.

## 7. Test plans

List the plans first: `ls firefox-ios/firefox-ios-tests/Tests/*.xctestplan`.

For **every** added, moved or renamed test or test class, determine its effective membership in
**each** UI plan, not only the plans the author edited. Account for class-level (`"ClassName"`) and
method-level skips. If the diff touches a `.xctestplan` (even with no test source change), compare
membership before and after for every test affected, and name them in the report. Classify a plan
by its documented purpose before applying the skip rules below (e.g. `L10nSnapshotTests`).

- `// Smoketest` → absent from `Smoketest`, skipped in `FullFunctionalTestPlan`.
- `// Regression` → skipped in `Smoketest`, absent from `FullFunctionalTestPlan`.
- Neither → runs twice; both → never runs.
- `PerformanceTestPlan`, `AccessibilityTestPlan`, `SyncIntegrationTestPlan`,
  `ExperimentIntegrationTests` (and any other UI plan present) must skip the test regardless of label.
- A new class is not covered by an existing skip of the old class name.
- Renamed test: confirm no orphaned skip entry remains.

## 8. Xcode project wiring

- New file inside `Selectors/` or `PageScreens/`: no pbxproj change.
- New file at the root of `XCUITests/`: 4 entries (`PBXBuildFile`, `PBXFileReference`, group
  `children`, target `Sources`), all against the **XCUITests** target.

## 9. Lint and style

- Lint findings come from the repo's SwiftLint config, not from your memory of the limits.
- MPL header on new files. Comments only where non-obvious; never delete unrelated existing comments.

## 10. Diff hygiene

- Leftover `print`/`NSLog`/`debugPrint`, commented-out code, `TODO`, temp files, `.xcresult`.
- Changes outside the ticket's scope, including app source in an automation ticket.

## 11. Verification (ask, do not assume)

These are questions for the user, not defects. Report them under **Unverified**.

- Did every new test pass in one run after the last code change?
- iPhone and iPad?
- A green PR check says nothing about a `// Regression` test (PR CI runs `Smoketest`).
- Hardware keyboard shortcuts need the simulator keyboard connected.

## 12. PR readiness (only when opening a PR)

- `PULL_REQUEST_TEMPLATE` filled, unused markup removed.
- Jira ticket and the GitHub issue number from the bottom of the Jira ticket.
- PR title per the repo's PR guidelines (if you cannot read them, list under Unverified).
- Non-obvious mechanisms explained (why a retry loop exists).

## Output

Start with the snapshot reviewed (§0). Then:

- **Blocking** — breaks build/CI or makes a test pass for the wrong reason.
- **Should fix** — duplication, shared-code scope creep, missing metadata or plan entries.
- **Unverified** — checks that could not be completed, and what is needed.
- **Notes** — at most 3 cosmetic items.

Then a coverage line per section: `§1 clean`, `§2 2 findings`, `§11 unverified`, … so a skipped
section is visible.

Each finding has: `path/File.swift:LINE` (line from the reviewed snapshot), the rule or failure
scenario, where the comment belongs (on the changed line / on a nearby changed line mentioning the
real line / general PR comment), and a short ready-to-paste comment in English with the suggested fix.

End with a table: `# | Severity | File:line | Where to comment`.

**Never write to GitHub from this skill**: no comments, reviews, approvals, labels or edits, and don't
offer to. Read-only `gh`/`git fetch` is fine. Then stop and wait for authorization before editing.

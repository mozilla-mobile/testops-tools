---
name: triage-ios-tests
description: Morning triage of Bitrise test results in #mobile-alerts-ios — list the runs, ack the green ones, find the pattern behind the failures, and rerun them locally on the same device and OS as CI. Also triages the weekly Bitrise Firefox iOS Unit Tests run in #tmp-firefox-ios-unit-tests (`unit`) the Bitrise nightly-tests.yml runs in #mobile-alerts-ios (`nightly`), and the Bitrise Sync Integration Tests (`sync`).
allowed-tools: mcp__plugin_atlassian_atlassian__searchJiraIssuesUsingJql mcp__plugin_slack_slack__slack_read_channel mcp__plugin_slack_slack__slack_search_public mcp__plugin_slack_slack__slack_get_reactions mcp__plugin_slack_slack__slack_add_reaction mcp__plugin_slack_slack__slack_read_thread Bash(python3 *) Bash(curl *) Bash(date *) Bash(grep *) Bash(sed *) Bash(awk *) Bash(ls *) Bash(find *) Bash(git *) Bash(xcodebuild *) Bash(xcrun simctl *) Bash(xchtmlreport *) Bash(fxios *) Bash(pkill *)
argument-hint: "[today|24h|YYYY-MM-DD|unit [permalink]|nightly|sync] [--no-ack] [--no-rerun]"
---

Triage the Firefox/Focus iOS Jenkins results posted to #mobile-alerts-ios and #tmp-firefox-ios-unit-tests: 
what ran, what is already handled, what pattern the failures share, and rerun them locally to separate real 
breakage from CI flake. Self-contained — no other skill or repo checkout is required.

Important: For all the commands, ignore the test reports from Jenkins.

Pre-requisites:
* MCP: bitrise, slack
* CLI commands
** fxios (See info https://github.com/mozilla-mobile/firefox-ios/wiki/Automated-Project-Setup-with-FXIOS)
** git
* Supported version of Xcode is installed (See https://github.com/mozilla-mobile/firefox-ios for version info)

## Arguments

`$ARGUMENTS` may contain:

- a window: `today` (default), `24h`, or a `YYYY-MM-DD` date
- `--no-ack`: do not add any reaction
- `--ack`: no-op, kept for compatibility. Acking at the start is now the default (see below)
- `--no-rerun`: report only — skip the build and the reruns

**Acknowledge first (all modes).** As soon as the posts for this run are found, and before any
analysis, build or rerun, add :ack: to each of them with `slack_add_reaction`. That includes green
posts. It marks them as being handled, so nobody else picks them up. Skip posts that already have
:ack:, and skip all acking when `--no-ack` is set. The :new: and :repeat: reactions still come
later, once the failures have been classified.

## Nightly tests (Bitrise)

Use this section instead of the Jenkins steps when `$ARGUMENTS` contains `nightly`. It covers the
workflows in `bitrise/nightly-tests.yml`, which post to #mobile-alerts-ios (`CAFC45W5A`) from the
firefox-ios-alerts-bitrise bot (`B095Y76650B`).

1. **Find the posts.** The default window for `nightly` is the last 36 hours, because some
   pipelines run only 3 times a week. An explicit `today`, `24h` or `YYYY-MM-DD` overrides it.
   Search instead of reading the whole channel. The channel's PR builds would otherwise take
   several pages.
   ```
   slack_search_public  query: in:<#CAFC45W5A> "Scheme" "Device"
                        include_bots: true   after: <window start, unix ts>   sort: timestamp
                        include_context: false   limit: 20
   ```
   - Keep the default (detailed) format, because it is the one that gives `Message_ts` and
     `Permalink`. Page with `cursor` if there are 20 results.
   - The author shows as blank `U00` for bot posts, so `from:` can't filter them. The phrase
     match is the filter.
   - A nightly post has a pretext of `*Firefox-iOS* :firefox: *<title>* :x:|:white_check_mark:` and
     exactly three fields: `Branch`, `Scheme` and `Device`. Drop any hit with `Task:` or
     `Source-Workflow:` lines.
   - Search doesn't return reactions. Call `slack_get_reactions` on each hit, and skip posts that
     already have :ack:.
   - **Fallback:** if the search returns nothing or errors, run `slack_read_channel CAFC45W5A` with
     `oldest` = the window start. Page with `cursor`, then apply the same filter.
   - List the :white_check_mark: posts as green. Only the :x: posts go to the next steps.
   - Ack all the posts found now (see **Acknowledge first**).

2. **Map the title to the workflow that posted it** (from `SLACK_TITLE` in nightly-tests.yml):

   | Slack title | Posting workflow (`--workflow`) | Test plan |
   |---|---|---|
   | Smoketest iPhone / iPad / iPhone Duo | `firefox_smoketest_iphone` / `_ipad` / `_iphoneduo` | Smoketest |
   | Nightly Smoketest iPhone (Fennec Scheme) | `firefox_nightly_smoketest_iphone` | Smoketest |
   | Full Functional Tests iPhone / iPad / iPhone Duo, Nightly Full Functional Tests iPhone (Fennec Scheme), Firefox iOS 18 / 26 test pipelines | `firefox_fullfunctional_report` (pipeline stage) | FullFunctionalTestPlan (+ Smoketest for ios18/ios26) |
   | Smoketest and Full Functional Tests … (iOS 18.6 / 26.5 / 27.0) | `focus_tests_ios18` / `_ios26` / `_ios27` | Focus SmokeTest + FullFunctionalTests |

3. **List the failures.** Pass the post's `Message TS`:
   ```
   python3 -I ~/.claude/skills/triage/scripts/bitrise_failures.py --workflow <wf> --at <message-ts>
   ```
   The script finds the build that finished just before the post. It then collects every build
   with the same `build_number`, which includes a pipeline's `firefox_fullfunctional_shard_0..3`
   and `firefox_smoketest_run`. For each failed build it downloads the raw log and prints
   `Target/Class/test`, the assertion, and `file:line`. Logs are cached under
   `$TMPDIR/triage-nightly/<slug>/`. A `(step timed out)` flag means the shard hit its budget, so
   treat its list as incomplete.
   - Group the failures by assertion. Many tests failing on the same element timeout usually share
     one cause, so call that out.
   - A test that also failed in the previous run of the same title is persistent. To check, rerun
     the script with the earlier post's ts.

4. **Rerun locally** (skip with `--no-rerun`). For each :x: post, use its own `Branch`, `Scheme`
   and `Device`, and work from `~/workspace/firefox-ios`:
   1. **Branch:** follow `rerun/SKILL.md` steps 2–3. `git fetch` and
      `git checkout -B <branch> origin/<branch>`. Only if the branch or SHA changed: clean with
      `fxios clean -a`, then run `fxios bootstrap --all`.
   2. **Destination:** turn `iPhone 18 Pro (iOS 27.0)` into
      `platform=iOS Simulator,name=iPhone 18 Pro,OS=27.0`. If that runtime or device is missing
      (`xcrun simctl list devices available`), stop and report. Don't substitute another device.
   3. **Build** with the post's scheme. Firefox and Fennec are in `firefox-ios/Client.xcodeproj`;
      Focus is in `focus-ios/Blockzilla.xcodeproj`, scheme `Focus`.
      ```
      xcodebuild build-for-testing -project <proj> -scheme <Scheme> -testPlan <plan> \
        -destination '<destination>' "ONLY_ACTIVE_ARCH=YES" "COMPILER_INDEX_STORE_ENABLE=NO" -skipMacroValidation
      ```
      If the build fails, stop and report the error.
   4. **Run only the failed tests,** with one `-only-testing:<Target/Class/test>` per failure:
      ```
      xcodebuild test-without-building -project <proj> -scheme <Scheme> -testPlan <plan> \
        -destination '<destination>' -only-testing:... -resultBundlePath $TMPDIR/triage-nightly/rerun-<build_number>.xcresult
      ```
   5. Run `xchtmlreport -r <xcresult>` and note the HTML path.

5. **Report** one table:
   `| Run | Build | Branch | Scheme | Device | Failed in CI | Failed locally | Verdict |`.
   The verdict is *real* if it fails locally, *flaky/CI-only* if it passes locally, and *timeout*
   if the step ran out of time. Under the table, list each failure with its assertion, grouped by
   shared cause, and give the HTML report path.

6. **Read** the known recurring test failures from Slack canvas: https://mozilla.enterprise.slack.com/docs/T027LFU12/F0BK1A510DB

7. **Document** the known flaky and recurring test failures in Slack canvas. If there is a new failure not previously known, react to the Slack post with :new:. If there is a recurring failure, react with :repeat:. Reply to the thread with a list of newly found recurring failures. Don't react when `--no-ack` is set.

8. **React** the Slack post with the appropriate emoji. :new: for new failures, :repeat: for recurring failures.

9. **Reply** the Slack post with a list of newly found recurring failures.

## Sync integration tests (Bitrise)

Use this section instead of the Jenkins steps when `$ARGUMENTS` contains `sync`. The workflows are
in `bitrise/sync-integration-tests.yml` and post to #mobile-alerts-ios (`CAFC45W5A`) from the same
bot as the nightly runs:

| Slack title | Workflow | pytest args |
|---|---|---|
| Sync Integration Tests Smoketest & Regression | `Firefox_Sync_Integration_Tests_Smoketest_Regression` | `-m "smoketest or regression"` |
| Sync Integration Tests | `Firefox_Sync_Integration_Tests` | (all tests) |

1. **Find the posts.** The default window is the last 36 hours. Use the nightly step-1 search with the
   query `in:<#CAFC45W5A> "Sync Integration Tests"` (with `include_bots: true` and `after`), then
   check :ack: with `slack_get_reactions`. Ignore the Jenkins
   `firefox-ios-sync-integration-tests-*` posts, which come from bot `BAGKJPE31`.
   - A :x: post lists its failures under `*Failed tests:*` as `• <pytest test name>`, so there's
     no need to read the Bitrise log. If it says
     `No test results (run failed before pytest finished)`, the run broke before the tests
     (install, build, or `CI_WAF_TOKEN`). Get the cause from the build log.
   - The post has no Branch field. Get it, and the build link, from
     `GET /apps/6c06d3a40422d10f/builds?workflow=<wf>&limit=3`, taking the build that finished
     just before the post.
   - :white_check_mark: posts are green. Only the :x: posts get rerun.
   - Ack all the posts found now (see **Acknowledge first**).

2. **Rerun locally** (skip with `--no-rerun`). Work from `~/workspace/firefox-ios`:
   1. **Branch:** follow the branch step of the nightly section (`rerun/SKILL.md` steps 2–3).
   2. **Preflight:**
      - `CI_WAF_TOKEN` must be set. If it isn't, stop: it comes from the FxA team or the Mobile Test
        Engineering 1Password vault.
      - `pipenv` and Python 3.12 must be installed.
      - **Warn before starting** that each test shuts down and erases **all** simulators.
   3. Run the failed tests:
      ```
      cd firefox-ios/firefox-ios-tests/Tests/SyncIntegrationTests
      pipenv install --python 3.12
      pipenv run pytest --junitxml=results/junit.xml \
        test_integration.py::<test1> test_integration.py::<test2> ...
      ```
      - Pass one ID per failed test, in the form `test_integration.py::<name>`. Don't use `-k`,
        which matches substrings and can pull in extra tests.
      - If pytest reports `not found` for an ID, the test was renamed or moved. Find it with
        `grep -n "def <name>" test_*.py` and use that file in its ID.
      - If the post had no test list, run the workflow's own pytest args instead.
      - The harness builds the app itself (`xcodebuild.py`, iPhone 17 / iOS 26.5), so there's no
        separate build step.
      - Each test takes several minutes.
   4. Results go to `results/index.html` (pytest-html) and `results/junit.xml`. List the failures
      with `python3 -I ~/workspace/firefox-ios/test-fixtures/ci/list_failed_junit_tests.py results/junit.xml`.

3. **Report** one table: `| Run | Build | Branch | Failed in CI | Failed locally | Verdict |`.
   The verdict is *real* or *flaky/CI-only*, or *infra* when pytest never ran. Under the table, put
   the pytest assertion or the TPS log excerpt for each local failure, and the HTML path.

4. **Read** the known recurring test failures from Slack canvas: https://mozilla.enterprise.slack.com/docs/T027LFU12/F0BK1A510DB

5. **Document** the known flaky and recurring test failures in Slack canvas. If there is a new failure not previously known, react to the Slack post with :new:. If there is a recurring failure, react with :repeat:. Reply to the thread with a list of newly found recurring failures. Don't react when `--no-ack` is set.

6. **React** the Slack post with the appropriate emoji. :new: for new failures, :repeat: for recurring failures.

7. **Reply** the Slack post with a list of newly found recurring failures.

## Weekly unit tests (Bitrise)

Use this section instead of the Jenkins steps when `$ARGUMENTS` contains `unit` or a
`C09CMJ43736` permalink. The weekly run posts to #tmp-firefox-ios-unit-tests (`C09CMJ43736`) from
bot `B0A8HTL5C10`. The post is a bare ":x: Firefox iOS Unit Tests" card with no report link, so the
results have to come from Bitrise.

The default window for `unit` is the last 7 days (`oldest` = now − 604800 s), because the scheduled
build runs once a week. Read `C09CMJ43736` back that far and take the most recent post. An explicit
`today`, `24h`, `YYYY-MM-DD` or a permalink overrides it.

1. **Find the build.** App `6c06d3a40422d10f`, workflow `Firefox_Unit_Tests_iOS_Versions`
   (defined in `bitrise/firefox-ios-unit-tests.yml`). Match the post time to `triggered_at`:
   ```
   curl -s -H "Authorization: $BITRISE_PAT" "https://api.bitrise.io/v0.1/apps/6c06d3a40422d10f/builds?workflow=Firefox_Unit_Tests_iOS_Versions&limit=3"
   ```
   Ack the Slack post now (see **Acknowledge first**).
2. **Get the logs** for that build and the one before it. Fetch `/builds/<slug>/log`, read
   `expiring_raw_log_url` from the response, and download the raw log to
   `$TMPDIR/triage-unit/<slug>/log.txt`.
3. **Classify each step** (iPhone 18 Pro / iOS 27.0 ×3, iPhone 17 / 26.5, iPhone 16 / 18.6):
   - `This Step timed out after …`: find the last `Test Case … started` line before the timeout.
     - If it is in `Iteration 3 of 3` and tests were still finishing, the step budget is too small.
     - If one test sat there for minutes, that test hangs. Name it and quote the log lines before the
       timeout (e.g. StoreKit `SKInternalErrorDomain`).
   - `Failing tests:` block plus the `error: -[` lines: list each failure with its assertion and
     `file:line`.

4. **Identify any timeouts**
   - Did any step failed because of the timeout? If so, note which iOS versions or steps that timed out.

5. **Check the epic, and file what's missing.** Every failing or hanging test should be tracked under
   [FXIOS-14977](https://mozilla-hub.atlassian.net/browse/FXIOS-14977).
   - **Look it up.** List the children with `searchJiraIssuesUsingJql`
     (`cloudId: mozilla-hub.atlassian.net`, `jql: parent = FXIOS-14977`). Page with
     `nextPageToken` until `isLast`. Match on the test method name in the summary, any status,
     including Done.
   - **Already reported:** do nothing. Don't comment, don't change it. Put the key in the report.
     A Done ticket for a test that is failing again counts as reported. Flag it in the report as a
     possible regression and leave the reopen decision to a human.
   - **New:** open one ticket per test with `createJiraIssue` (project `FXIOS`, parent
     `FXIOS-14977`, label `fxios-foundation`). Copy the format of the existing children:
     - Issue type `Bug`.
     - Summary: `[Unit Test] <Suite>.<test> <fails|hangs> on iOS <version>`.
     - Description:
       - the assertion message and `file:line`
       - the failing iOS version(s), and the versions it passed on
       - the Bitrise build number(s) and link
       - whether it also failed in the previous build
       - the last log lines before a hang
   - Before creating anything, list the tickets you will open and ask for confirmation.
   - Not a test failure, so no ticket: a step that timed out while still making progress. Report
     it as a CI-config action, e.g. raise the timeout in `bitrise/firefox-ios-unit-tests.yml`.
6. **Report** one table, `| Step | Result | Cause | Prev build | Jira | Action |`. The `Jira` column
   is the existing or new key. Under the table, give each failure's assertion. Ask before replying in
   the thread. No local rerun.

7. **React** the Slack post with the appropriate emoji. :new: for new failures, :repeat: for recurring failures.

8. **Reply** the Slack post with a list of newly found recurring failures.
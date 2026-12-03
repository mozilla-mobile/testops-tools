"""Render source-linked review documents and offline scorecards."""

import html
import json
import re
from collections import Counter
from pathlib import Path

from assessment import DELIVERY_ROLES, SCOPE_CHECKS, TEAM_DELIVERY_ROLES, TEAM_DIRECTION
from rubric import fingerprint, scope_summary


def md(value):
    return re.sub(r"([\\\[\]*_#\x60|])", r"\\\1", html.escape(" ".join(value.split()), quote=False))


def md_link(label, url):
    return f"[{md(label)}](<{url}>)"


def md_evidence(keys, records):
    return " · ".join(md_link(records[key]["title"], records[key]["url"]) for key in keys)


def append_refs(sentence, keys, records):
    return f"{md(sentence)} {md_evidence(keys, records)}".rstrip()


def review_header(title, bundle):
    period = bundle["period"]
    return [f"# {title}", "", md(bundle["subject"]["name"]), "",
            f"Review period {period['start']} through {period['end']}.", ""]


def inventory(bundle):
    lines = review_header("Contribution inventory", bundle)
    records = bundle["records"]
    counts = Counter((row["source"], row["role"], row["state"]) for row in records)
    lines += ["Evidence rows describe observed work and activity. A Jira snapshot or transition is a tracking record.",
              "", "## Evidence counts", ""]
    for (source, role, state), count in sorted(counts.items()):
        lines.append(f"- {md(source)} · {md(role)} · {md(state)} — {count}")
    lines += ["", "## Collection scope", ""]
    for source in bundle["sources"]:
        stamp = f" · snapshot {source['as_of']}" if "as_of" in source else ""
        lines.append(f"- {md(source['source'])} · {md(source['description'])}{stamp} · {source['rows']} rows")
    if not records:
        lines += ["", "No evidence collected."]
    for source in dict.fromkeys(row["source"] for row in records):
        lines += ["", f"## {md(source.title())} evidence", ""]
        for row in (record for record in records if record["source"] == source):
            title = md_link(row["title"], row["url"])
            project = f" · {md(row['project'])}" if row.get("project") else ""
            lines.append(f"- {row['date']} · {md(row['role'])} · {md(row['state'])}{project} · {title} — {md(row['id'])}")
            if row.get("detail"):
                lines.append(f"  - {md(row['detail'])}")
            for observation in row.get("observations", []):
                status = md(observation["status"] or "No status in export")
                parent = f" · Parent {md(observation['parent'])}" if observation["parent"] else ""
                lines.append(f"  - {observation['as_of']} · {status}{parent} · {md(observation['signal'])} · {md(observation['query'])}")
            if row.get("references"):
                lines.append("  - " + " · ".join(md_link(link["label"], link["url"]) for link in row["references"]))
    return "\n".join(lines) + "\n"


def communication(bundle):
    lines = review_header("Communication evidence", bundle)
    for row in bundle["records"]:
        trace = row.get("communication")
        if trace is None:
            continue
        lines += ["", f"## {md(row['title'])}", "",
                  f"- **What was communicated.** {md(trace['message'])}",
                  f"- **How people responded.** {md(trace.get('response', 'Response unverified.'))}",
                  f"- **What changed.** {md(trace.get('change', 'Outcome unverified.'))}",
                  f"- {row['date']} · {md_link('Conversation or source record', row['url'])} · {md(row['id'])}"]
        if row.get("references"):
            lines.append("- " + " · ".join(md_link(link["label"], link["url"]) for link in row["references"]))
    if len(lines) == 6:
        lines.append("No communication traces recorded.")
    return "\n".join(lines) + "\n"


def goals(bundle, assessment, records):
    lines = review_header("Proposed and agreed goals", bundle)
    headings = {"assignment": "Recorded assignments", "agreed": "Agreed goals", "candidate": "Options for discussion"}
    for kind, heading in headings.items():
        items = [item for item in assessment["goals"] if item["kind"] == kind]
        if not items:
            continue
        lines += [f"## {heading}", ""]
        if kind == "candidate":
            lines += ["Select, combine or revise the following options to agree on the final goals.", ""]
        for goal in items:
            lines += [f"### {md(goal['title'])}", "",
                      append_refs(goal["objective"], goal["evidence"], records), ""]
            lines += ["- " + append_refs(item["text"], item["evidence"], records) for item in goal["deliverables"]]
            if goal["deliverables"]:
                lines.append("")
    if not assessment["goals"]:
        lines.append("No goals have been recorded for review.")
    return "\n".join(lines).rstrip() + "\n"


def self_assessment(bundle, assessment, records, guide):
    lines = review_header("Self-assessment", bundle)
    overall = assessment["overall"]
    lines += ["## Career-level assessment", ""]
    if overall.get("grade"):
        level = overall["grade"]
        lines += [f"**{md(guide['levels'][level])} ({level}) · {md(overall['confidence'])} confidence.**",
                  "", append_refs(overall["rationale"], overall["evidence"], records), ""]
    else:
        lines += ["Overall level ungraded.", ""]
    if overall.get("limit"):
        lines += [md(overall["limit"]), ""]
    if assessment.get("context"):
        lines += ["## Review context", "", md(assessment["context"]), ""]
    for section in assessment["sections"]:
        lines += [f"## {md(section['title'])}", ""]
        for item in section["items"]:
            lines += [append_refs(item["text"], item["evidence"], records), ""]
    traces = [records[key] for key in assessment["communication_evidence"]]
    if traces:
        lines += ["## Communication and outcomes", ""]
        for row in traces:
            trace = row["communication"]
            lines += [
                f"- **{md(row['title'])}.** {md(trace['message'])} "
                f"{md(trace.get('response', 'Response unverified.'))} "
                f"{md(trace.get('change', 'Outcome unverified.'))} {md_link('Source', row['url'])}",
            ]
        lines.append("")
    differences = [name for name, item in assessment["categories"].items()
                   if item["grade"] and item["grade"] != overall["grade"]]
    if differences:
        lines += ["## Category-specific evidence", ""]
        for name in differences:
            item = assessment["categories"][name]
            lines.append(f"- **{md(name)} ({item['grade']}).** {append_refs(item['rationale'], item['evidence'], records)}")
        lines.append("")
    if assessment.get("growth") or overall.get("next_test"):
        lines += ["## Growth and follow-through", ""]
        lines += [md(value) for value in (assessment.get("growth"), overall.get("next_test")) if value]
        lines.append("")
    lines += ["## Supporting evidence", "", "- [Contribution inventory](inventory.md)",
              "- [Communication evidence](communication.md)", "- [Goal options and agreed work](goals.md)",
              "- [Career scorecard](scorecard.html)"]
    return "\n".join(lines) + "\n"


def e(value):
    return html.escape(str(value), quote=True)


def source_html(keys, records):
    return " · ".join(f'<a href="{e(records[key]["url"])}">{e(records[key]["title"])}</a>' for key in keys)


def page(title, body, manager_cards=(), *, baseline_cards=()):
    template = Path(__file__).with_name("report-template.html").read_text(encoding="utf-8")
    if manager_cards:
        data = manager_data(manager_cards)
        if baseline_cards:
            data["baselineProfiles"] = manager_data(baseline_cards)["profiles"]
        payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
        script = Path(__file__).with_name("manager-scenarios.js").read_text(encoding="utf-8")
        body += f'<script id="manager-data" type="application/json">{payload}</script><script>{script}</script>'
    return template.replace("@@TITLE@@", e(title)).replace("@@BODY@@", body)


def manager_data(cards):
    profiles = {}
    for card in cards:
        subject = card["subject"]
        grades = {name: card["categories"].get(name, {}).get("grade")
                  for name in card["guide"]["criteria"]}
        allowed = {name: list(criterion["descriptions"])
                   for name, criterion in card["guide"]["criteria"].items()}
        profiles[subject["id"]] = {
            "name": subject["name"], "grades": grades, "allowed": allowed,
            "key": fingerprint({
                "subject": subject["id"], "role_family": subject["role_family"],
                "period": card["period"], "guide": card["guide"], "grades": grades,
            }),
        }
    return {"model": cards[0]["model"], "profiles": profiles}


def manager_form(label, levels, *, category=None, index="default"):
    binding = 'data-manager-default' if category is None else f'data-manager-category="{e(category)}"'
    options = "".join(f'<option value="{e(level)}">{e(level)}</option>' for level in levels)
    key = f"manager-{index}"
    return (
        f'<form class="manager-form" {binding}>'
        f'<label for="{key}-grade">{e(label)}</label>'
        f'<select id="{key}-grade" name="grade"><option value="">No override</option>{options}</select>'
        f'<label for="{key}-reason">Justification</label>'
        f'<textarea id="{key}-reason" name="reason" rows="2"></textarea>'
        f'<button type="submit">Save {e(label.lower())}</button> '
        '<span data-manager-status role="status"></span></form>'
    )


def manager_cell(subject_id, *, weight=None, category=None):
    context = (f'data-manager-weight="{e(weight)}"' if weight is not None
               else f'data-manager-category-score="{e(category)}"')
    return f'<span data-manager-subject="{e(subject_id)}" {context}>—</span>'


def table(headers, rows, label, *, row_classes=None):
    header = "".join(f'<th scope="col">{e(heading)}</th>' for heading in headers)
    content = []
    classes = row_classes or {}
    for index, row in enumerate(rows):
        label_cell, *cells = row
        row_class = f' class="{e(classes[index])}"' if index in classes else ""
        content.append(f'<tr{row_class}><th scope="row">{label_cell}</th>'
                       + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
    return (f'<div class="scroll" tabindex="0" role="region" aria-label="{e(label)}">'
            f"<table><thead><tr>{header}</tr></thead><tbody>{''.join(content)}</tbody></table></div>")


def model_tabs(panels, label="Weight profile", *, baseline_panels=None):
    options = "".join(f'<option value="profile-{index}">{e(name)}</option>' for index, name in enumerate(panels))

    def sections(items):
        return "".join(
            f'<section data-model-profile="profile-{index}" class="model-panel" {"" if index == 0 else "hidden"}>'
            f"{content}</section>" for index, content in enumerate(items)
        )

    display = sections(panels.values())
    if baseline_panels is not None:
        original = sections(baseline_panels[name] for name in panels)
        display = (f'<div data-review-window="current">{display}</div>'
                   f'<div data-review-window="baseline" hidden>{original}</div>')
    return f'<label for="model-profile">{e(label)}</label> <select id="model-profile">{options}</select>{display}'


def grade_text(item):
    grade = item["grade"] or "Ungraded"
    confidence = item.get("confidence")
    return f"{grade} · {confidence} confidence" if confidence else grade


def analysis_box(item, records, attribution_links=None):
    notes = []
    for field, label in (("rationale", "Evidence"), ("limit", "Limits"), ("next_test", "Next scope to test")):
        if item.get(field):
            notes.append(f"<p><strong>{label}.</strong> {e(item[field])}</p>")
    if item["evidence"]:
        notes.append(f"<p>{source_html(item['evidence'], records)}</p>")
    if attribution_links and item.get("attribution"):
        links = " · ".join(attribution_links[key] for key in item["attribution"])
        notes.append(f"<p><strong>Attribution.</strong> {links}</p>")
    return "".join(notes)


def team_delivery_html(delivery, records):
    def detail(item):
        return f'<p>{e(item["text"])}</p><p>{source_html(item["evidence"], records)}</p>'

    rows = []
    for item in delivery.get("teams", []):
        role = TEAM_DELIVERY_ROLES[item["role"]]
        if "state" in item:
            role += f' · {item["state"]}'
        direction = item.get("direction")
        direction_html = (f'<strong>{e(direction["lead"])}</strong> · {e(TEAM_DIRECTION[direction["credit"]])}'
                          + detail(direction)) if direction else "Unverified"
        required = item.get("required_work")
        rows.append((e(item["team"]), e(role), f'<strong>{e(item["actor"])}</strong>' + detail(item),
                     direction_html, detail(required) if required else "—"))
    body = table(("Team", "Evidence of", "Who did what", "Who directed the work", "Required implementation"),
                 rows, "Team delivery evidence") if rows else ""
    if delivery.get("team_gap"):
        body += f'<p><strong>Team scope gap.</strong> {e(delivery["team_gap"])}</p>'
    return '<details><summary>Team delivery</summary>' + body + '</details>' if body else ""


def attribution_html(attribution, records):
    if attribution is None:
        return "<p>This assessment uses the earlier format. Attribution checks are unrecorded.</p>", {}
    if not attribution:
        return "<p>No attribution checks recorded.</p>", {}

    labels = {
        "contribution": "Engineer’s contribution",
        "decision": "Who made the key decision",
        "review": "What reviewers or leads supplied",
        "outcome": "Observed outcome",
    }
    links = {}
    sections = []
    for index, (key, trace) in enumerate(attribution.items(), start=1):
        anchor = f"attribution-{index}"
        title = e(trace["title"])
        links[key] = f'<a href="#{anchor}">{title}</a>'
        observations = []
        for name, stage in trace["stages"].items():
            if "gap" in stage:
                detail = f"<strong>Unverified.</strong> {e(stage['gap'])}"
            else:
                state = ""
                if "state" in stage:
                    state = f"<strong>{e(stage['state'].replace('-', ' ').capitalize())}.</strong> "
                detail = f"{state}{e(stage['text'])} {source_html(stage['evidence'], records)}"
            observations.append(f"<dt>{labels[name]}</dt><dd>{detail}</dd>")
        if "delivery" in trace:
            handoff = trace["delivery"]
            participants = "".join(
                f"<li><strong>{e(person['name'])}</strong> · {e(DELIVERY_ROLES[person['role']])}. "
                f"{e(person['text'])} {source_html(person['evidence'], records)}</li>"
                for person in handoff["participants"]
            )
            details = f"<ul>{participants}</ul>" if participants else ""
            if handoff.get("gap"):
                details += f"<p><strong>Unverified.</strong> {e(handoff['gap'])}</p>"
            details += team_delivery_html(handoff, records)
            observations.append(f"<dt>Decision to delivery</dt><dd>{details}</dd>")
        sections.append(f'<section aria-labelledby="{anchor}"><h3 id="{anchor}">{title}</h3>'
                        f'<dl>{"".join(observations)}</dl></section>')
    return '<h2 id="work-attribution">Work attribution</h2>' + "".join(sections), links


def window_review_html(review):
    if not review:
        return ""
    links = "".join(
        f'<li><a href="{e(source["url"])}">{e(source["title"])}</a>'
        + (f' · <time>{e(source["date"])}</time>' if "date" in source else "") + "</li>"
        for source in review["sources"]
    )
    return ('<section><h2>Extended evidence review</h2>'
            f'<p>{e(review["summary"])}</p>' + (f'<ul>{links}</ul>' if links else "") + "</section>")


def scope_evidence_html(summary, *, compact=False):
    checks = []
    gap = summary.get("peer_delivery_gap")
    if gap:
        checks.append("Staff attribution gap")
    elif "peer_delivery_checked" in summary:
        checks.append("Peer delivery checked" if summary["peer_delivery_checked"] else "Staff attribution check pending")
    note = summary.get("next")
    if note:
        level = note["level"]
        label = f"{level} evidence open" if level else "Overall scope open"
        if note["status"] == "reviewed":
            label = f"{level} reviewed" if level else "Overall scope reviewed"
        checks.append(label)
    if not checks:
        return ""
    labels = e(" · ".join(checks))
    notes = [(heading, entry) for heading, entry in (("Staff attribution", gap), ("Higher scope", note)) if entry]
    if not notes:
        return f"<p><small>{labels}</small></p>"
    detail = ""
    for heading, entry in notes:
        period = entry["period"]
        links = " · ".join(f'<a href="{e(source["url"])}">{e(source["title"])}</a>' for source in entry["sources"])
        prefix = f"<strong>{e(heading)}.</strong> " if len(notes) > 1 else ""
        detail += (f'<p>{prefix}{e(entry["text"])}</p>'
                   f'<p><small>Evidence period {e(period["start"])} to {e(period["end"])}</small></p>'
                   + (f"<p>{links}</p>" if links else ""))
    if compact:
        return (f'<details data-stack-name><summary>{labels}</summary>{detail}</details>'
                f'<span data-stack-alias> · {labels}</span>')
    return f"<h3>Scope evidence status</h3><p><strong>{labels}</strong></p>{detail}"


def overall_scope_cell(row, comparison):
    summary = comparison.get("scope_evidence", {}).get(row["subject"]["id"], {})
    return e(row["overall"] or "Ungraded") + scope_evidence_html(summary, compact=True)


def scorecard_html(card, *, baseline_link=None):
    guide, records = card["guide"], card["records"]
    subject = card["subject"]
    overall = card["overall"]
    has_team_delivery = any("teams" in trace.get("delivery", {})
                            for trace in (card.get("attribution") or {}).values())
    header = (f'<p class="eyebrow">ENGINEERING REVIEW</p><h1>{e(subject["name"])}</h1>'
              f'<p>{e(subject.get("role", subject["role_family"]))} · '
              f'{card["period"]["start"]} to {card["period"]["end"]}</p>')
    if "baseline_period" in card:
        baseline = card["baseline_period"]
        header += (f'<p>Overall CLG assessment period {e(baseline["start"])} to {e(baseline["end"])}.'
                   + (f' <a href="{e(baseline_link)}">Original scorecard</a>' if baseline_link else "") + "</p>")
        if has_team_delivery:
            header += "<p>Team delivery details use the original assessment period.</p>"
    if has_team_delivery:
        header += '<p><a href="#work-attribution">Work attribution and team delivery</a></p>'
    attribution, attribution_links = attribution_html(card.get("attribution"), records)
    scope = []
    for key, check in card.get("scope_review", {}).items():
        detail = (f"<strong>Unverified.</strong> {e(check['gap'])}" if "gap" in check
                  else f"{e(check['text'])} {source_html(check['evidence'], records)}")
        scope.append(f"<dt>{e(SCOPE_CHECKS[key])}</dt><dd>{detail}</dd>")
    scope_html = f'<h3>Scope evidence</h3><dl>{"".join(scope)}</dl>' if scope else ""
    history = "".join(f'<li><time>{e(item["date"])}</time> · {e(item["text"])} '
                      f'<a href="{e(item["url"])}">Source</a></li>' for item in card.get("initiative_history", []))
    history_html = ('<h3>Initiative history outside this review</h3><ul>' + history + '</ul>') if history else ""
    overall_section = (f'<section class="summary"><h2>Overall CLG assessment</h2><p class="grade">{e(grade_text(overall))}</p>'
                       + analysis_box(overall, records, attribution_links)
                       + scope_evidence_html(scope_summary(card)) + scope_html + history_html + "</section>")
    panels = {}
    for name, result in card["scores"].items():
        score = result["score"]
        note = f"{result['coverage']}% weighted evidence graded."
        if result["coverage"] < 100 and score is not None:
            note += f" Possible full score {result['low']}–{result['high']} across the missing categories."
        if not result["rankable"]:
            note += f" Provisional score. The stack flags coverage below {card['model']['minimum_coverage']}%."
        rows = [(e(category), f"{row['weight']}%", str(row["budget"]), e(row["grade"] or "Ungraded"),
                 "—" if row["points"] is None else f"{row['points']:g}")
                for category, row in result["allocations"].items()]
        manager_result = manager_cell(subject["id"], weight=name)
        panels[name] = (f'<p class="grade">{"Ungraded" if score is None else f"{score} / 1,000"}</p><p>{note}</p>'
                        + f'<p><strong>Manager scenario.</strong> {manager_result}</p>'
                        + table(("Category", "Weight", "Budget", "Grade", "Points"), rows, name))
    cards = []
    for index, (category, item) in enumerate(card["categories"].items(), start=1):
        wording = guide["criteria"][category]["descriptions"].get(item["grade"])
        criterion = f"<p><strong>Guide criterion.</strong> {e(wording)}</p>" if wording else ""
        editor = manager_form("Manager grade", guide["criteria"][category]["descriptions"],
                              category=category, index=index)
        cards.append(f'<details><summary>{e(category)} <span>{e(grade_text(item))}</span>'
                     f'<span data-manager-category-label="{e(category)}">Add manager grade</span></summary>'
                     f"{criterion}{analysis_box(item, records, attribution_links)}{editor}</details>")
    manager = (
        '<section aria-labelledby="manager-title"><h2 id="manager-title">Manager scenario</h2>'
        "<p>Add a justified manager grade inside any category below. An optional default fills ungraded "
        "categories where the guide defines that level. A category override takes priority. "
        "Evidence grades and rank stay the same.</p>"
        + manager_form("Default grade", guide["levels"])
        + '<p><button type="button" id="manager-export">Download scenario for the stack</button> '
        '<span id="manager-export-status" role="status"></span></p></section>'
    )
    methodology = ('<details><summary>How the weighted score is calculated</summary>'
                   "<p>A grade anchor is multiplied by the category weight. The score is the weighted average "
                   "over graded categories. Coverage is the sum of their weights. The overall CLG assessment "
                   "uses the guide’s scope criteria.</p></details>")
    hypotheses = []
    for item in card["hypotheses"]:
        label = "Next-scope hypothesis" if item["kind"] == "next-scope" else "Long-range hypothesis"
        hypotheses.append(f"<details><summary>{label} <span>{e(grade_text(item))}</span></summary>"
                          + analysis_box(item, records) + "</details>")
    if hypotheses:
        hypotheses.insert(0, "<h2>Growth hypotheses</h2>")

    comparisons = []
    for ladder in card["external_ladders"]:
        comparisons.append(
            f'<details><summary>{e(ladder["name"])}</summary><p><strong>Published scope.</strong> {e(ladder["scope"])}</p>'
            f'<p><strong>Evidence fit.</strong> {e(ladder["fit"])}</p>'
            f'<p><a href="{e(ladder["url"])}">Employer framework</a> · {source_html(ladder["evidence"], records)}</p></details>'
        )
    if comparisons:
        comparisons.insert(0, "<h2>External ladder comparison</h2>")

    return page(f"Engineering review · {subject['name']}",
                header + overall_section + window_review_html(card.get("window_review"))
                + "<h2>Weighted evidence score</h2>" + model_tabs(panels) + attribution
                + manager + "<h2>Category evidence</h2>" + "".join(cards + hypotheses + comparisons) + methodology,
                manager_cards=[card])


def coverage_value(row):
    warning = ' <strong class="coverage-warning">Low evidence coverage</strong>' if not row["rankable"] else ""
    return f"{row['coverage']}%{warning}"


def category_scenario_html(scenario, *, baseline_link=None):
    def score_text(result):
        baseline, changed, delta = (result[key] for key in ("baseline", "scenario", "delta"))
        previous = baseline if baseline is not None else "—"
        current = changed if changed is not None else "—"
        difference = f" ({delta:+d})" if delta is not None else ""
        return e(f"{previous} → {current}{difference}")

    def coverage(value):
        return coverage_value({"coverage": value, "rankable": value >= scenario["model"]["minimum_coverage"]})

    rows = [(e(profile), coverage(result["baseline_coverage"]), coverage(result["scenario_coverage"]),
             score_text(result["scales"]["weighted"]), score_text(result["scales"]["delivered_scope"]))
            for profile, result in scenario["scores"].items()]
    columns = ("Weight profile", "Baseline coverage", "Scenario coverage", "Original scale", "Delivered-scope scale")
    sections = []
    scales = scenario["model"]["scales"]
    for name, item in scenario["categories"].items():
        baseline, changed = item["baseline_grade"], item["scenario_grade"]
        points = {scale: f"{anchors.get(baseline, '—')} → {anchors[changed]}" for scale, anchors in scales.items()}
        evidence = "".join(
            f'<li><a href="{e(source["url"])}">{e(source["title"])}</a>'
            + (f' · {e(source["date"])}' if "date" in source else "") + "</li>"
            for source in item["evidence"]
        )
        limit = f'<p><strong>Evidence limits.</strong> {e(item["limit"])}</p>' if "limit" in item else ""
        sections.append(
            f'<h3>{e(name)} · {e(baseline or "Ungraded")} → {e(changed)}</h3>'
            f'<p>Category points on the original scale {e(points["weighted"])} · '
            f'on the delivered-scope scale {e(points["delivered_scope"])}</p>'
            f'<p><strong>CLG criterion.</strong> {e(item["criterion"])}</p>'
            f'<p>{e(item["rationale"])}</p>{limit}<ul>{evidence}</ul>'
        )
    name = e(scenario["subject"]["name"])
    overall = e(scenario["overall_grade"] or "Ungraded")
    baseline = scenario["baseline_period"]
    period = scenario["scenario_period"]
    link = f'<p><a href="{e(baseline_link)}">Original scorecard</a></p>' if baseline_link else ""
    return page(
        f"Category grade scenario · {scenario['subject']['name']}",
        '<p class="eyebrow">ENGINEERING REVIEW · SCENARIO</p>'
        f'<h1>{name} · Category grade scenario</h1>'
        f'<p>Scenario evidence period {e(period["start"])} to {e(period["end"])}<br>'
        f'Baseline review period {e(baseline["start"])} to {e(baseline["end"])}</p>'
        f'<div class="summary"><p><strong>Overall CLG assessment</strong> {overall}</p></div>'
        '<p>Each score compares the original category grades with the scenario grades below. '
        'Both calculations use the baseline weights. Categories outside the scenario use the baseline grades.</p>'
        '<h2>Score comparison</h2>'
        + table(columns, rows, "Baseline and scenario scores") + link
        + window_review_html(scenario.get("window_review"))
        + ('<h2>Category evidence</h2>' + "".join(sections) if sections else "")
    )


def scope_comparison_panels(comparison, profile, *, show_evidence):
    scope = comparison["delivered_scope"]
    current = comparison["model"]["anchors"]
    grades = [row["grade"] for rows in comparison["category_comparisons"].values() for row in rows]
    anchors = table(("Category grade", "Weighted points", "Scope points", "Recorded category grades"),
                    [(e(grade), e(current[grade]), e(points), e(grades.count(grade)))
                     for grade, points in scope["anchors"].items()], "Grade anchors")
    notes = (
        "<details><summary>Points assigned to each category grade</summary>"
        "<p>The delivered-scope scale uses prototype point values and gives higher grades more room. "
        "The grade counts show which anchors the cohort exercises.</p>" + anchors + "</details>"
    )
    panels = {}
    for name, results in scope["comparisons"].items():
        legacy = {row["subject"]["id"]: row for row in comparison["comparisons"][name]}
        rows = []
        low_coverage = {}
        for index, row in enumerate(results):
            original = legacy[row["subject"]["id"]]
            if not row["rankable"]:
                low_coverage[index] = "low-coverage"
            rows.append((
                e(row["rank"] if row["rank"] is not None else "—"), profile(row["subject"]),
                overall_scope_cell(row, comparison),
                e(original["score"] if original["score"] is not None else "—"),
                e(row["score"] if row["score"] is not None else "—"), coverage_value(row),
            ))
        columns = ("Scope rank", "Profile", "Overall CLG assessment", "Weighted score", "Delivered-scope score", "Coverage")
        explorer = (
            f'<section data-scope-profile="{e(name)}" aria-label="Evidence behind a score gap">'
            '<h2>Evidence behind a score gap</h2>'
            '<label>First engineer <select data-scope-first></select></label> '
            '<label>Second engineer <select data-scope-second></select></label>'
            '<p data-scope-gap role="status"></p><div data-scope-overall data-stack-name></div>'
            '<p data-stack-alias>Evidence excerpts and source links are hidden in anonymous view.</p>'
            '<div data-scope-drivers></div></section>'
        )
        panels[f"Delivered scope · {name}"] = (table(columns, rows, name, row_classes=low_coverage)
                                               + notes + (explorer if show_evidence else ""))
    return panels


def scope_comparison_data(comparison, cards, aliases):
    def observation(item):
        return {key: item[key] for key in ("grade", "rationale", "limit", "text", "gap", "evidence") if key in item}

    people = {}
    for card in cards:
        subject = card["subject"]
        overall = observation(card["overall"])
        categories = {name: observation(item) for name, item in card["categories"].items()}
        scope_review = {key: observation(item) for key, item in card.get("scope_review", {}).items()}
        refs = {ref for item in (overall, *categories.values(), *scope_review.values()) for ref in item.get("evidence", [])}
        team_delivery = []
        for trace in (card.get("attribution") or {}).values():
            delivery = trace.get("delivery", {})
            if not delivery.get("teams"):
                continue
            teams = []
            for team in delivery["teams"]:
                row = {**team, "role": TEAM_DELIVERY_ROLES[team["role"]]}
                if direction := team.get("direction"):
                    row["direction"] = {**direction, "credit": TEAM_DIRECTION[direction["credit"]]}
                teams.append(row)
                refs.update(team["evidence"])
                for field in ("direction", "required_work"):
                    refs.update(team.get(field, {}).get("evidence", []))
            team_delivery.append({"title": trace["title"], "teams": teams, "gap": delivery.get("team_gap")})
        people[subject["id"]] = {
            "name": subject["name"], "alias": aliases[subject["id"]],
            "overall": overall, "categories": categories, "scope_review": scope_review,
            **({"team_delivery": team_delivery, "team_period": card.get("baseline_period", card["period"])}
               if team_delivery else {}),
            "records": {key: {"title": row["title"], "url": row["url"]}
                        for key, row in card.get("records", {}).items() if key in refs},
        }
    return {
        "people": people, "weights": comparison["model"]["profiles"],
        "weighted": comparison["comparisons"], "weightedAnchors": comparison["model"]["anchors"],
        "scope": comparison["delivered_scope"]["comparisons"],
        "scopeAnchors": comparison["delivered_scope"]["anchors"],
        "scopeLabels": SCOPE_CHECKS,
    }


def scope_comparison_script(comparison, cards, aliases, baseline_cards):
    data = scope_comparison_data(comparison, cards, aliases)
    if baseline_cards:
        data["baseline"] = scope_comparison_data(comparison["baseline"], baseline_cards, aliases)
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    script = Path(__file__).with_name("delivered-scope.js").read_text(encoding="utf-8")
    return f'<script id="delivered-scope-data" type="application/json">{payload}</script><script>{script}</script>'


def comparison_panels(comparison, profile, show_manager):
    has_scope = "delivered_scope" in comparison
    panels = scope_comparison_panels(comparison, profile, show_evidence=show_manager) if has_scope else {}
    for name, results in comparison["comparisons"].items():
        low_coverage = {index: "low-coverage" for index, row in enumerate(results) if not row["rankable"]}
        columns = ("Score rank", "Profile", "Overall CLG assessment", "Weighted score", "Coverage")
        rows = [(e(row["rank"] if row["rank"] is not None else "—"), profile(row["subject"]),
                 overall_scope_cell(row, comparison), e(row["score"] if row["score"] is not None else "—"),
                 coverage_value(row)) + (
                     (manager_cell(row["subject"]["id"], weight=name),) if show_manager else ()
                 ) for row in results]
        if show_manager:
            columns += ("Manager scenario",)
        panels[f"Weighted · {name}"] = table(columns, rows, name, row_classes=low_coverage)
    for name, results in comparison["category_comparisons"].items():
        columns = ("Rank", "Profile", "Category grade", "Score", "Confidence")
        rows = [(e(row["rank"] if row["rank"] is not None else "—"), profile(row["subject"]),
                 e(row["grade"] or "Ungraded"), e(row["score"] if row["score"] is not None else "—"),
                 e(row["confidence"] or "—")) + (
                     (manager_cell(row["subject"]["id"], category=name),) if show_manager else ()
                 ) for row in results]
        if show_manager:
            columns += ("Manager scenario",)
        panels[f"Category · {name}"] = table(columns, rows, name)
    return panels


def comparison_html(comparison, *, scorecard_links=None, manager_cards=(), baseline_links=None, baseline_cards=()):
    subjects = next(iter(comparison["comparisons"].values()))
    ordered = sorted((row["subject"]["id"] for row in subjects),
                     key=lambda key: fingerprint([comparison["period"], key]))
    aliases = {key: f"Engineer {index}" for index, key in enumerate(ordered, start=1)}

    def profile(subject, links):
        name = e(subject["name"])
        key = subject["id"]
        link = (links or {}).get(key)
        label = f'<a href="{e(link)}">{name}</a>' if link else name
        return (f'<span data-stack-name>{label}</span>'
                f'<span data-stack-alias>{e(aliases[key])}</span>')

    panels = comparison_panels(comparison, lambda subject: profile(subject, scorecard_links), bool(manager_cards))
    baseline_comparison = comparison.get("baseline")
    baseline_panels = None
    period_switch = ""
    current = comparison["period"]
    period = f'{e(current["start"])} to {e(current["end"])}'
    if baseline_comparison:
        original = baseline_comparison["period"]
        baseline_panels = comparison_panels(baseline_comparison, lambda subject: profile(subject, baseline_links),
                                            bool(baseline_cards))
        year_end = (current["start"][5:] == "01-01" and original["start"][5:] == "07-01"
                    and current["start"][:4] == original["start"][:4]
                    and current["end"] == original["end"] and current["end"][:4] == current["start"][:4])
        previous_label, current_label = ("H2", "Full year") if year_end else ("Original", "Extended period")
        period_switch = (
            '<fieldset id="score-period"><legend>Score period</legend>'
            f'<label><input type="radio" name="score-period" value="baseline"> {previous_label}</label> '
            f'<label><input type="radio" name="score-period" value="current" checked> {current_label}</label>'
            '</fieldset>'
        )
        period = (f'<span data-review-window="current">{period}</span>'
                  f'<span data-review-window="baseline" hidden>{e(original["start"])} to {e(original["end"])}</span>')
    manager = ""
    if manager_cards:
        manager = (
            '<section aria-labelledby="manager-title"><h2 id="manager-title">Manager scenarios</h2>'
            "<p>Edit in a scorecard and import its downloaded scenario here. "
            "The scenario column is separate from evidence scores, coverage and rank."
            + (" Each scenario applies to the score period it was downloaded from." if baseline_comparison else "")
            + "</p>"
            '<label for="manager-import">Import manager scenario files</label> '
            '<input id="manager-import" type="file" accept=".json,application/json" multiple> '
            '<button type="button" id="manager-clear">Clear scenarios from this stack</button>'
            '<p id="manager-import-status" role="status"></p></section>'
        )
    baseline = comparison.get("baseline_period")
    period_note = (f'<p>Overall CLG assessments use the {e(baseline["start"])} to '
                   f'{e(baseline["end"])} review period.</p>' if baseline else "")
    return page(
        "Engineering review comparison",
        f'<p class="eyebrow">ENGINEERING REVIEW</p><h1>Cohort comparison</h1>'
        f'<p>{e(comparison["role_family"])} · {period}</p>'
        + period_note +
        '<p><label><input id="anonymous-stack" type="checkbox" aria-describedby="anonymous-description"> '
        'Anonymous calibration view</label><br><small id="anonymous-description">'
        'Hide names, individual scorecard links and identifying evidence on screen. '
        'Use a blind evidence packet for grading.</small></p>'
        f"<p>Overall CLG assessments use the guide’s scope criteria. Weighted views sort all available scores "
        f"highest to lowest. Profiles below "
        f"{comparison['model']['minimum_coverage']}% weighted evidence coverage are highlighted. "
        f"Their scores and ranks are provisional. Tied scores share a rank. "
        f"Scope evidence status describes the work reviewed for the overall CLG assessment.</p>"
        + manager + period_switch + model_tabs(panels, "Compare by", baseline_panels=baseline_panels)
        + (scope_comparison_script(comparison, manager_cards, aliases, baseline_cards)
           if "delivered_scope" in comparison and manager_cards else ""),
        manager_cards=manager_cards,
        baseline_cards=baseline_cards,
    )

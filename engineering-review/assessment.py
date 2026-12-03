"""Validate reviewer-authored goals and conclusions against the evidence ledger."""

from evidence import SCHEMA, day, mapping, require, sequence, text, web_url
from rubric import ANCHORS, CONFIDENCE, NEXT_SCOPE_STATUSES


ASSESSMENT_SCHEMA = 6
ATTRIBUTION_STAGES = ("contribution", "decision", "review", "outcome")
DELIVERY_ROLES = {
    "decision": "Decision and direction",
    "adoption": "Adoption and handoff",
    "implementation": "Implementation",
    "validation": "Validation",
    "rollout": "Rollout",
}
OUTCOME_STATES = {"blocked", "decision", "draft", "in-review", "landed", "merged",
                  "prototype", "published", "verified"}
SHIPMENT_STATES = {"landed", "merged", "published"}
TEAM_DELIVERY_ROLES = {
    "shipped": "Implementation shipped",
    "review": "Review or advice",
    "adoption": "Downstream adoption",
    "validation": "Validation",
    "open": "Open or unverified",
}
TEAM_DIRECTION = {
    "subject": "Directed by subject",
    "shared": "Shared direction",
    "independent": "Independent direction",
}
SCOPE_CHECKS = {
    "direction": "Decision and scope",
    "delivery": "Delivery and attribution",
    "continuity": "Continuity of responsibility",
}


def validate_assessment(raw, bundle, guide):
    raw = mapping(raw, "assessment")
    version = raw.get("version")
    require(version in (SCHEMA, 2, 3, 4, 5, ASSESSMENT_SCHEMA), "Unsupported assessment version")
    has_attribution = version >= 2
    require(has_attribution or "attribution" not in raw, "Attribution requires assessment version 2 or later")
    records = {record["id"]: record for record in bundle["records"]}

    def evidence(value, location, required=False):
        ids = [text(key, f"{location} evidence ID") for key in sequence(value, f"{location} evidence")]
        require(len(set(ids)) == len(ids), f"{location}: duplicate evidence reference")
        unknown = set(ids) - records.keys()
        require(not unknown, f"{location}: unknown evidence ID(s): {', '.join(sorted(unknown))}")
        require(not required or ids, f"{location}: supply evidence")
        return ids

    def in_period_evidence(value, location):
        ids = evidence(value, location, required=True)
        period = bundle["period"]
        require(all(period["start"] <= records[source]["date"] <= period["end"] for source in ids),
                f"{location}: supply in-period evidence and put other dates in initiative history")
        return ids

    def scope_observation(value, location):
        entry = mapping(value, location)
        return {"text": text(entry.get("text"), location),
                "evidence": in_period_evidence(entry.get("evidence", []), location)}

    def team_delivery(value, location):
        item = mapping(value, location)
        role = text(item.get("role"), f"{location} role")
        require(role in TEAM_DELIVERY_ROLES, f"{location}: unknown team role {role}")
        checked = {"team": text(item.get("team"), f"{location} team"), "role": role,
                   "actor": text(item.get("actor"), f"{location} actor"), **scope_observation(item, location)}
        if role == "shipped":
            state = text(item.get("state"), f"{location} delivery state")
            require(state in SHIPMENT_STATES | {"verified"}, f"{location}: supply a landed or verified delivery state")
            require(any(records[key]["state"] == state and records[key]["source"] != "jira"
                        for key in checked["evidence"]),
                    f"{location}: cite a primary record matching the delivery state")
            checked["state"] = state
        else:
            require("state" not in item and "required_work" not in item,
                    f"{location}: credit a delivery state or required implementation only for shipped work")
        if "direction" in item:
            direction = mapping(item["direction"], f"{location} direction")
            credit = text(direction.get("credit"), f"{location} direction credit")
            require(credit in TEAM_DIRECTION, f"{location}: unknown direction credit {credit}")
            checked["direction"] = {"lead": text(direction.get("lead"), f"{location} lead"), "credit": credit,
                                    **scope_observation(direction, f"{location} direction")}
        if "required_work" in item:
            checked["required_work"] = scope_observation(item["required_work"], f"{location} required work")
        return checked

    def delivery(value, location):
        value = mapping(value, location)
        participants = []
        for entry in sequence(value.get("participants", []), f"{location} participants"):
            entry = mapping(entry, f"{location} participant")
            name = text(entry.get("name"), f"{location} participant name")
            role = text(entry.get("role"), f"{location} participant role")
            require(role in DELIVERY_ROLES, f"{location}: unknown participant role {role}")
            participants.append({"name": name, "role": role,
                                 "text": text(entry.get("text"), f"{location} participant action"),
                                 "evidence": evidence(entry.get("evidence", []), f"{location} {name}", required=True)})
        result = {"participants": participants}
        if "gap" in value:
            result["gap"] = text(value["gap"], f"{location} gap")
        require(participants or "gap" in result, f"{location}: name sourced participants or record a gap")
        if version >= 5 or "teams" in value or "team_gap" in value:
            teams = [team_delivery(team, f"{location} team {index}")
                     for index, team in enumerate(sequence(value.get("teams", []), f"{location} teams"), 1)]
            result["teams"] = teams
            if "team_gap" in value:
                result["team_gap"] = text(value["team_gap"], f"{location} team gap")
            require(teams or "team_gap" in result, f"{location}: record team delivery evidence or a team scope gap")
        return result

    attribution = {}
    if has_attribution:
        for key, entry in mapping(raw.get("attribution", {}), "attribution").items():
            text(key, "attribution ID")
            location = f"attribution {key}"
            entry = mapping(entry, location)
            stages = mapping(entry.get("stages"), f"{location} stages")
            require(set(stages) == set(ATTRIBUTION_STAGES),
                    f"{location}: include contribution, decision, review and outcome")
            checked = {}
            for stage in ATTRIBUTION_STAGES:
                label = f"{location} {stage}"
                observation = mapping(stages[stage], label)
                if "gap" in observation:
                    require(stage != "contribution" and set(observation) == {"gap"},
                            f"{label}: give a sourced observation or a gap, and always source the contribution")
                    checked[stage] = {"gap": text(observation["gap"], f"{label} gap")}
                    continue
                detail = text(observation.get("text"), f"{label} text")
                sources = evidence(observation.get("evidence", []), label, required=True)
                checked[stage] = {"text": detail, "evidence": sources}
                if stage == "outcome":
                    state = text(observation.get("state"), f"{label} state")
                    require(state in OUTCOME_STATES, f"{label}: use an observed outcome state or record a gap")
                    require(any(records[source].get("state") == state
                                and (state not in SHIPMENT_STATES or records[source].get("source") != "jira")
                                for source in sources), f"{label}: cite a source that records {state}")
                    checked[stage]["state"] = state
            trace = {"title": text(entry.get("title"), f"{location} title"), "stages": checked}
            if version >= 3 or "delivery" in entry:
                handoff = delivery(entry.get("delivery", {}), f"{location} decision to delivery")
                if checked["outcome"].get("state") in SHIPMENT_STATES:
                    require("gap" in handoff or any(person["role"] in {"implementation", "rollout"}
                                                     for person in handoff["participants"]),
                            f"{location}: identify who implemented or rolled out the outcome, or record a gap")
                trace["delivery"] = handoff
            attribution[key] = trace

    def grade(value, descriptions, location, check_attribution=True):
        value = mapping(value, location)
        picked = value.get("grade")
        confidence = value.get("confidence")
        require(picked is None or isinstance(picked, str) and picked in descriptions,
                f"{location}: grade is missing from the guide")
        require(picked is None and confidence is None or picked is not None and isinstance(confidence, str) and confidence in CONFIDENCE,
                f"{location}: use high, moderate or limited confidence for graded evidence")
        item = {"grade": picked, "confidence": confidence,
                "evidence": evidence(value.get("evidence", []), location, required=bool(picked))}
        for field in ("rationale", "limit", "next_test"):
            if field in value:
                item[field] = text(value[field], f"{location} {field}")
        require(not picked or item.get("rationale"), f"{location}: explain the grade")
        if has_attribution and check_attribution:
            ids = [text(key, f"{location} attribution ID")
                   for key in sequence(value.get("attribution", []), f"{location} attribution")]
            require(len(set(ids)) == len(ids), f"{location}: duplicate attribution reference")
            unknown = set(ids) - attribution.keys()
            require(not unknown, f"{location}: unknown attribution ID(s): {', '.join(sorted(unknown))}")
            require(not picked or ids, f"{location}: supply checked attribution before assigning a grade")
            item["attribution"] = ids
        return item

    category_source = mapping(raw.get("categories", {}), "category assessments")
    unknown = set(category_source) - set(guide["criteria"])
    require(not unknown, f"Unknown CLG category: {', '.join(sorted(unknown))}")
    categories = {
        category: grade(category_source.get(category, {}), details["descriptions"], category)
        for category, details in guide["criteria"].items()
    }
    overall = grade(raw.get("overall", {}), guide["levels"], "Overall assessment")
    level = ANCHORS.get(overall["grade"], 0)
    staff_check = version >= 6 and level >= ANCHORS["IC4"]
    multi_team_check = version >= 5 and level >= ANCHORS["IC5"]
    scope_needed = staff_check or (version >= 4 and level >= ANCHORS["IC5"])
    scope_review = None
    if scope_needed or "scope_review" in raw:
        scope = mapping(raw.get("scope_review", {}), "Overall CLG scope review")
        scope_review = {}
        for key, title in SCOPE_CHECKS.items():
            entry = mapping(scope.get(key, {}), title)
            observation_required = scope_needed and (key != "continuity" or level >= ANCHORS["IC6"])
            if "gap" in entry:
                require(not observation_required and set(entry) == {"gap"},
                        f"{title}: supply observed in-period evidence for this overall CLG level")
                scope_review[key] = {"gap": text(entry["gap"], f"{title} gap")}
            else:
                observation = scope_observation(entry, title)
                if key == "delivery":
                    require(any(records[source]["state"] in SHIPMENT_STATES | {"verified"}
                                and records[source]["source"] != "jira" for source in observation["evidence"]),
                            f"{title}: cite a primary record of a landed or verified outcome")
                scope_review[key] = observation
    if staff_check or multi_team_check:
        subject = bundle["subject"]["name"].casefold()
        directed_teams = []
        for key in overall["attribution"]:
            handoff = attribution[key]["delivery"]
            rows = [row for row in handoff.get("teams", [])
                    if row["role"] == "shipped" and "required_work" in row
                    and row.get("direction", {}).get("credit") in {"subject", "shared"}]
            if staff_check:
                peers = [person for person in handoff["participants"]
                         if person["role"] in {"implementation", "rollout"} and person["name"].casefold() != subject]
                if not any(row["actor"].casefold() == peer["name"].casefold()
                           and set(row["evidence"]).intersection(peer["evidence"])
                           for row in rows for peer in peers):
                    continue
            directed_teams.append({row["team"].casefold() for row in rows})
        if staff_check:
            require(directed_teams,
                    "Overall CLG scope: link required work delivered by a named teammate under the subject’s "
                    "direction or shared direction")
        if multi_team_check:
            require(any(len(teams) > 1 for teams in directed_teams),
                    "Overall CLG scope: link required implementation shipped by multiple teams under the subject’s "
                    "direction or shared direction on one initiative")
    peer_delivery_gap = None
    if "peer_delivery_gap" in raw:
        require(not staff_check and level >= ANCHORS["IC4"],
                "A peer delivery gap can only document a retained legacy Staff or higher assessment")
        peer_delivery_gap = scope_observation(raw["peer_delivery_gap"], "Peer delivery evidence gap")
    next_scope = None
    if "next_scope" in raw or (version >= 6 and 0 < level < ANCHORS["IC8"]):
        note = mapping(raw.get("next_scope"), "Next scope evidence")
        status = text(note.get("status"), "Next scope status")
        require(status in NEXT_SCOPE_STATUSES, "Next scope status must be open or reviewed")
        sources = note.get("evidence", [])
        next_scope = {"status": status, "text": text(note.get("text"), "Next scope evidence"),
                      "evidence": in_period_evidence(sources, "Next scope evidence") if sources or status == "reviewed"
                      else evidence(sources, "Next scope evidence")}
    history = []
    for entry in sequence(raw.get("initiative_history", []), "Initiative history"):
        entry = mapping(entry, "Initiative history entry")
        date = day(entry.get("date"), "Initiative history date").isoformat()
        period = bundle["period"]
        require(not period["start"] <= date <= period["end"], "Initiative history dates must be outside the review period")
        history.append({"date": date, "text": text(entry.get("text"), "Initiative history context"),
                        "url": web_url(entry.get("url"), "Initiative history source")})

    def statements(values, label):
        items = []
        for entry in sequence(values, label):
            entry = mapping(entry, label)
            items.append({"text": text(entry.get("text"), f"{label} text"),
                          "evidence": evidence(entry.get("evidence", []), label, required=True)})
        return items

    goals = []
    for entry in sequence(raw.get("goals", []), "goals"):
        entry = mapping(entry, "goal")
        title = text(entry.get("title"), "goal title")
        kind = entry.get("kind", "candidate")
        require(kind in {"assignment", "candidate", "agreed"}, f"{title}: unknown goal kind {kind}")
        goals.append({"title": title, "kind": kind, "objective": text(entry.get("objective"), f"{title} objective"),
                      "evidence": evidence(entry.get("evidence", []), title, required=kind != "candidate"),
                      "deliverables": statements(entry.get("deliverables", []), f"{title} deliverables")})

    sections = []
    for section in sequence(raw.get("sections", []), "self-assessment sections"):
        section = mapping(section, "self-assessment section")
        title = text(section.get("title"), "section title")
        items = statements(section.get("items", []), title)
        require(bool(items), f"{title}: add at least one statement")
        sections.append({"title": title, "items": items})

    hypotheses = []
    for entry in sequence(raw.get("hypotheses", []), "growth hypotheses"):
        entry = mapping(entry, "growth hypothesis")
        label = text(entry.get("kind"), "hypothesis kind")
        require(label in {"next-scope", "long-range"}, f"Unknown hypothesis kind: {label}")
        hypothesis = grade(entry, guide["levels"], label, check_attribution=False)
        require(hypothesis.get("grade") and hypothesis.get("next_test") and hypothesis.get("limit"),
                f"{label}: supply a level, assumptions or limits, and a way to test it")
        hypotheses.append({**hypothesis, "kind": label})
    require(len({item["kind"] for item in hypotheses}) == len(hypotheses), "Duplicate hypothesis kind")

    comparisons = []
    for entry in sequence(raw.get("external_ladders", []), "external ladders"):
        entry = mapping(entry, "external ladder")
        comparisons.append({
            "name": text(entry.get("name"), "ladder name"),
            "url": web_url(entry.get("url"), "ladder source URL"),
            "scope": text(entry.get("scope"), "ladder scope"),
            "fit": text(entry.get("fit"), "ladder fit"),
            "evidence": evidence(entry.get("evidence", []), "ladder fit", required=True),
        })

    selected = evidence(raw.get("communication_evidence", []), "self-assessment communication")
    observed_traces = {record["id"] for record in bundle["records"] if record.get("communication")}
    require(set(selected) <= observed_traces, "Communication selections must reference evidence with a trace")
    assessment = {"overall": overall, "categories": categories, "goals": goals, "sections": sections,
                  "hypotheses": hypotheses, "external_ladders": comparisons, "communication_evidence": selected}
    if has_attribution:
        assessment["attribution"] = attribution
    if scope_review is not None:
        assessment["scope_review"] = scope_review
    if staff_check:
        assessment["peer_delivery_checked"] = True
    if peer_delivery_gap:
        assessment["peer_delivery_gap"] = peer_delivery_gap
    if next_scope:
        assessment["next_scope"] = next_scope
    if history:
        assessment["initiative_history"] = sorted(history, key=lambda entry: entry["date"])
    for field in ("context", "growth"):
        if field in raw:
            assessment[field] = text(raw[field], field)
    return assessment

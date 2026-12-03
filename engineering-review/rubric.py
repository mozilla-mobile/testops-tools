"""Mozilla CLG parsing and deterministic, evidence-coverage-aware scoring."""

import csv
import hashlib
import json

from evidence import mapping, read_json, require, text


ANCHORS = {
    "IC1": 350, "IC2": 450, "IC3": 550, "IC4": 650, "IC5": 750,
    "IC6": 850, "IC6.5": 900, "IC7": 950, "IC8": 1000,
}
DELIVERED_SCOPE_ANCHORS = {
    "IC1": 25, "IC2": 100, "IC3": 200, "IC4": 375, "IC5": 650,
    "IC6": 900, "IC6.5": 935, "IC7": 970, "IC8": 1000,
}
BAND_FLOORS = {
    "IC1": 350, "IC2": 400, "IC3": 500, "IC4": 600, "IC5": 700,
    "IC6": 800, "IC6.5": 875, "IC7": 925, "IC8": 975,
}
DEFAULT_WEIGHTS = {
    "Task Size": (4, 3, 3),
    "Complexity": (12, 15, 8),
    "Risk Management": (10, 14, 10),
    "Domain Expertise": (14, 20, 9),
    "Strategy": (11, 8, 12),
    "Influence": (9, 7, 13),
    "Responsibility / Direction": (14, 13, 16),
    "Communication": (10, 8, 14),
    "Change Management": (7, 4, 8),
    "Team Contributions": (6, 5, 4),
    "Diversity, Equity & Inclusion": (3, 3, 3),
}
PROFILES = ("General IC", "Architecture and reliability", "Cross-team delivery")
CONFIDENCE = {"high", "moderate", "limited"}
NEXT_SCOPE_STATUSES = {"open", "reviewed"}


def load_guide(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = [[cell.strip() for cell in row] for row in csv.reader(source) if any(cell.strip() for cell in row)]
    require(len(rows) >= 3, "CLG CSV requires a titles row, a level codes row and criteria")
    titles, codes = rows[0][1:], rows[1][1:]
    require(len(codes) == len(titles) and tuple(codes) == tuple(ANCHORS) and all(titles),
            "Expected Mozilla CLG level columns IC1 through IC8, including IC6.5")
    guide = {"levels": dict(zip(codes, titles)), "criteria": {}, "overall": {}}
    group = ""
    for name, *cells in rows[2:]:
        require(len(cells) <= len(codes), f"Unexpected columns in CLG row {name}")
        if not any(cells):
            group = name
            continue
        require(bool(name), "CLG criterion has no name")
        descriptions = {key: value for key, value in zip(codes, cells) if value}
        if name.casefold() == "one liner":
            guide["overall"] = descriptions
        else:
            require(name not in guide["criteria"], f"Duplicate CLG category {name}")
            guide["criteria"][name] = {"group": group, "descriptions": descriptions}
    require(guide["criteria"], "CLG CSV contains no criteria")
    return guide


def load_weights(guide, path=None):
    if path:
        return validate_weights(guide, read_json(path))
    require(set(guide["criteria"]) == set(DEFAULT_WEIGHTS), "Supply --weights for a guide with different category names")
    profiles = {name: {category: values[index] for category, values in DEFAULT_WEIGHTS.items()}
                for index, name in enumerate(PROFILES)}
    return validate_weights(guide, {"profiles": profiles})


def validate_weights(guide, settings):
    categories = set(guide["criteria"])
    settings = mapping(settings, "weight settings")
    profiles = mapping(settings.get("profiles"), "weight profiles")
    minimum = settings.get("minimum_coverage", 85)
    require(type(minimum) is int and 1 <= minimum <= 100, "minimum_coverage must be a whole percent from 1 to 100")
    require(bool(profiles), "Supply at least one weight profile")
    for name, values in profiles.items():
        text(name, "weight profile name")
        mapping(values, f"{name} weights")
        require(set(values) == categories, f"{name}: supply one weight for each CLG category")
        require(all(type(value) is int and 0 <= value <= 100 for value in values.values()),
                f"{name}: weights must be whole percentages from 0 to 100")
        require(sum(values.values()) == 100, f"{name}: weights must total 100")
    return {"profiles": profiles, "minimum_coverage": minimum}


def fingerprint(data):
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def round_half_up(numerator, denominator):
    return (2 * numerator + denominator) // (2 * denominator)


def illustrative_band(score):
    return max((level for level, floor in BAND_FLOORS.items() if score is not None and score >= floor),
               key=BAND_FLOORS.get, default=None)


def score_categories(categories, weights, minimum, *, anchors=ANCHORS):
    coverage = 0
    total = 0
    allocations = {}
    for category, weight in weights.items():
        grade = categories.get(category, {}).get("grade")
        anchor = anchors.get(grade)
        earned = None
        if anchor is not None:
            coverage += weight
            total += weight * anchor
            earned = weight * anchor / 100
        allocations[category] = {"weight": weight, "budget": weight * 10, "grade": grade, "points": earned}
    score = round_half_up(total, coverage) if coverage else None
    eligible = coverage >= minimum
    band = illustrative_band(score) if eligible and anchors == ANCHORS else None
    missing = 100 - coverage
    return {
        "score": score, "coverage": coverage, "band": band, "rankable": eligible,
        "low": round_half_up(total + missing * anchors["IC1"], 100),
        "high": round_half_up(total + missing * anchors["IC8"], 100),
        "allocations": allocations,
    }


def make_scorecard(bundle, assessment, guide, weights):
    referenced = set(assessment["overall"]["evidence"])
    for item in [*assessment["categories"].values(), *assessment["hypotheses"], *assessment["external_ladders"]]:
        referenced.update(item["evidence"])
    for check in assessment.get("scope_review", {}).values():
        referenced.update(check.get("evidence", []))
    for key in ("next_scope", "peer_delivery_gap"):
        referenced.update(assessment.get(key, {}).get("evidence", []))
    attribution = assessment.get("attribution")
    if attribution is not None:
        for trace in attribution.values():
            for stage in trace["stages"].values():
                referenced.update(stage.get("evidence", []))
            delivery = trace.get("delivery", {})
            for participant in delivery.get("participants", []):
                referenced.update(participant["evidence"])
            for team in delivery.get("teams", []):
                referenced.update(team["evidence"])
                for field in ("direction", "required_work"):
                    referenced.update(team.get(field, {}).get("evidence", []))
    return {
        "version": bundle["version"],
        "subject": bundle["subject"],
        "period": bundle["period"],
        "guide": guide,
        "model": {**weights, "anchors": ANCHORS, "bands": BAND_FLOORS},
        "overall": assessment["overall"],
        "categories": assessment["categories"],
        **({"attribution": attribution} if attribution is not None else {}),
        **{key: assessment[key] for key in ("scope_review", "initiative_history", "next_scope", "peer_delivery_checked",
                                              "peer_delivery_gap")
           if key in assessment},
        "hypotheses": assessment["hypotheses"],
        "external_ladders": assessment["external_ladders"],
        "records": {row["id"]: row for row in bundle["records"] if row["id"] in referenced},
        "scores": {name: score_categories(assessment["categories"], values, weights["minimum_coverage"])
                   for name, values in weights["profiles"].items()},
    }


def rank_rows(rows):
    rows.sort(key=lambda row: (row["score"] is None, -(row["score"] or 0),
                               row["subject"]["name"].casefold(), row["subject"]["id"]))
    last_score = None
    rank = None
    for position, row in enumerate(rows, start=1):
        if row["score"] is None:
            row["rank"] = None
            continue
        if row["score"] != last_score:
            rank = position
            last_score = row["score"]
        row["rank"] = rank
    return rows


def weighted_comparisons(scorecards, settings, *, anchors=ANCHORS):
    result = {}
    for profile, weights in settings["profiles"].items():
        rows = []
        for card in scorecards:
            outcome = score_categories(card["categories"], weights, settings["minimum_coverage"], anchors=anchors)
            rows.append({
                "subject": card["subject"], "overall": card["overall"].get("grade"),
                "score": outcome["score"], "coverage": outcome["coverage"],
                **({"band": illustrative_band(outcome["score"])} if anchors == ANCHORS else {}),
                "rankable": outcome["rankable"],
            })
        result[profile] = rank_rows(rows)
    return result


def scope_summary(card):
    overall = card["overall"].get("grade")
    def linked_note(note):
        sources = [{key: card["records"][source][key] for key in ("title", "url")} for source in note["evidence"]]
        return {"text": note["text"], "sources": sources, "period": card.get("baseline_period", card["period"])}

    gap = card.get("peer_delivery_gap")
    assessment = card.get("window_review", {}).get("next_scope")
    if assessment:
        assessment = {**assessment, "period": card["period"]}
    elif "next_scope" in card:
        note = card["next_scope"]
        assessment = {"status": note["status"], **linked_note(note)}
    level = next((grade for grade in ANCHORS if ANCHORS[grade] > ANCHORS.get(overall, 0)), None) if overall else None
    return {
        **({"peer_delivery_checked": bool(card.get("peer_delivery_checked"))}
           if ANCHORS.get(overall, 0) >= ANCHORS["IC4"] else {}),
        **({"peer_delivery_gap": linked_note(gap)} if gap else {}),
        **({"next": {"level": level, **assessment}} if assessment else {}),
    }


def compare_scorecards(scorecards, *, delivered_scope=False):
    require(bool(scorecards), "Supply at least one compiled scorecard")
    first = scorecards[0]
    require(first["model"].get("anchors") == ANCHORS and first["model"].get("bands") == BAND_FLOORS,
            "Scorecard uses unsupported grade anchors or bands. Rebuild the source packet.")
    settings = validate_weights(first["guide"], first["model"])
    for card in scorecards[1:]:
        require(card["period"] == first["period"], "Compare scorecards from the same review period")
        require(card.get("baseline_period") == first.get("baseline_period"),
                "Compare scorecards with the same baseline review period")
        require(card["subject"]["role_family"] == first["subject"]["role_family"],
                "Compare scorecards from the same role family")
        require(fingerprint(card["guide"]) == fingerprint(first["guide"]), "Compare scorecards using the same guide")
        require(fingerprint(card["model"]) == fingerprint(first["model"]), "Compare scorecards using the same scoring model")
    require(len({card["subject"]["id"] for card in scorecards}) == len(scorecards),
            "Supply one scorecard per subject ID")
    categories = {}
    for category in first["guide"]["criteria"]:
        rows = []
        for card in scorecards:
            item = card["categories"].get(category, {})
            grade = item.get("grade")
            rows.append({"subject": card["subject"], "grade": grade, "confidence": item.get("confidence"),
                         "score": ANCHORS.get(grade)})
        categories[category] = rank_rows(rows)
    comparison = {"period": first["period"], "role_family": first["subject"]["role_family"],
                  "model": first["model"], "comparisons": weighted_comparisons(scorecards, settings),
                  "category_comparisons": categories}
    scope_evidence = {card["subject"]["id"]: summary for card in scorecards if (summary := scope_summary(card))}
    if scope_evidence:
        comparison["scope_evidence"] = scope_evidence
    if "baseline_period" in first:
        comparison["baseline_period"] = first["baseline_period"]
    if delivered_scope:
        comparison["delivered_scope"] = {
            "anchors": DELIVERED_SCOPE_ANCHORS,
            "comparisons": weighted_comparisons(scorecards, settings, anchors=DELIVERED_SCOPE_ANCHORS),
        }
    return comparison

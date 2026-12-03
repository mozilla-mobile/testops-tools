"""Calculate a standalone scenario from evidence-linked category grades."""

from evidence import SCHEMA, day, mapping, require, sequence, text, web_url
from rubric import (
    ANCHORS, CONFIDENCE, DELIVERED_SCOPE_ANCHORS, NEXT_SCOPE_STATUSES, fingerprint, score_categories, validate_weights,
)


def scenario_sources(values, label, *, allow_empty=False):
    sources = []
    for value in sequence(values, f"{label} evidence"):
        source = mapping(value, f"{label} source")
        entry = {
            "title": text(source.get("title"), f"{label} source title"),
            "url": web_url(source.get("url"), f"{label} source URL"),
        }
        if "date" in source:
            entry["date"] = day(source["date"], f"{label} source date").isoformat()
        sources.append(entry)
    require(sources or allow_empty, f"{label} requires at least one evidence link")
    return sources


def build_category_scenario(card, raw):
    require(raw.get("subject_id") == card["subject"]["id"], "Scenario subject_id must match the baseline scorecard")
    period = mapping(raw.get("period"), "Scenario period")
    start, end = (day(period.get(bound), f"Scenario {bound}") for bound in ("start", "end"))
    baseline = card["period"]
    require(start <= day(baseline["start"], "Baseline start") <= day(baseline["end"], "Baseline end") <= end,
            "Scenario period must include the baseline review period")
    require(card["model"].get("anchors") == ANCHORS, "Unsupported baseline score anchors")
    weights = validate_weights(card["guide"], card["model"])
    overrides = mapping(raw.get("categories", {}), "Scenario categories")
    review = raw.get("window_review")
    if review is not None:
        review = mapping(review, "Evidence window review")
        sources = scenario_sources(review.get("sources", []), "Evidence window review", allow_empty=True)
        for source in sources:
            if "date" in source:
                require(start.isoformat() <= source["date"] <= end.isoformat(),
                        "Evidence window review source date must be within the scenario period")
        next_scope = review.get("next_scope")
        review = {"summary": text(review.get("summary"), "Evidence window review summary"), "sources": sources}
        if next_scope is not None:
            next_scope = mapping(next_scope, "Extended next scope evidence")
            status = text(next_scope.get("status"), "Extended next scope status")
            require(status in NEXT_SCOPE_STATUSES, "Extended next scope status must be open or reviewed")
            require(sources or status == "open", "Extended next scope review requires a linked source")
            review["next_scope"] = {"status": status, "text": text(next_scope.get("text"), "Extended next scope evidence"),
                                    "sources": sources}
    require(overrides or review, "Supply at least one scenario category or an evidence window review")

    criteria = card["guide"]["criteria"]
    categories = card["categories"]
    changes = {}
    adjusted = dict(categories)
    for name, value in overrides.items():
        label = f"Scenario category {name}"
        require(name in criteria, f"Unknown scenario category {name}")
        item = mapping(value, label)
        grade = text(item.get("grade"), f"{label} grade")
        descriptions = criteria[name]["descriptions"]
        require(grade in descriptions and grade in ANCHORS, f"{label} has no rubric description for {grade}")
        baseline_grade = categories.get(name, {}).get("grade")
        changes[name] = {
            "baseline_grade": baseline_grade,
            "scenario_grade": grade,
            "criterion": descriptions[grade],
            "rationale": text(item.get("rationale"), f"{label} rationale"),
            "evidence": scenario_sources(item.get("evidence"), label),
        }
        if "confidence" in item:
            confidence = text(item["confidence"], f"{label} confidence")
            require(confidence in CONFIDENCE, f"{label}: unknown confidence {confidence}")
            changes[name]["confidence"] = confidence
        if "limit" in item:
            changes[name]["limit"] = text(item["limit"], f"{label} limit")
        adjusted[name] = {"grade": grade}

    scales = {"weighted": ANCHORS, "delivered_scope": DELIVERED_SCOPE_ANCHORS}
    scores = {}
    for profile, values in weights["profiles"].items():
        original, scenario = (
            {scale: score_categories(grades, values, weights["minimum_coverage"], anchors=anchors)
             for scale, anchors in scales.items()}
            for grades in (categories, adjusted)
        )
        outcomes = {}
        for scale in scales:
            original_score, scenario_score = original[scale]["score"], scenario[scale]["score"]
            outcomes[scale] = {
                "baseline": original_score,
                "scenario": scenario_score,
                "delta": scenario_score - original_score
                if original_score is not None and scenario_score is not None else None,
            }
        scores[profile] = {
            "baseline_coverage": original["weighted"]["coverage"],
            "scenario_coverage": scenario["weighted"]["coverage"],
            "scales": outcomes,
        }
    return {
        "version": SCHEMA,
        "subject": card["subject"],
        "baseline_period": baseline,
        "baseline_fingerprint": fingerprint(card),
        "scenario_period": {"start": start.isoformat(), "end": end.isoformat()},
        "overall_grade": card["overall"].get("grade"),
        "categories": changes,
        **({"window_review": review} if review else {}),
        "model": {**weights, "scales": scales},
        "scores": scores,
    }


def category_scenario_scorecard(card, period, scenario):
    records = dict(card["records"])
    categories = dict(card["categories"])
    baseline = fingerprint(card)
    for name, change in scenario.get("categories", {}).items():
        sources = []
        for source in change["evidence"]:
            key = f"scenario:{fingerprint([baseline, source])}"
            records[key] = {"id": key, **source}
            sources.append(key)
        categories[name] = {
            "grade": change["scenario_grade"],
            "confidence": change.get("confidence"),
            "rationale": change["rationale"],
            "evidence": list(dict.fromkeys(sources)),
            **({"limit": change["limit"]} if "limit" in change else {}),
        }
    model = card["model"]
    return {
        **card,
        "period": period,
        "baseline_period": card["period"],
        "baseline_fingerprint": baseline,
        **({"window_review": scenario["window_review"]} if "window_review" in scenario else {}),
        "categories": categories,
        "records": records,
        "scores": {name: score_categories(categories, weights, model["minimum_coverage"])
                   for name, weights in model["profiles"].items()},
    }

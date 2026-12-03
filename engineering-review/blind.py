"""Prepare identity-masked evidence for an overall-scope review."""

import re
from collections import defaultdict
from random import SystemRandom

from evidence import require


IDENTIFIERS = re.compile(
    r"https?://[^\s<>]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\w)@[\w.-]+|"
    r"\b(?:[A-Z][A-Z0-9]+-\d+|D\d{4,}|Bug\s*#?\d+|IC\d+(?:\.\d+)?)\b|"
    r"(?<!\w)#\d+\b|\b[a-f0-9]{12,40}\b", re.IGNORECASE,
)
PRONOUNS = re.compile(r"\b(he|she|him|her|his|hers|himself|herself)\b", re.IGNORECASE)
NEUTRAL_PRONOUNS = {"he": "they", "she": "they", "him": "them", "her": "their",
                    "his": "their", "hers": "theirs", "himself": "themself", "herself": "themself"}


def blind_packets(cards, aliases):
    require(len({card["subject"]["id"] for card in cards}) == len(cards), "Supply distinct profiles")
    shuffled = list(cards)
    SystemRandom().shuffle(shuffled)
    packets, key = [], {}
    for index, card in enumerate(shuffled, start=1):
        code = f"Case {index:02d}"
        traces = card.get("attribution") or {}
        require(traces, f"{code}: supply attributed evidence for blind review")
        name = card["subject"]["name"]
        peers = {
            item["name"] for trace in traces.values()
            for item in trace.get("delivery", {}).get("participants", [])
        }
        teams = [team for trace in traces.values() for team in trace.get("delivery", {}).get("teams", [])]
        peers.update(team["actor"] for team in teams)
        peers.update(team["direction"]["lead"] for team in teams if "direction" in team)
        team_names = {team.casefold(): f"Team {i:02d}"
                      for i, team in enumerate(sorted({row["team"].casefold() for row in teams}), start=1)}
        variants = defaultdict(set)
        for person in sorted(peers | {name} | aliases.keys()):
            forms = [person, *aliases.get(person, [])]
            words = person.split()
            if len(words) >= 2 and words[0].isalpha() and (person == name or person in aliases):
                forms.append(words[0])
            for form in forms:
                variants[form.casefold()].add(person)
        labels = {person: f"Participant {i}" for i, person in enumerate(sorted(peers), start=1)}
        labels[name] = "Subject"
        replacements = {}
        for variant, owners in variants.items():
            owner, *others = sorted(owners)
            if name in owners:
                replacements[variant] = "Subject"
            elif owner in labels and not others:
                replacements[variant] = labels[owner]
            else:
                replacements[variant] = "Colleague"
        if "role" in card["subject"]:
            replacements[card["subject"]["role"].casefold()] = "role withheld"
        for team, label in team_names.items():
            replacements.setdefault(team, label)
        pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(replacements, key=len, reverse=True)))
                             + r")(?!\w)", re.IGNORECASE)

        def mask(value):
            value = IDENTIFIERS.sub("[reference withheld]", value)
            value = pattern.sub(lambda match: replacements.get(match[0].casefold(), "Colleague"), value)
            return PRONOUNS.sub(lambda match: NEUTRAL_PRONOUNS[match[0].lower()], value)

        sources = {}

        def observation(item):
            if "gap" in item:
                return {"gap": mask(item["gap"])}
            refs = [sources.setdefault(source, f"Source {len(sources) + 1:02d}") for source in item["evidence"]]
            return {"text": mask(item["text"]), "sources": refs,
                    **({"state": item["state"]} if "state" in item else {})}

        def team_scope(item):
            entry = {"team": team_names[item["team"].casefold()], "actor": labels[item["actor"]],
                     "role": item["role"], **observation(item)}
            if "direction" in item:
                direction = item["direction"]
                entry["direction"] = {"lead": labels[direction["lead"]], "credit": direction["credit"],
                                      **observation(direction)}
            if "required_work" in item:
                entry["required_work"] = observation(item["required_work"])
            return entry

        trail = []
        for trace in traces.values():
            delivery = trace.get("delivery", {})
            trail.append({
                "title": mask(trace["title"]),
                "stages": {label: observation(item) for label, item in trace["stages"].items()},
                "participants": [
                    {"participant": labels[item["name"]], "role": item["role"], **observation(item)}
                    for item in delivery.get("participants", [])
                ],
                **({"gap": mask(delivery["gap"])} if "gap" in delivery else {}),
                **({"teams": [team_scope(row) for row in delivery["teams"]]} if "teams" in delivery else {}),
                **({"team_gap": mask(delivery["team_gap"])} if "team_gap" in delivery else {}),
            })
        history = [{"month": item["date"][:7], "text": mask(item["text"])}
                   for item in card.get("initiative_history", [])]
        packets.append({"case": code, "traces": trail, "history": history, "sources": {
            label: {**{field: card["records"][source][field] for field in ("source", "state")},
                    "month": card["records"][source]["date"][:7]}
            for source, label in sources.items()
        }})
        key[code] = {"subject": card["subject"]["id"], "sources": {label: source for source, label in sources.items()}}
    return packets, key

"""Read-only evidence collectors and shared input validation."""

import csv
import json
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit


SCHEMA = 1
STATES = {
    "blocked", "decision", "draft", "in-review", "landed", "merged",
    "prototype", "published", "tracked", "unknown", "verified",
}
ROLES = {"authored", "contributed", "led", "reviewed", "tracked"}
SOURCES = {"git", "jira", "slack", "docs", "review", "other"}
ISSUE_KEY = re.compile(r"[A-Z][A-Z0-9_]*-\d+")
REVIEW_MARKER = re.compile(r"(?:^|[\s,;])r=([^\s;]+)")
REVIEW_TRAILER = re.compile(r"^Reviewed-by:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
PHAB_LINK = re.compile(r"^Differential Revision:\s*(https://[^\s]+/D\d+)\s*$", re.MULTILINE)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(value, label):
    require(isinstance(value, str) and bool(value.strip()), f"{label} must be nonempty text")
    return value.strip()


def mapping(value, label):
    require(isinstance(value, dict), f"{label} must be an object")
    return value


def sequence(value, label):
    require(isinstance(value, list), f"{label} must be a list")
    return value


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: {error}") from error


def day(value, label):
    value = text(value, label)
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is not None, f"{label} must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{label}: {error}") from error


def web_url(value, label):
    value = text(value, label)
    parsed = urlsplit(value)
    require(
        parsed.scheme in {"https", "http"} and bool(parsed.hostname)
        and not parsed.username and not parsed.password
        and not any(char.isspace() or char in "<>\"'\\" for char in value),
        f"{label} must be an HTTP(S) URL without credentials",
    )
    return value


def local_path(base, value):
    path = Path(text(value, "input path")).expanduser()
    return path if path.is_absolute() else base / path


def identities(values, label):
    return {text(value, label).casefold() for value in sequence(values, label)}


def reviewer_tokens(subject, body):
    tokens = set()
    for match in REVIEW_MARKER.finditer(subject):
        tokens.update(part.strip(".,()[]").casefold() for part in match[1].split(","))
    for value in REVIEW_TRAILER.findall(body):
        name, _, address = value.strip().partition("<")
        tokens.add(name.strip().casefold())
        if address:
            tokens.add(address.rstrip(">").strip().casefold())
    return tokens - {""}


def git_command(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
    )
    require(result.returncode == 0, f"Git failed in {repo}: {result.stderr.strip()}")
    return result.stdout


def git_evidence(config, base, authors, reviewers, start, end):
    name = text(config.get("name"), "repository name")
    repository = local_path(base, config.get("path"))
    ref = text(config.get("ref"), f"{name} ref")
    kind = config.get("kind")
    require(kind in {"landed-ref", "branch"}, f"{name} kind must be landed-ref or branch")
    site = web_url(config.get("web_url"), f"{name} repository URL").rstrip("/")
    template = config.get("commit_url_template", site + "/commit/{sha}")
    require(
        isinstance(template, str) and template.count("{sha}") == 1,
        f"{name} commit_url_template must contain one {{sha}} placeholder",
    )
    commit_url = web_url(template.replace("{sha}", "0"), f"{name} commit URL")
    require("{" not in commit_url and "}" not in commit_url, f"{name} commit URL has an unknown placeholder")
    tip = git_command(repository, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    since = start - timedelta(days=1)
    until = end + timedelta(days=2)
    output = git_command(
        repository, "log", "--no-show-signature",
        f"--since-as-filter={since}T00:00:00Z", f"--until={until}T00:00:00Z",
        "--format=%H%x00%cI%x00%an%x00%ae%x00%s%x00%b", "-z", tip, "--",
    )
    fields = output.split("\0")[:-1] if output else []
    require(len(fields) % 6 == 0, f"Unexpected Git log format in {name}")
    records = []
    for index in range(0, len(fields), 6):
        sha, timestamp, author, email, description, body = fields[index:index + 6]
        committed = day(timestamp[:10], "Git committer date")
        if not start <= committed <= end:
            continue
        if {author.casefold(), email.casefold()} & authors:
            role = "authored"
        elif reviewer_tokens(description, body) & reviewers:
            role = "reviewed"
        else:
            continue
        record = {
            "id": f"git:{name}:{sha}", "date": committed.isoformat(), "source": "git",
            "title": description or sha, "url": template.replace("{sha}", sha),
            "state": "landed" if kind == "landed-ref" else "draft", "role": role,
            "detail": f"{name}, reachable from {ref} at {tip[:12]}. Date is the Git committer date.",
        }
        differential = PHAB_LINK.search(body)
        if differential:
            record["references"] = [{"label": "Review revision", "url": web_url(differential[1], "review URL")}]
        records.append(record)
    return records, {"source": "git", "description": f"{name} · {ref} · {tip}", "rows": len(records)}


def jira_evidence(config, base):
    path = local_path(base, config.get("path"))
    site = web_url(config.get("base_url"), "Jira base URL").rstrip("/")
    observed = day(config.get("as_of"), "Jira snapshot date").isoformat()
    query = text(config.get("query"), "Jira export scope or query")
    signal = config.get("signal", "snapshot")
    require(signal in {"snapshot", "status-moved", "reached-done"}, f"Unknown Jira export signal: {signal}")
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        columns = {column.strip().casefold(): column for column in reader.fieldnames or []}
        require({"issue key", "summary"}.issubset(columns), f"{path.name} needs Issue key and Summary columns")
        records = []
        for row_number, row in enumerate(reader, 2):
            def cell(label):
                return (row.get(columns.get(label)) or "").strip()

            key = cell("issue key")
            if not key and not cell("summary"):
                continue
            require(ISSUE_KEY.fullmatch(key) is not None, f"{path.name}, row {row_number}: invalid issue key")
            status = cell("status")
            records.append({
                "id": f"jira:{site}:{key}", "date": observed, "source": "jira",
                "title": f"{key} · {text(cell('summary'), 'Jira summary')}", "url": f"{site}/browse/{key}",
                "role": "tracked", "state": "tracked",
                "observations": [{"as_of": observed, "status": status, "parent": cell("parent key"),
                                  "signal": signal, "query": query}],
            })
    return records, {"source": "jira", "description": query, "as_of": observed,
                     "signal": signal, "rows": len(records)}


def curated_record(value, start, end):
    raw = mapping(value, "evidence row")
    label = text(raw.get("id"), "evidence id")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", label) is not None,
            f"{label}: evidence IDs must use letters, digits, dots, underscores, colons or hyphens")
    event_date = day(raw.get("date"), f"{label} date")
    require(start <= event_date <= end, f"{label}: evidence date is outside the review period")
    record = {
        "id": label, "date": event_date.isoformat(), "source": text(raw.get("source"), f"{label} source"),
        "title": text(raw.get("title"), f"{label} title"), "url": web_url(raw.get("url"), f"{label} evidence URL"),
        "role": text(raw.get("role"), f"{label} role"), "state": text(raw.get("state"), f"{label} state"),
    }
    for field, choices in (("source", SOURCES), ("role", ROLES), ("state", STATES)):
        require(record[field] in choices, f"{label}: unknown {field} {record[field]}")
    require(
        record["source"] != "jira" or record["state"] not in {"landed", "merged", "published"},
        f"{label}: record a landing, merge or publication against its primary source",
    )
    for field in ("detail", "project"):
        if field in raw:
            record[field] = text(raw[field], f"{label} {field}")
    if "references" in raw:
        record["references"] = [
            {"label": text(ref.get("label"), f"{label} reference label"),
             "url": web_url(ref.get("url"), f"{label} reference URL")}
            for ref in (mapping(item, "evidence reference") for item in sequence(raw["references"], "references"))
        ]
    if "communication" in raw:
        trace = mapping(raw["communication"], f"{label} communication")
        record["communication"] = {"message": text(trace.get("message"), f"{label} message")}
        for field in ("response", "change"):
            if trace.get(field) is not None:
                record["communication"][field] = text(trace[field], f"{label} {field}")
    return record


def collect(config_path):
    config = mapping(read_json(config_path), "review configuration")
    require(config.get("version") == SCHEMA, "Unsupported review configuration version")
    subject = mapping(config.get("subject"), "subject")
    subject = {key: text(subject.get(key), f"subject {key}") for key in ("id", "name", "role_family")}
    period = mapping(config.get("period"), "period")
    start, end = day(period.get("start"), "period start"), day(period.get("end"), "period end")
    require(start <= end, "Period start must be on or before the end")
    base = config_path.parent
    labels = mapping(config.get("identity", {}), "identity")
    authors = identities(labels.get("git_authors", []), "Git author alias")
    reviewers = identities(labels.get("git_reviewers", []), "Git reviewer alias")
    repos = sequence(config.get("repos", []), "repos")
    require(not repos or authors or reviewers, "Set at least one Git identity alias for Git collection")
    sources = []
    records = {}

    def merge(row):
        previous = records.get(row["id"])
        if previous is None:
            records[row["id"]] = row
            return
        if row["source"] == previous["source"] == "jira" and "observations" in row and "observations" in previous:
            observations = sorted(
                {json.dumps(item, sort_keys=True) for item in previous["observations"] + row["observations"]}
            )
            preferred = row if row["date"] >= previous["date"] else previous
            records[row["id"]] = {**preferred, "observations": [json.loads(item) for item in observations]}
        elif row["source"] == previous["source"] == "git" and all(
            row.get(field) == previous.get(field) for field in ("date", "title", "url", "role")
        ):
            if row["state"] == "landed":
                records[row["id"]] = row
        elif row != previous:
            raise ValueError(f"Conflicting records for evidence ID {row['id']}")

    locations = {}
    refs = set()
    for spec in repos:
        spec = mapping(spec, "repository")
        name = text(spec.get("name"), "repository name")
        location = (local_path(base, spec.get("path")).resolve(), spec.get("web_url"))
        require(locations.setdefault(name, location) == location, f"Repository name refers to multiple checkouts: {name}")
        ref_key = (name, text(spec.get("ref"), "repository ref"))
        require(ref_key not in refs, f"Duplicate repository ref: {ref_key}")
        refs.add(ref_key)
        items, manifest = git_evidence(spec, base, authors, reviewers, start, end)
        sources.append(manifest)
        for row in items:
            merge(row)
    for spec in sequence(config.get("jira", []), "jira exports"):
        items, manifest = jira_evidence(mapping(spec, "Jira export"), base)
        sources.append(manifest)
        for row in items:
            merge(row)
    for filename in sequence(config.get("notes", []), "notes"):
        entries = sequence(read_json(local_path(base, filename)), "curated evidence")
        sources.append({"source": "curated", "description": "Curated source records", "rows": len(entries)})
        for entry in entries:
            merge(curated_record(entry, start, end))
    return {
        "version": SCHEMA, "subject": subject, "period": {"start": start.isoformat(), "end": end.isoformat()},
        "sources": sources, "records": sorted(records.values(), key=lambda row: (row["date"], row["id"])),
    }

#!/usr/bin/env python3
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

"""PROTOTYPE: Android (Fenix) unit-test line coverage per feature, from a JaCoCo report.xml.

Reads the `report.xml` that AGP writes with
    ./mach gradle -Pcoverage :fenix:createDebugUnitTestCoverageReport
(<objdir>/gradle/build/mobile/android/fenix/app/reports/coverage/test/debug/report.xml), attributes each source
file to a feature with ../mobile-feature-taxonomy/android/feature-map.yml, and writes the same per-platform entry
as collect_coverage.py does for iOS, merged into the dashboard's coverage.json under "android".

Only line counters are used (JaCoCo's LINE: missed + covered = executable lines). A JaCoCo package + source file
name becomes the path fenix/app/src/main/java/<package>/<file>. With --repo, files that don't exist in the
checkout (generated code such as GleanMetrics, BuildConfig) are counted as outside the map's roots, like the
third-party code in the iOS report. Symbol rules are not applied (JaCoCo's methods don't carry the Kotlin names the
iOS map uses).

Usage:
    python android_coverage_prototype.py REPORT_XML --repo ~/git/mozilla-firefox/firefox \
        [--out site/data/coverage.json] [--note "80 JNA tests ignored"]
"""

import argparse
import collections
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "mobile-feature-taxonomy"))

from feature_map import FeatureMap, area_of  # noqa: E402

FENIX_ROOT = "fenix/app/src/main/java"
GAPS = 3


def _lines(node):
    for c in node.findall("counter"):
        if c.get("type") == "LINE":
            return int(c.get("missed")), int(c.get("covered"))
    return 0, 0


def read_jacoco(path):
    """[(repo-relative path, executable, covered, gaps)] per source file; gaps = [[method, uncovered, line]]."""
    root = ET.parse(path).getroot()
    files = []
    for pkg in root.findall("package"):
        gaps = collections.defaultdict(lambda: collections.defaultdict(int))
        first = {}
        for cls in pkg.findall("class"):
            src = cls.get("sourcefilename")
            for m in cls.findall("method"):
                missed, _ = _lines(m)
                if missed:
                    name = cls.get("name").split("/")[-1].split("$")[0] + "." + m.get("name")
                    gaps[src][name] += missed
                    first.setdefault((src, name), int(m.get("line", 0)) or None)
        for sf in pkg.findall("sourcefile"):
            missed, covered = _lines(sf)
            if missed + covered == 0:
                continue
            name = sf.get("name")
            top = sorted(gaps[name].items(), key=lambda kv: -kv[1])[:GAPS]
            files.append((f"{FENIX_ROOT}/{pkg.get('name')}/{name}", missed + covered, covered,
                          [[n, u, first.get((name, n))] for n, u in top]))
    return files


def attribute(fm, files, repo=None):
    totals = collections.defaultdict(lambda: {"executable": 0, "covered": 0})
    out = {"files": 0, "outside_roots": 0, "unmapped": [], "ambiguous": [], "by_file": []}

    def add(feature, e, c):
        for key in ((feature, "L1:" + area_of(feature)) if area_of(feature) else (feature,)):
            totals[key]["executable"] += e
            totals[key]["covered"] += c

    base = os.path.join(repo, "mobile/android") if repo else None
    for rel, e, c, gaps in files:
        if base and not os.path.exists(os.path.join(base, rel)):
            out["outside_roots"] += 1
            continue
        rule, error = fm.resolve(rel)
        if error == "unmapped" and not base:
            out["outside_roots"] += 1   # no checkout to tell: an unmapped file is most likely generated code
            continue
        out["files"] += 1
        if error == "unmapped":
            out["unmapped"].append(rel)
            feature = "UNMAPPED"
        elif error:
            out["ambiguous"].append({"path": rel, "error": error})
            feature = "AMBIGUOUS"
        else:
            feature = rule.feature
        add(feature, e, c)
        out["by_file"].append({"path": rel, "target": "Fenix", "feature": feature, "executable": e, "covered": c,
                               "gaps": gaps})
    out["features"] = dict(sorted(totals.items()))
    return out


def totals(features):
    def total(keys):
        keys = list(keys)
        return {"executable": sum(features[k]["executable"] for k in keys),
                "covered": sum(features[k]["covered"] for k in keys)}
    return {"features": total(k for k in features if k.startswith("L1:")),
            "shared": total(k for k in features if k.startswith("SHARED."))}


def build_entry(report_path, repo=None, number="local", url="", stack="local", note="", commit="", finished_at=None,
                branch="main"):
    """The android entry of coverage.json from a JaCoCo report.xml on disk. finished_at: when the run happened (default:
    now, right for a local run; a CI run must pass its own date)."""
    res = attribute(FeatureMap("android", None), read_jacoco(report_path), repo)
    now = finished_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    build = {"number": number, "url": url, "workflow": "fenix createDebugUnitTestCoverageReport", "branch": branch,
             "commit": commit, "finished_at": now, "stack": stack, "status": note}
    t = totals(res["features"])
    return {"build": build, "files": res["files"], "outside_roots": res["outside_roots"],
            "unmapped": sorted(res["unmapped"]), "ambiguous": res["ambiguous"], "features": res["features"],
            "totals": t,
            "by_file": sorted(res["by_file"], key=lambda e: (e["feature"], e["covered"] - e["executable"], e["path"])),
            "history": [{"build": {k: build[k] for k in ("number", "url", "branch", "finished_at")}, "totals": t,
                         "features": {k: [v["executable"], v["covered"]] for k, v in res["features"].items()}}]}


def run_date(url):
    """When the Taskcluster task behind an artifact URL (https://host/<taskId>/<runId>/public/...) finished, as ISO text;
    "" when the queue doesn't say."""
    import requests
    parts = url.split("/")
    if len(parts) < 5:
        return ""
    try:
        r = requests.get(f"https://firefox-ci-tc.services.mozilla.com/api/queue/v1/task/{parts[3]}/status", timeout=30)
        r.raise_for_status()
        runs = r.json()["status"]["runs"]
        run = runs[int(parts[4])] if parts[4].isdigit() and int(parts[4]) < len(runs) else runs[-1]
        return (run.get("resolved") or "")[:19]
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return ""


def entry_from_url(url, number="", note="", repo=None, branch="try"):
    """Download a JaCoCo report.xml (e.g. a Taskcluster artifact) and attribute it to features. The entry carries the
    date of the run, not of this download, so an old report is not shown as a fresh one."""
    import tempfile

    import requests
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "report.xml")
        with requests.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        return build_entry(path, repo, number=number, url=url, stack="Taskcluster", note=note,
                           finished_at=run_date(url), branch=branch)

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("report")
    p.add_argument("--repo", help="a mozilla-firefox checkout, to tell generated files from source files")
    p.add_argument("--out", default=os.path.join(HERE, "site", "data", "coverage.json"))
    p.add_argument("--note", default="local run")
    p.add_argument("--url", default="", help="where the report came from, e.g. the Taskcluster artifact URL")
    p.add_argument("--number", default="local", help="build label, e.g. the Taskcluster task id")
    p.add_argument("--stack", default="local")
    args = p.parse_args(argv)

    repo = os.path.abspath(os.path.expanduser(args.repo)) if args.repo else None
    commit = ""
    if repo:
        commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short=12", "HEAD"], capture_output=True,
                                text=True).stdout.strip()
    entry = build_entry(args.report, repo, number=args.number, url=args.url, stack=args.stack, note=args.note,
                        commit=commit)
    now = entry["build"]["finished_at"]
    data = {"schema_version": 1, "generated_at": now, "platforms": {}}
    if os.path.exists(args.out):
        with open(args.out) as f:
            data = json.load(f)
    data["platforms"]["android"] = entry
    with open(args.out, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    t = entry["totals"]["features"]
    print(f"android: {100 * t['covered'] / t['executable']:.1f}% of {t['executable']:,} feature lines, "
          f"{entry['files']} files, {entry['outside_roots']} outside the map's roots, "
          f"{len(entry['unmapped'])} unmapped, {len(entry['ambiguous'])} ambiguous")
    for path in entry["unmapped"][:15]:
        print("  unmapped:", path)


if __name__ == "__main__":
    main()

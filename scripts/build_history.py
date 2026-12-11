#!/usr/bin/env python3
"""Generate comparable candidate-result coverage metrics for report snapshots."""

import argparse
import collections
import datetime
import json
import os
from pathlib import Path
import sys

import build_dashboard as dashboard


ROOT = Path(__file__).resolve().parents[1]


def summarize(support, reports):
    observed = collections.Counter()
    evidence = set()
    for report in reports:
        for series in report["series"]:
            observed[series] += 1
            for scenario in report["scenarios"]:
                if (scenario["category"] is not None and
                        scenario["passed"] + scenario["failed"] + scenario["error"] > 0):
                    evidence.add((series, scenario["category"]))

    series_metrics = {}
    for series in support["series"]:
        name = series["name"]
        supported = {
            category["name"] for category in support["categories"]
            if not category.get("baseline") and any(
                api.get("series_support", {}).get(name) == "supported"
                for api in category.get("apis", [])
            )
        }
        found = sorted(category for category in supported if (name, category) in evidence)
        series_metrics[name] = {
            "supported": len(supported),
            "reported": len(found) if observed[name] else None,
            "categories": found if observed[name] else [],
            "unreported": sorted(supported - set(found)) if observed[name] else [],
            "platform_reports": observed[name],
        }

    seen = [item for item in series_metrics.values() if item["platform_reports"] > 0]
    return {
        "series": series_metrics,
        "overall": {
            "supported": sum(item["supported"] for item in seen),
            "reported": sum(item["reported"] for item in seen),
            "series_with_reports": len(seen),
            "series_without_reports": len(series_metrics) - len(seen),
            "excluded_supported": sum(item["supported"] for item in series_metrics.values()
                                      if not item["platform_reports"]),
            "platform_reports": len(reports),
        },
    }


def build_snapshot(entry, manifest_dir):
    support = dashboard.read_json(manifest_dir / entry["support"])
    catalog = dashboard.read_json(manifest_dir / entry["catalog"])
    commit = support["zephyr_commit"]
    if not dashboard.revisions_match(commit, dashboard.result_revision(entry["revision"])):
        raise ValueError(f"Support revision mismatch for {entry['revision']}")
    if catalog["zephyr_commit"] != commit:
        raise ValueError(f"Catalogue revision mismatch for {entry['revision']}")
    items = catalog["items"]
    categories = {entry["name"] for entry in support["categories"]}
    mapping = collections.defaultdict(set)
    for item in items:
        if item["category"] is not None:
            mapping[item["name"]].add(item["category"])
    unique = {name: next(iter(values)) for name, values in mapping.items() if len(values) == 1}
    reports = dashboard.download_reports(
        entry["revision"], entry["results_repo_ref"], dashboard.support_boards(support),
        categories, {item["name"] for item in items}, unique
    )
    return {
        "revision": entry["revision"], "zephyr_commit": commit,
        "results_repo_ref": entry["results_repo_ref"],
        "published_at": entry["published_at"],
        **summarize(support, reports),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/history-snapshots.json")
    parser.add_argument("--output", type=Path, default=ROOT / "data/history.json")
    args = parser.parse_args()
    try:
        manifest = dashboard.read_json(args.manifest)
        snapshots = [build_snapshot(entry, args.manifest.parent) for entry in manifest["snapshots"]]
        snapshots.sort(key=lambda item: item["published_at"])
        if len({item["revision"] for item in snapshots}) != len(snapshots):
            raise ValueError("Duplicate snapshot revision")
        result = {
            "metric": "candidate-non-skipped-excluding-build-v2",
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "snapshots": snapshots,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        tmp = args.output.with_suffix(args.output.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
        os.replace(tmp, args.output)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"History build failed: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {args.output}: {len(snapshots)} snapshots")
    return 0


if __name__ == "__main__":
    sys.exit(main())

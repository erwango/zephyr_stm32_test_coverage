#!/usr/bin/env python3
"""Rebuild dashboard and history for one revision-matched STM32 result."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import build_dashboard
import build_history


ROOT = Path(__file__).resolve().parents[1]


def write_json(path, value, *, compact=False):
    with path.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, separators=(",", ":") if compact else None,
                  indent=None if compact else 2, ensure_ascii=True)
        stream.write("\n")


def refresh(args):
    zephyr = args.zephyr.resolve()
    scanner = args.support_project.resolve() / "scripts/scan_zephyr.py"
    farm_map = ROOT / "data/farm-map.yaml"
    lab = build_dashboard.load_map(farm_map)
    with tempfile.TemporaryDirectory(prefix="stm32-refresh-") as temp:
        directory = Path(temp)
        support = directory / "support.json"
        plan = directory / "plan.json"
        catalog = directory / "catalog.json"
        subprocess.run([
            sys.executable, str(scanner), "--zephyr-path", str(zephyr),
            "--ref", build_dashboard.result_revision(args.revision), "--mode", "inplace",
            "--output", str(support),
        ], check=True)
        command = [
            sys.executable, str(zephyr / "scripts/twister"),
            "-T", str(zephyr / "tests/drivers"), "-T", str(zephyr / "samples/drivers"),
            "--report-filtered", "--save-tests", str(plan), "--outdir", str(directory / "twister"),
        ]
        for platform in sorted(lab["platforms"]):
            command.extend(["-p", platform])
        env = os.environ.copy()
        env["ZEPHYR_BASE"] = str(zephyr)
        subprocess.run(command, env=env, check=True)
        dashboard = build_dashboard.build(argparse.Namespace(
            support=support, results_revision=args.revision, results_repo_ref=args.results_repo_ref,
            plan=plan, zephyr=zephyr, hardware_map=farm_map, map_date=None,
        ))
        catalogue = dict(dashboard["catalog"], zephyr_commit=dashboard["support"]["zephyr_commit"])
        write_json(catalog, catalogue, compact=True)
        entry = {
            "revision": args.revision, "results_repo_ref": args.results_repo_ref,
            "published_at": args.published_at, "support": support.name, "catalog": catalog.name,
        }
        snapshot = build_history.build_snapshot(entry, directory)
        history_path = ROOT / "data/history.json"
        history = build_dashboard.read_json(history_path)
        history["generated_at"] = dashboard["generated_at"]
        history["snapshots"] = [
            item for item in history["snapshots"] if item["revision"] != args.revision
        ] + [snapshot]
        history["snapshots"].sort(key=lambda item: item["published_at"])
        dashboard_tmp = ROOT / "data/dashboard.json.tmp"
        history_tmp = ROOT / "data/history.json.tmp"
        write_json(dashboard_tmp, dashboard, compact=True)
        write_json(history_tmp, history)
        os.replace(history_tmp, history_path)
        os.replace(dashboard_tmp, ROOT / "data/dashboard.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zephyr", required=True, type=Path)
    parser.add_argument("--support-project", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--results-repo-ref", required=True)
    parser.add_argument("--published-at", required=True)
    args = parser.parse_args()
    try:
        refresh(args)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(f"Refresh failed: {exc}", file=sys.stderr)
        return 1
    print(f"Refreshed STM32 results for {args.revision}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

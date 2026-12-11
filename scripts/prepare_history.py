#!/usr/bin/env python3
"""Prepare revision-matched support and test catalogues for historical reports."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import build_dashboard as dashboard


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zephyr", required=True, type=Path, help="Local Zephyr Git repository")
    parser.add_argument("--support-project", required=True, type=Path,
                        help="Checkout of zephyr_stm32_hw_support")
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/history-snapshots.json")
    args = parser.parse_args()
    zephyr = args.zephyr.resolve()
    scanner = args.support_project.resolve() / "scripts" / "scan_zephyr.py"
    try:
        manifest = dashboard.read_json(args.manifest)
        with tempfile.TemporaryDirectory(prefix="stm32-history-") as directory:
            checkout = Path(directory) / "zephyr"
            for entry in manifest["snapshots"]:
                revision = dashboard.result_revision(entry["revision"])
                subprocess.run(
                    ["git", "-C", str(zephyr), "-c", "core.hooksPath=/dev/null",
                     "worktree", "add", "--detach", "--quiet", str(checkout), revision],
                    check=True,
                )
                try:
                    support_path = args.manifest.parent / entry["support"]
                    catalog_path = args.manifest.parent / entry["catalog"]
                    support_path.parent.mkdir(parents=True, exist_ok=True)
                    catalog_path.parent.mkdir(parents=True, exist_ok=True)
                    subprocess.run(
                        [sys.executable, str(scanner), "--zephyr-path", str(checkout),
                         "--ref", revision, "--mode", "inplace", "--output", str(support_path)],
                        check=True,
                    )
                    support = dashboard.read_json(support_path)
                    if not dashboard.revisions_match(support["zephyr_commit"], revision):
                        raise ValueError(f"Incorrect support revision: {revision}")
                    catalog = dashboard.scan_catalog(
                        checkout, {category["name"] for category in support["categories"]}
                    )
                    catalog["zephyr_commit"] = support["zephyr_commit"]
                    with catalog_path.open("w", encoding="utf-8") as stream:
                        json.dump(catalog, stream, separators=(",", ":"))
                        stream.write("\n")
                finally:
                    subprocess.run(
                        ["git", "-C", str(zephyr), "-c", "core.hooksPath=/dev/null",
                         "worktree", "remove", str(checkout)], check=True,
                    )
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"History preparation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Prepared {len(manifest['snapshots'])} revision-matched snapshots")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Find newer STM32 result changes without reacting to other vendors."""

import json
import os
from pathlib import Path
import re
import sys
import urllib.request

import build_dashboard


ROOT = Path(__file__).resolve().parents[1]
API = "https://api.github.com/repos/zephyrproject-rtos/test_results"
SUPPORT = "https://erwango.github.io/zephyr_stm32_hw_support/data/main.json"
RESULT_PATH = re.compile(r"^results/([^/]+)/([^/]+\.xml)$")
REVISION = re.compile(r"v[0-9A-Za-z.+_-]+-g[0-9a-f]{7,40}")


def fetch_json(url):
    headers = {"User-Agent": "stm32-test-coverage", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith(API + "/"):
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90) as response:
        return json.load(response)


def changed_files(sha):
    page = 1
    while True:
        commit = fetch_json(f"{API}/commits/{sha}?per_page=100&page={page}")
        files = commit["files"]
        for item in files:
            yield item["filename"]
            if item.get("previous_filename"):
                yield item["previous_filename"]
        if len(files) < 100:
            return
        page += 1


def matching_revisions(paths, boards):
    revisions = set()
    for path in paths:
        match = RESULT_PATH.fullmatch(path)
        if match and any(match[2].startswith(board + suffix)
                         for board in boards for suffix in ("_", "@")):
            if not REVISION.fullmatch(match[1]):
                raise ValueError(f"Unrecognized result revision {match[1]!r}")
            revisions.add(match[1])
    return revisions


def find_update(baseline, boards):
    page = 1
    pending = []
    while True:
        commits = fetch_json(f"{API}/commits?sha=master&path=results&per_page=100&page={page}")
        if not commits:
            raise ValueError(f"Previous results commit {baseline} not found in master history")
        for commit in commits:
            if commit["sha"] == baseline:
                for candidate in pending:
                    revisions = matching_revisions(changed_files(candidate["sha"]), boards)
                    if len(revisions) > 1:
                        raise ValueError(f"Multiple STM32 revisions changed in {candidate['sha']}")
                    if revisions:
                        return {
                            "revision": revisions.pop(),
                            "results_repo_ref": candidate["sha"],
                            "published_at": candidate["commit"]["committer"]["date"],
                        }
                return None
            pending.append(commit)
        page += 1


def main():
    try:
        dashboard = build_dashboard.read_json(ROOT / "data/dashboard.json")
        current_support = fetch_json(SUPPORT)
        boards = set(build_dashboard.support_boards(dashboard["support"]))
        boards.update(build_dashboard.support_boards(current_support))
        update = find_update(dashboard["results_repo_ref"], boards)
        print(json.dumps(update))
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
                print(f"update={'true' if update else 'false'}", file=stream)
                if update:
                    for key, value in update.items():
                        print(f"{key}={value}", file=stream)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Results check failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

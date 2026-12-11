#!/usr/bin/env python3
"""Build a static dashboard from STM32 support and Twister reports."""

import argparse
import ast
import collections
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import yaml


ROOT = Path(__file__).resolve().parents[1]
RESULTS_REPO = "zephyrproject-rtos/test_results"
DEFAULT_REVISION = "v4.5.0-5580-ge912f812199b"
DEFAULT_REPO_REF = "b57a7d0b9dff05785c3c95351976b682e5fd0878"
TIMEOUT = 90
CATEGORY_ALIASES = {
    "uart": "serial", "clock_control": "clock", "flash": "flash_controller",
    "entropy": "rng", "interrupt_controller": "interrupt-controller",
    "eeprom": "mtd", "memc": "memory-controllers", "bbram": "memory-controllers",
    "mspi": "serial-memory-controllers",
}
SCENARIO_PREFIXES = {
    "drivers.ipc.mailbox": "ipm",
    "drivers.console.uart": "serial",
    "drivers.disk.stm32_sdhc": "sdhc",
    "drivers.disk.disk_performance.sdhc": "sdhc",
    "crypto.hash": "hash",
    "sample.sensor.qdec_sensor": "qdec",
    "sample.sensor.qdec_multi": "qdec",
    "drivers.sensor.qdec": "qdec",
}


def read_json(path):
    with Path(path).open(encoding="utf-8") as stream:
        return json.load(stream)


def fetch(url):
    headers = {"User-Agent": "stm32-test-coverage"}
    if url.startswith("https://api.github.com/") and os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def result_revision(version):
    match = re.search(r"-g([0-9a-f]{7,40})$", version)
    if not match:
        raise ValueError(f"Cannot extract a Zephyr commit from report revision {version!r}")
    return match.group(1)


def revisions_match(full, abbreviated):
    return bool(full and abbreviated and (full.startswith(abbreviated) or abbreviated.startswith(full)))


def support_boards(support):
    boards = collections.defaultdict(set)
    for series in support["series"]:
        for soc in series["socs"]:
            for board in soc["boards"]:
                boards[board].add(series["name"])
    return {board: sorted(series) for board, series in boards.items()}


def board_name(platform):
    return platform.split("/", 1)[0].split("@", 1)[0]


def category_for(name, categories):
    # These are discovery hints, not verified compatible or functional coverage.
    if name.startswith("drivers.flash.flash_simulator"):
        return None
    for prefix, category in SCENARIO_PREFIXES.items():
        if (name == prefix or name.startswith(prefix + ".")) and category in categories:
            return category
    parts = name.split(".")
    if parts[:1] == ["sample"]:
        parts = parts[1:]
    if len(parts) < 2 or parts[0] != "drivers":
        return None
    category = CATEGORY_ALIASES.get(parts[1], parts[1])
    return category if category in categories else None


def category_for_path(path, categories):
    parts = (path or "").split("/")
    if len(parts) < 3 or parts[0] not in ("tests", "samples") or parts[1] != "drivers":
        return None
    category = CATEGORY_ALIASES.get(parts[2], parts[2])
    return category if category in categories else None


def scenario_name(classname, testcase, known_scenarios):
    if testcase == classname or testcase.startswith(classname + "."):
        candidate = testcase
        while candidate != classname:
            if candidate in known_scenarios:
                return candidate
            candidate = candidate.rsplit(".", 1)[0]
    return classname


def is_build_scenario(name):
    return "build" in name.split(".")


def parse_junit(content, source, boards, categories, known_scenarios=frozenset(),
                scenario_categories=None):
    root = ET.fromstring(content)
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    reports = []
    for suite in suites:
        platform = suite.get("name", "")
        board = board_name(platform)
        if board not in boards:
            continue
        scenarios = {}
        for case in suite.iter("testcase"):
            name = case.get("classname", "")
            if name.startswith(platform + ":"):
                name = name[len(platform) + 1:]
            if not name:
                raise ValueError(f"Missing testcase classname in {source}")
            name = scenario_name(name, case.get("name", ""), known_scenarios)
            if is_build_scenario(name):
                continue
            category = category_for(name, categories)
            if category is None and scenario_categories is not None:
                category = scenario_categories.get(name)
            item = scenarios.setdefault(name, {
                "name": name, "category": category,
                "passed": 0, "failed": 0, "error": 0, "skipped": 0,
                "reasons": collections.Counter(),
            })
            status = "passed"
            for tag, outcome in (("error", "error"), ("failure", "failed"), ("skipped", "skipped")):
                child = case.find(tag)
                if child is not None:
                    status = outcome
                    reason = child.get("message") or (child.text or "").strip()
                    if reason:
                        item["reasons"][reason[:300]] += 1
                    break
            item[status] += 1
        for item in scenarios.values():
            item["reasons"] = [{"reason": reason, "count": count}
                               for reason, count in item["reasons"].most_common(10)]
        reports.append({
            "platform": platform, "board": board, "series": boards[board],
            "timestamp": suite.get("timestamp"), "source": source,
            "scenarios": sorted(scenarios.values(), key=lambda item: item["name"]),
        })
    return reports


def download_reports(revision, repo_ref, boards, categories, known_scenarios=frozenset(),
                     scenario_categories=None):
    directory = urllib.parse.quote(f"results/{revision}", safe="/")
    api = f"https://api.github.com/repos/{RESULTS_REPO}/contents/{directory}?ref={urllib.parse.quote(repo_ref, safe='')}"
    listing = json.loads(fetch(api))
    if not isinstance(listing, list):
        raise ValueError("Results directory API returned an unexpected response")
    # Use the known board names only as a download filter; the XML suite name
    # is the authoritative platform identifier.
    names = sorted(boards, key=len, reverse=True)
    files = [entry for entry in listing if entry.get("type") == "file"
             and entry.get("name", "").endswith(".xml")
             and any(entry["name"].startswith(name + suffix)
                     for name in names for suffix in ("_", "@"))]
    if not files:
        raise ValueError(f"No report filenames match known STM32 boards in {revision}")

    def load(entry):
        path = urllib.parse.quote(entry["path"], safe="/")
        raw = f"https://raw.githubusercontent.com/{RESULTS_REPO}/{repo_ref}/{path}"
        link = f"https://github.com/{RESULTS_REPO}/blob/{repo_ref}/{path}"
        return parse_junit(fetch(raw), link, boards, categories, known_scenarios, scenario_categories)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        reports = [report for group in pool.map(load, files) for report in group]
    if not reports:
        raise ValueError("No matching STM32 suites found in downloaded XML")
    platforms = [item["platform"] for item in reports]
    if len(platforms) != len(set(platforms)):
        raise ValueError("Multiple result suites for the same platform; refusing to merge ambiguously")
    return sorted(reports, key=lambda report: report["platform"])


def load_map(path):
    with Path(path).open(encoding="utf-8") as stream:
        entries = yaml.safe_load(stream)
    if not isinstance(entries, list):
        raise ValueError("Hardware map must be a YAML list")
    platforms = collections.defaultdict(list)
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each hardware map entry must be a mapping")
        names = entry.get("platform")
        if isinstance(names, str):
            names = names.split()
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise ValueError("Hardware map platform must be a string or list of strings")
        fixtures = entry.get("fixtures", [])
        if not isinstance(fixtures, list) or not all(isinstance(f, str) for f in fixtures):
            raise ValueError("Hardware map fixtures must be a list of strings")
        connected = entry.get("connected")
        if connected is not None and not isinstance(connected, bool):
            raise ValueError("Hardware map connected must be true or false")
        # Never include probe IDs, serial devices, command lines or scripts.
        summary = {"connected": connected, "fixtures": sorted(set(fixtures))}
        for name in names:
            platforms[name].append(summary)
    return {"provided": True, "platforms": dict(sorted(platforms.items()))}


def metadata_fixtures(metadata, name, path):
    common = metadata.get("common") or {}
    test = metadata["tests"][name] or {}
    if not isinstance(common, dict) or not isinstance(test, dict):
        raise ValueError(f"Invalid test metadata in {path}")
    harness = dict(common.get("harness_config") or {})
    harness.update(test.get("harness_config") or {})
    fixtures = harness.get("fixture", [])
    if isinstance(fixtures, str):
        fixtures = [fixtures]
    if not isinstance(fixtures, list) or not all(isinstance(item, str) for item in fixtures):
        raise ValueError(f"Invalid fixture metadata in {path}")
    return fixtures


def partial_filter(expression, symbols):
    """Evaluate only known symbols; unknown Kconfig/DT inputs stay unknown."""
    def evaluate(node):
        if isinstance(node, ast.Name):
            return symbols.get(node.id)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BoolOp):
            values = [evaluate(value) for value in node.values]
            values = [None if value is None else bool(value) for value in values]
            if isinstance(node.op, ast.And):
                return False if False in values else None if None in values else True
            return True if True in values else None if None in values else False
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            value = evaluate(node.operand)
            return None if value is None else not value
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left, right = evaluate(node.left), evaluate(node.comparators[0])
            if left is not None and right is not None:
                if isinstance(node.ops[0], ast.Eq):
                    return left == right
                if isinstance(node.ops[0], ast.NotEq):
                    return left != right
        return None

    try:
        tree = ast.parse(f"({expression})", mode="eval")
    except SyntaxError:
        return None
    result = evaluate(tree.body)
    return None if result is None else bool(result)


def stm32_family_symbols(zephyr):
    """Read hardware-family symbols from the matching SoC definitions."""
    stm32 = zephyr / "soc/st/stm32/Kconfig.soc"
    if not stm32.is_file():
        return {}
    pattern = r"^config (SOC_FAMILY_[A-Z0-9_]+)\s*$"
    local = set(re.findall(pattern, stm32.read_text(encoding="utf-8"), re.MULTILINE))
    if local != {"SOC_FAMILY_STM32"}:
        raise ValueError("Cannot establish STM32 hardware-family symbols")
    families = set()
    for path in (zephyr / "soc").rglob("Kconfig.soc"):
        families.update(re.findall(pattern, path.read_text(encoding="utf-8"), re.MULTILINE))
    return {f"CONFIG_{name}": "y" if name in local else "" for name in families}


def metadata_applicability(metadata, name, symbols):
    common = metadata.get("common") or {}
    test = metadata["tests"][name] or {}
    filters = [item["filter"] for item in (common, test) if item.get("filter")]
    expression = " and ".join(f"({item})" for item in filters)
    if test.get("build_only", common.get("build_only", False)):
        return {"status": "excluded", "reason": "Metadata declares build_only: true",
                "filter": expression}
    if expression:
        value = partial_filter(expression, symbols)
        if value is False:
            return {"status": "excluded", "reason": "SoC-family filter does not match STM32",
                    "filter": expression}
        if value is None:
            return {"status": "needs_configuration",
                    "reason": "Filter needs generated Kconfig/devicetree or full Twister evaluation",
                    "filter": expression}
    return {"status": "no_known_blocker", "reason": "No unresolved metadata filter",
            "filter": expression}


def declared_metadata(zephyr, suite):
    if not zephyr or not suite.get("path"):
        return None
    directory = (zephyr / suite["path"]).resolve()
    if not directory.is_relative_to(zephyr):
        raise ValueError(f"Test path escapes the Zephyr checkout: {suite['path']}")
    for filename in ("tests.yaml", "testcase.yaml", "sample.yaml"):
        path = directory / filename
        if path.is_file():
            with path.open(encoding="utf-8") as stream:
                metadata = yaml.safe_load(stream)
            break
    else:
        return None
    if not isinstance(metadata, dict) or not isinstance(metadata.get("tests"), dict):
        return None
    tests = metadata["tests"]
    if suite["name"] not in tests:
        return None
    return metadata, path


def declared_fixtures(zephyr, suite):
    declared = declared_metadata(zephyr, suite)
    if declared is None:
        return None
    metadata, path = declared
    return metadata_fixtures(metadata, suite["name"], path)


def scan_catalog(zephyr, categories, family_symbols=None):
    items = []
    family_symbols = stm32_family_symbols(zephyr) if family_symbols is None else family_symbols
    driver_paths = collections.defaultdict(set)
    roots = ("tests/drivers", "samples/drivers", "tests/crypto", "samples/sensor/qdec",
             "samples/sensor/qdec_multi")
    for root in roots:
        directory = zephyr / root
        if not directory.is_dir():
            raise ValueError(f"Catalog root is missing: {directory}")
        for path in sorted(directory.rglob("*.yaml")):
            if path.name not in ("tests.yaml", "testcase.yaml", "sample.yaml"):
                continue
            with path.open(encoding="utf-8") as stream:
                metadata = yaml.safe_load(stream)
            if not isinstance(metadata, dict) or not isinstance(metadata.get("tests"), dict):
                raise ValueError(f"Invalid test metadata in {path}")
            relative = path.parent.relative_to(zephyr).as_posix()
            directory_category = category_for_path(relative, categories)
            for name in metadata["tests"]:
                if root in ("tests/drivers", "samples/drivers"):
                    driver_paths[name].add(relative)
                category = category_for(name, categories)
                if category is None and directory_category in categories:
                    category = directory_category
                if category is None:
                    continue
                items.append({
                    "name": name, "category": category, "path": relative,
                    "metadata": path.relative_to(zephyr).as_posix(),
                    "fixtures": metadata_fixtures(metadata, name, path),
                    "kind": "test" if root.startswith("tests/") else "sample",
                    "applicability": metadata_applicability(metadata, name, family_symbols),
                })
    return {
        "provided": True, "roots": list(roots), "items": items,
        "driver_paths": {name: sorted(paths) for name, paths in sorted(driver_paths.items())},
    }


def parse_plan(path, support_commit, categories, zephyr=None, family_symbols=None,
               stm32_boards=None):
    plan = read_json(path)
    version = plan.get("environment", {}).get("zephyr_version", "")
    commit = result_revision(version)
    if not revisions_match(support_commit, commit):
        raise ValueError(f"Test plan version {version} does not match support commit {support_commit}")
    if not isinstance(plan.get("testsuites"), list):
        raise ValueError("Test plan has no testsuites list")
    if zephyr:
        zephyr = zephyr.resolve()
        try:
            checkout = subprocess.check_output(
                ["git", "-C", str(zephyr), "rev-parse", "HEAD"], text=True
            ).strip()
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"Cannot identify Zephyr checkout {zephyr}") from exc
        if checkout != support_commit:
            raise ValueError("Zephyr checkout and support snapshot do not match")
    instances = []
    metadata_cache = {}
    if family_symbols is None:
        family_symbols = stm32_family_symbols(zephyr) if zephyr else {}
    for suite in plan["testsuites"]:
        if not isinstance(suite, dict) or not suite.get("name") or not suite.get("platform"):
            raise ValueError("Test plan suite is missing its name or platform")
        name = suite["name"]
        key = (suite.get("path"), name)
        if key not in metadata_cache:
            metadata_cache[key] = declared_metadata(zephyr, suite)
        declared = metadata_cache[key]
        fixtures = None
        applicability = {"status": "needs_configuration", "reason": "Test metadata unavailable",
                         "filter": None}
        if declared is not None:
            metadata, metadata_path = declared
            fixtures = metadata_fixtures(metadata, name, metadata_path)
            symbols = (family_symbols
                       if stm32_boards and board_name(suite["platform"]) in stm32_boards else {})
            applicability = metadata_applicability(metadata, name, symbols)
        instances.append({
            "name": name, "platform": suite["platform"], "path": suite.get("path"),
            "metadata": metadata_path.relative_to(zephyr).as_posix() if declared is not None else None,
            "status": suite.get("status"), "reason": suite.get("reason"),
            "category": category_for(name, categories) or category_for_path(suite.get("path"), categories),
            "fixtures": fixtures, "applicability": applicability,
        })
    return {"provided": True, "version": version, "instances": instances}


def build(args):
    support = read_json(args.support)
    commit = support["zephyr_commit"]
    if not revisions_match(commit, result_revision(args.results_revision)):
        raise ValueError("Support snapshot and result revision do not match")
    boards = support_boards(support)
    categories = {entry["name"] for entry in support["categories"]}
    family_symbols = stm32_family_symbols(args.zephyr.resolve()) if args.zephyr else {}
    plan = (parse_plan(args.plan, commit, categories, args.zephyr, family_symbols, boards)
            if args.plan else {"provided": False})
    catalog = (scan_catalog(args.zephyr.resolve(), categories, family_symbols)
               if args.zephyr else {"provided": False})
    known_scenarios = {item["name"] for item in plan.get("instances", [])}
    known_scenarios.update(item["name"] for item in catalog.get("items", []))
    known_scenarios.update(catalog.get("driver_paths", {}))
    mapping = collections.defaultdict(set)
    for item in (*plan.get("instances", []), *catalog.get("items", [])):
        if item["category"] is not None:
            mapping[item["name"]].add(item["category"])
    scenario_categories = {name: next(iter(values)) for name, values in mapping.items()
                           if len(values) == 1}
    reports = download_reports(
        args.results_revision, args.results_repo_ref, boards, categories, known_scenarios,
        scenario_categories
    )
    if plan.get("provided"):
        plan["instances"] = [item for item in plan["instances"] if not is_build_scenario(item["name"])]
    if catalog.get("provided"):
        catalog["items"] = [item for item in catalog["items"] if not is_build_scenario(item["name"])]
        catalog["driver_paths"] = {name: paths for name, paths in catalog["driver_paths"].items()
                                   if not is_build_scenario(name)}
    lab = load_map(args.hardware_map) if args.hardware_map else {"provided": False}
    if args.hardware_map:
        lab["observed_at"] = args.map_date or None
    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "support": support,
        "results_revision": args.results_revision,
        "results_repo_ref": args.results_repo_ref,
        "reports": reports,
        "plan": plan,
        "lab": lab,
        "catalog": catalog,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--support", type=Path, default=ROOT / "data/support.json")
    parser.add_argument("--results-revision", default=DEFAULT_REVISION)
    parser.add_argument("--results-repo-ref", default=DEFAULT_REPO_REF)
    parser.add_argument("--plan", type=Path, help="Revision-matched Twister testplan.json")
    parser.add_argument("--zephyr", type=Path, help="Matching Zephyr checkout, to read declared fixtures")
    parser.add_argument("--hardware-map", type=Path, help="Optional private Twister hardware map")
    parser.add_argument("--map-date", help="Date or timestamp when the hardware map was observed")
    parser.add_argument("--output", type=Path, default=ROOT / "data/dashboard.json")
    args = parser.parse_args()
    if args.map_date and not args.hardware_map:
        parser.error("--map-date requires --hardware-map")
    if args.zephyr and not args.plan:
        parser.error("--zephyr requires --plan")
    try:
        data = build(args)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(args.output.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(data, stream, separators=(",", ":"), ensure_ascii=True)
            stream.write("\n")
        os.replace(temporary, args.output)
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError, yaml.YAMLError) as exc:
        print(f"Dashboard build failed: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {args.output}: {len(data['reports'])} STM32 platform reports")
    return 0


if __name__ == "__main__":
    sys.exit(main())

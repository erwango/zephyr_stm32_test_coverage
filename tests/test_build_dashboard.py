import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_dashboard.py"
spec = importlib.util.spec_from_file_location("build_dashboard", SCRIPT)
dashboard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dashboard)


class DashboardTest(unittest.TestCase):
    def test_api_token_is_not_sent_to_raw_content(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b"data"
        with mock.patch.dict("os.environ", {"GH_TOKEN": "example-token"}), \
             mock.patch.object(dashboard.urllib.request, "urlopen", return_value=response) as urlopen:
            dashboard.fetch("https://api.github.com/repos/example")
            self.assertEqual(urlopen.call_args.args[0].get_header("Authorization"), "Bearer example-token")
            dashboard.fetch("https://raw.githubusercontent.com/example")
            self.assertIsNone(urlopen.call_args.args[0].get_header("Authorization"))

    def test_junit_groups_cases_and_preserves_outcomes(self):
        xml = b"""<testsuites><testsuite name="board@B/soc" timestamp="2026-01-02">
          <testcase classname="drivers.adc" name="one"/>
          <testcase classname="drivers.adc" name="two"><skipped message="fixture"/></testcase>
          <testcase classname="drivers.adc" name="three"><failure message="failed"/></testcase>
          <testcase classname="drivers.adc" name="four"><error message="crashed"/></testcase>
          <testcase classname="kernel.threads" name="five"/>
        </testsuite><testsuite name="other/soc"><testcase classname="x" name="z"/></testsuite>
        </testsuites>"""
        reports = dashboard.parse_junit(xml, "source", {"board": ["stm32f4x"]}, {"adc"})
        self.assertEqual(len(reports), 1)
        report = reports[0]
        self.assertEqual(report["platform"], "board@B/soc")
        adc = report["scenarios"][0]
        self.assertEqual(adc["category"], "adc")
        self.assertEqual([adc[k] for k in ("passed", "failed", "error", "skipped")], [1, 1, 1, 1])
        self.assertEqual({item["reason"] for item in adc["reasons"]}, {"fixture", "failed", "crashed"})
        self.assertIsNone(report["scenarios"][1]["category"])

    def test_junit_flash_scenarios_use_testcase_name_and_category_alias(self):
        xml = b"""<testsuites><testsuite name="board/soc">
          <testcase classname="drivers.flash"
            name="drivers.flash.common.default.flash_driver.flash_copy"/>
          <testcase classname="drivers.flash"
            name="drivers.flash.common.stm32.flash_driver.flash_copy"><failure message="failed"/></testcase>
          <testcase classname="drivers.flash.common.default"
            name="drivers.flash.common.default.flash_driver.get_size"/>
          <testcase classname="drivers.flash.unknown" name="unrelated"/>
        </testsuite></testsuites>"""
        names = {"drivers.flash", "drivers.flash.common.default", "drivers.flash.common.stm32"}
        reports = dashboard.parse_junit(
            xml, "source", {"board": ["stm32f4x"]}, {"flash_controller"}, names
        )
        cases = {item["name"]: item for item in reports[0]["scenarios"]}
        self.assertEqual(cases["drivers.flash.common.default"]["passed"], 2)
        self.assertEqual(cases["drivers.flash.common.default"]["category"], "flash_controller")
        self.assertEqual(cases["drivers.flash.common.stm32"]["failed"], 1)
        self.assertIn("drivers.flash.unknown", cases)

    def test_scenario_reconstruction_never_uses_shorter_classname_prefix(self):
        self.assertEqual(dashboard.scenario_name(
            "drivers.flash.unknown", "drivers.flash.unknown.case", {"drivers.flash"}
        ), "drivers.flash.unknown")

    def test_junit_excludes_build_scenarios_after_name_reconstruction(self):
        xml = b"""<testsuites><testsuite name="board/soc">
          <testcase classname="drivers.adc" name="drivers.adc.build.stm32.case"/>
          <testcase classname="drivers.adc" name="drivers.adc.stm32.build.case"/>
          <testcase classname="drivers.adc" name="drivers.adc.rebuild.case"/>
        </testsuite></testsuites>"""
        names = {"drivers.adc.build.stm32", "drivers.adc.stm32.build",
                 "drivers.adc.rebuild"}
        reports = dashboard.parse_junit(xml, "source", {"board": ["f4"]}, {"adc"}, names)
        self.assertEqual([item["name"] for item in reports[0]["scenarios"]],
                         ["drivers.adc.rebuild"])

    def test_junit_uses_unique_catalogue_path_mapping(self):
        xml = b"""<testsuites><testsuite name="board/soc">
          <testcase classname="drivers.stm32.example" name="drivers.stm32.example.case"/>
          <testcase classname="drivers.unknown" name="drivers.unknown.case"/>
        </testsuite></testsuites>"""
        reports = dashboard.parse_junit(
            xml, "source", {"board": ["stm32f4x"]}, {"spi"},
            scenario_categories={"drivers.stm32.example": "spi"}
        )
        cases = {item["name"]: item for item in reports[0]["scenarios"]}
        self.assertEqual(cases["drivers.stm32.example"]["category"], "spi")
        self.assertIsNone(cases["drivers.unknown"]["category"])

    def test_map_only_publishes_inventory_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "map.yaml"
            path.write_text(
                "- platform: 'a/soc b/soc'\n"
                "  connected: false\n"
                "  fixtures: [gpio_loopback]\n"
                "  id: private-id\n"
                "  serial: /dev/private\n"
                "  pre_script: private-script\n", encoding="utf-8"
            )
            result = dashboard.load_map(path)
        self.assertEqual(sorted(result["platforms"]), ["a/soc", "b/soc"])
        self.assertEqual(result["platforms"]["a/soc"], [
            {"connected": False, "fixtures": ["gpio_loopback"]}
        ])
        self.assertNotIn("private", json.dumps(result))

    def test_map_rejects_malformed_fixtures(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "map.yaml"
            path.write_text("- platform: board\n  fixtures: gpio\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "fixtures"):
                dashboard.load_map(path)

    def test_plan_validates_revision_and_extracts_fixture_overrides(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "tests" / "driver"
            directory.mkdir(parents=True)
            (directory / "tests.yaml").write_text(
                "common:\n  harness_config:\n    fixture: common\n"
                "tests:\n  drivers.adc:\n    harness_config:\n      fixture: gpio_loopback\n",
                encoding="utf-8"
            )
            path = root / "plan.json"
            path.write_text(json.dumps({
                "environment": {"zephyr_version": "v4.5.0-1-gabcdef012345"},
                "testsuites": [{"name": "drivers.adc", "platform": "board/soc",
                                "path": "tests/driver", "status": "filtered",
                                "reason": "not supported"}],
            }), encoding="utf-8")
            full = "abcdef012345" + "0" * 28
            with mock.patch.object(dashboard.subprocess, "check_output", return_value=full):
                plan = dashboard.parse_plan(path, full, {"adc"}, root)
            item = plan["instances"][0]
            self.assertEqual(item["fixtures"], ["gpio_loopback"])
            self.assertEqual(item["reason"], "not supported")
            with self.assertRaisesRegex(ValueError, "does not match"):
                dashboard.parse_plan(path, "123456789" * 4, {"adc"})

    def test_unknown_fixture_metadata_stays_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertIsNone(dashboard.declared_fixtures(Path(temp), {
                "name": "drivers.adc", "path": "missing",
            }))

    def test_plan_path_cannot_escape_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, "escapes"):
                dashboard.declared_fixtures(Path(temp), {
                    "name": "drivers.adc", "path": "../outside",
                })

    def test_scenario_mapping_is_only_a_name_hint(self):
        self.assertEqual(dashboard.category_for("sample.drivers.uart.echo", {"serial"}), "serial")
        self.assertEqual(dashboard.category_for("drivers.flash.common.default", {"flash_controller"}), "flash_controller")
        self.assertEqual(dashboard.category_for_path("tests/drivers/flash/common", {"flash_controller"}), "flash_controller")
        self.assertIsNone(dashboard.category_for("drivers.flash.flash_simulator.test", {"flash_controller"}))
        self.assertIsNone(dashboard.category_for("kernel.adc", {"adc"}))
        self.assertIsNone(dashboard.category_for("drivers.adc", {"spi"}))

    def test_category_mappings_for_other_apis(self):
        mappings = {
            "drivers.entropy": "rng",
            "drivers.interrupt_controller.intc_exti_stm32": "interrupt-controller",
            "drivers.eeprom.api": "mtd",
            "drivers.memc.stm32_mspi": "memory-controllers",
            "drivers.bbram.api": "memory-controllers",
            "drivers.mspi.api.stm32": "serial-memory-controllers",
            "drivers.ipc.mailbox": "ipm",
            "drivers.console.uart": "serial",
            "drivers.disk.stm32_sdhc": "sdhc",
            "drivers.disk.disk_performance.sdhc": "sdhc",
            "crypto.hash.mbedtls_shim": "hash",
            "sample.sensor.qdec_sensor": "qdec",
            "sample.sensor.qdec_multi": "qdec",
        }
        categories = set(filter(None, mappings.values()))
        for scenario, expected in mappings.items():
            with self.subTest(scenario=scenario):
                self.assertEqual(dashboard.category_for(scenario, categories), expected)
        self.assertIsNone(dashboard.category_for("drivers.disk.ram", categories))
        self.assertIsNone(dashboard.category_for("crypto.hashmap", categories))

    def test_catalog_discovers_directory_candidates_and_fixtures(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "tests/drivers/uart/example"
            directory.mkdir(parents=True)
            (root / "samples/drivers").mkdir(parents=True)
            (root / "tests/crypto").mkdir(parents=True)
            (root / "samples/sensor/qdec").mkdir(parents=True)
            (root / "samples/sensor/qdec_multi").mkdir(parents=True)
            (directory / "tests.yaml").write_text(
                "common:\n  harness_config:\n    fixture: gpio_loopback\n"
                "tests:\n  example.uart:\n    tags: uart\n",
                encoding="utf-8"
            )
            unknown = root / "tests/drivers/unknown/example"
            unknown.mkdir(parents=True)
            (unknown / "tests.yaml").write_text(
                "tests:\n  custom.scenario:\n    tags: drivers\n", encoding="utf-8"
            )
            result = dashboard.scan_catalog(root, {"serial"})
            self.assertEqual(result["items"], [{
                "name": "example.uart", "category": "serial",
                "path": "tests/drivers/uart/example",
                "metadata": "tests/drivers/uart/example/tests.yaml",
                "fixtures": ["gpio_loopback"], "kind": "test",
                "applicability": {"status": "no_known_blocker",
                                  "reason": "No unresolved metadata filter", "filter": ""},
            }])
            self.assertEqual(result["driver_paths"]["custom.scenario"],
                             ["tests/drivers/unknown/example"])
            xml = b"""<testsuites><testsuite name="board/soc">
              <testcase classname="custom" name="custom.scenario.case"/>
            </testsuite></testsuites>"""
            reports = dashboard.parse_junit(
                xml, "source", {"board": ["stm32f4x"]}, set(), result["driver_paths"]
            )
            scenario = reports[0]["scenarios"][0]
            self.assertEqual(scenario["name"], "custom.scenario")
            self.assertIsNone(scenario["category"])

    def test_catalog_does_not_infer_category_outside_driver_roots(self):
        self.assertIsNone(dashboard.category_for_path("tests/kernel/adc", {"adc"}))
        self.assertEqual(dashboard.category_for_path("tests/drivers/adc/api", {"adc"}), "adc")

    def test_partial_filter_never_treats_unknown_inputs_as_disabled(self):
        symbols = {"CONFIG_SOC_FAMILY_STM32": "y", "CONFIG_SOC_FAMILY_NORDIC_NRF": ""}
        expressions = {
            'dt_alias_exists("spi") and CONFIG_SOC_FAMILY_NORDIC_NRF': False,
            'CONFIG_SOC_FAMILY_NORDIC_NRF or CONFIG_SPI_HAS_DMA': None,
            'not CONFIG_SOC_FAMILY_NORDIC_NRF and CONFIG_SPI_HAS_DMA': None,
            'CONFIG_SOC_FAMILY_STM32 or dt_alias_exists("spi")': True,
            'CONFIG_SOC_FAMILY_STM32 == "y"': True,
            'CONFIG_SOC_FAMILY_NORDIC_NRF != ""': False,
            'CONFIG_SOC : "stm.*"': None,
        }
        for expression, expected in expressions.items():
            with self.subTest(expression=expression):
                self.assertIs(dashboard.partial_filter(expression, symbols), expected)

    def test_family_symbols_come_from_checkout_definitions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for directory, symbol in (("st/stm32", "SOC_FAMILY_STM32"),
                                      ("nordic", "SOC_FAMILY_NORDIC_NRF")):
                path = root / "soc" / directory / "Kconfig.soc"
                path.parent.mkdir(parents=True)
                path.write_text(f"config {symbol}\n\tbool\n", encoding="utf-8")
            symbols = dashboard.stm32_family_symbols(root)
            self.assertEqual(symbols["CONFIG_SOC_FAMILY_STM32"], "y")
            self.assertEqual(symbols["CONFIG_SOC_FAMILY_NORDIC_NRF"], "")
            self.assertIsNone(dashboard.partial_filter("CONFIG_SOC_FAMILY_UNDEFINED", symbols))

    def test_applicability_combines_common_and_scenario_filters(self):
        metadata = {
            "common": {"filter": 'dt_alias_exists("spi")', "build_only": True},
            "tests": {
                "nordic": {"filter": "CONFIG_SOC_FAMILY_NORDIC_NRF", "build_only": False},
                "portable": {"filter": "CONFIG_SOC_FAMILY_STM32", "build_only": False},
                "compile": {},
            },
        }
        symbols = {"CONFIG_SOC_FAMILY_STM32": "y", "CONFIG_SOC_FAMILY_NORDIC_NRF": ""}
        nordic = dashboard.metadata_applicability(metadata, "nordic", symbols)
        self.assertEqual(nordic["status"], "excluded")
        self.assertIn('dt_alias_exists("spi")', nordic["filter"])
        self.assertIn("CONFIG_SOC_FAMILY_NORDIC_NRF", nordic["filter"])
        self.assertEqual(dashboard.metadata_applicability(metadata, "portable", symbols)["status"],
                         "needs_configuration")
        self.assertEqual(dashboard.metadata_applicability(metadata, "nordic", {})["status"],
                         "needs_configuration")
        self.assertEqual(dashboard.metadata_applicability(metadata, "compile", symbols)["reason"],
                         "Metadata declares build_only: true")

    def test_build_rejects_mismatched_results(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "support.json"
            path.write_text(json.dumps({"zephyr_commit": "a" * 40}), encoding="utf-8")
            args = mock.Mock(support=path, results_revision="v1-1-gbbbbbbb")
            with self.assertRaisesRegex(ValueError, "do not match"):
                dashboard.build(args)

    def test_build_excludes_build_candidates_but_uses_names_for_reconstruction(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            support = root / "support.json"
            support.write_text(json.dumps({
                "zephyr_commit": "a" * 40,
                "series": [{"name": "f4", "socs": [{"boards": ["board"]}]}],
                "categories": [{"name": "adc"}],
            }), encoding="utf-8")
            args = mock.Mock(support=support, results_revision="v1-1-gaaaaaaa",
                             results_repo_ref="ref", plan=root / "plan.json",
                             zephyr=root, hardware_map=None)
            plan = {"provided": True, "instances": [
                {"name": "drivers.adc.build.stm32", "category": "adc"},
                {"name": "drivers.adc.api", "category": "adc"},
            ]}
            catalog = {"provided": True, "items": [
                {"name": "drivers.adc.stm32.build", "category": "adc"},
                {"name": "drivers.adc.api", "category": "adc"},
            ], "driver_paths": {
                "drivers.adc.stm32.build": ["tests/drivers/adc"],
                "drivers.adc.api": ["tests/drivers/adc"],
            }}
            with mock.patch.object(dashboard, "parse_plan", return_value=plan), \
                 mock.patch.object(dashboard, "scan_catalog", return_value=catalog), \
                 mock.patch.object(dashboard, "download_reports", return_value=[]) as download:
                result = dashboard.build(args)
            self.assertIn("drivers.adc.build.stm32", download.call_args.args[4])
            self.assertIn("drivers.adc.stm32.build", download.call_args.args[4])
            self.assertEqual([item["name"] for item in result["plan"]["instances"]],
                             ["drivers.adc.api"])
            self.assertEqual([item["name"] for item in result["catalog"]["items"]],
                             ["drivers.adc.api"])
            self.assertEqual(list(result["catalog"]["driver_paths"]), ["drivers.adc.api"])


if __name__ == "__main__":
    unittest.main()

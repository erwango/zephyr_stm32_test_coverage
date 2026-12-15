# STM32 test coverage explorer

A static dashboard combining STM32 support data, published Zephyr Twister JUnit
reports, an optional Twister test plan, and an optional farm hardware map.

## Update with an agent

Give your coding agent this repository and an update request, for example:

> Update the published farm snapshot from the map at `<path>`, regenerate the
> dashboard, and push the changes to main.

The agent can follow [AGENTS.md](AGENTS.md) to prepare the inputs, regenerate
and check the data, and publish it. A push deploys the committed data; changing
the map alone does not regenerate the dashboard.

## Run

The project needs Python 3.9 or later and PyYAML 6. Use an existing environment
with PyYAML, or install `requirements.txt` in a virtual environment. From this
directory:

```sh
python -m http.server 8000 --bind 127.0.0.1
```

Open <http://127.0.0.1:8000/>. HTTP is required because the browser fetches the
generated JSON. The included dataset is immediately usable.

## Included snapshot

- Results: [v4.5.0-5580-ge912f812199b](https://github.com/zephyrproject-rtos/test_results/tree/b57a7d0b9dff05785c3c95351976b682e5fd0878/results/v4.5.0-5580-ge912f812199b),
  25 STM32 platform reports, from test-results commit `b57a7d0b9dff`.
- Support: generated at Zephyr commit `e912f812199b` using
  [zephyr_stm32_hw_support](https://github.com/erwango/zephyr_stm32_hw_support).
  HAL data was not used for this snapshot, so absent support is unknown rather
  than classified as unavailable or not ported.
- Plan: generated for `tests/drivers` and `samples/drivers` on the 27 platform
  configurations in the supplied farm snapshot. It uses Twister planning, not
  the farm's actual campaign configuration or a hardware run. Build-time
  filters are unresolved. Other Zephyr tests and platforms are outside scope.
- Catalogue: candidate scenarios in `tests/drivers`, `samples/drivers`,
  `tests/crypto`, and the QDEC sensor samples. This is not an exhaustive
  Zephyr test catalogue or a reviewed API mapping.
- Farm: the supplied snapshot, reduced locally to platform names, declared
  fixtures and connection flags. Its observation date is unknown, and it may
  not represent the farm at the time of the historical reports.

The published dashboard includes the sanitized farm snapshot in
`data/farm-map.yaml`: platform names, fixtures and connection flags, but no
probe IDs, serial paths, runner configuration or scripts. Raw plans and local
maps remain ignored by Git. Update the published snapshot when the farm changes.

## Publishing

GitHub Pages serves the committed snapshot. A daily workflow, also runnable
manually, checks the
`test_results` repository for newer STM32 XML changes and does nothing if only
other vendors' results changed. When STM32 results change, it checks out the
matching Zephyr revision, regenerates the support snapshot and Twister plan for
the farm platforms, updates the dashboard and history, and publishes Pages.
The board names used to detect STM32 results come from the previous snapshot and
the current hardware-support catalogue. A newly added board not yet in either
catalogue cannot trigger an update until it is listed there. A failed refresh
leaves the previous published snapshot in place.

## Refresh

The default command downloads the pinned public reports and writes
`data/dashboard.json` atomically:

```sh
python scripts/build_dashboard.py --plan data/testplan.json \
  --zephyr /path/to/zephyr-at-report-commit \
  --hardware-map data/farm-map.yaml
```

To also extract fixture declarations, supply a clean Zephyr checkout whose HEAD
is exactly the support snapshot's commit:

```sh
python scripts/build_dashboard.py --plan data/testplan.json \
  --zephyr /path/to/zephyr-at-report-commit
```

Without `--zephyr`, the catalogue is unavailable and declared fixtures are unknown. Extraction reads the
scenario's `common` and scenario-specific `harness_config.fixture` from Zephyr
test metadata. It does not infer undeclared wiring, shields, multiple-DUT
requirements or dynamic configuration.

To incorporate a farm map without publishing raw device details:

```sh
python scripts/build_dashboard.py --plan data/testplan.json \
  --zephyr /path/to/zephyr-at-report-commit \
  --hardware-map /private/path/map.yaml --map-date 2026-12-01
```

The generated JSON includes platform names, fixture names and connection flags,
but excludes device IDs, serial ports, scripts and runner configuration. **Review
the entire output before sharing or publishing:** platform and fixture names can
themselves reveal lab details. Keep the raw map private. A map is a snapshot of
one farm, and `connected` is not a guarantee of present or historical
availability. The dashboard compares platform identifiers exactly; unresolved
aliases need review. The date is user-supplied, not inferred from a report.

For another report, regenerate a support snapshot for its exact Zephyr commit
using the support project's scanner, and pass:

```sh
python scripts/build_dashboard.py \
  --support /path/to/support.json \
  --results-revision vX.Y.Z-N-gCOMMIT \
  --results-repo-ref TEST_RESULTS_COMMIT
```

Both result revision and optional plan version must identify the same Zephyr
commit as the support snapshot; mismatches stop the build. Pin
`--results-repo-ref` to the test-results commit containing the reports rather
than assuming `master` is unchanged. The importer currently expects a
`git describe`-style `-g<commit>` suffix. The support scanner can create a Git
worktree: in a shared workspace, check local Git hooks first or scan a disposable
clone. Some hooks run `west update` and can change shared module checkouts.

Generate a broader revision-matched plan using Twister and record its selected
test roots and platforms. For example, from a workspace at the report revision:

```sh
west twister -T tests/drivers -p nucleo_f429zi/stm32f429xx \
  --report-filtered --save-tests /tmp/stm32-testplan.json
```

Pass the resulting file as `--plan`. Expand test roots and platform selections
as needed; the plan reflects Twister options and filters, not every possible
test or campaign. Filtered instances are hidden by default. Some eligibility
filters resolve only at build time.

## Interpreting the dashboard

- The matrix quick stats use the currently displayed supported series/category
  pairs as their denominator. Coverage counts pairs with a matching report,
  including skipped-only results. Coverage is matching supported pairs divided
  by matching supported pairs plus supported pairs without a matching result.
  Cells not marked supported are excluded, even when they show reports; the
  opportunity percentage counts supported
  pairs without a matching report that have an additional coverage opportunity.
  Matching-result cells may also have that marker, but are excluded from that
  percentage. "Not tested" means
  no matching result was found, not proof that no test ran. If the farm map or
  plan is unavailable, the opportunity percentage is unknown. These are candidate
  evidence metrics, not verified hardware coverage. Series and category filters
  apply; scenario search does not filter the matrix.
- **Reported test coverage** is the number of supported series/API-category
  pairs with at least one non-skipped candidate JUnit outcome, divided by the
  number of supported pairs in series that have at least one platform report.
  The overall value is a ratio of pair counts, not an average of percentages.
  Per-series values use that series' supported categories. Pairs in series
  without a report are excluded from the overall denominator and displayed
  separately; their per-series value is unknown, not zero. Baseline categories
  are excluded. Skipped-only results do not count; failures and errors do.
  JUnit may also report build-only outcomes as passed. This is a **candidate
  evidence metric**, not hardware execution, functional completeness, a
  success rate or source-code coverage.
- Scenarios with a `build` name component, including `.build.` and a final
  `.build`, are excluded from results, candidate scenarios, Twister
  test/board combinations and all history snapshots. Other build-only tests
  may still be included if their names use a different convention.
- Each history point uses support data and a scenario catalogue from its own
  Zephyr revision, with the same current classification rules. Incomplete name
  mappings, ambiguous board-to-series association, test selection, different
  reported boards and changes in supported categories can alter the metric.
  Check numerators, denominators, excluded series and report counts before
  interpreting a trend. A single reported board does not represent every SoC
  or peripheral in its series. The category and search filters do not affect
  the history metric. The timeline plots publication dates on a fixed 0–100%
  scale; gaps mean the series was absent, had no report, or had no supported
  pairs. The latest-snapshot bars and tables show series-level counts.
- The series/API matrix is an **index of candidate results** based on names such
  as `drivers.adc` and `sample.drivers.spi`. It is not a reviewed test-to-API
  mapping. Neither a positive nor a negative cell proves compatible-level or
  functional coverage. Series-level board association can also be ambiguous.
- **Driver results outside the matrix** lists reported scenario/platform pairs
  with no visible series/category cell, including unmapped categories, baseline
  categories and reports with no associated series. It identifies driver
  scenarios by the `drivers.` or `sample.drivers.` prefix, or by matching a
  scenario name in the supplied plan or catalogue under `tests/drivers` or
  `samples/drivers`. A name can match multiple metadata paths; that is a lead,
  not proof of the result's origin. Unconventionally named tests outside these
  roots, or without matching supplied metadata, cannot be reliably identified.
  Supply a revision-matched checkout and plan for the broadest identification.
  Series and search filters apply to this section; the API category filter is
  ignored. The audit table is paginated and links to the original JUnit.
  General scenario results are not displayed; the dashboard focuses on coverage.
  Counts represent grouped testcases, and the XML contains individual cases.
  The included snapshot has 1,869 identified driver scenario/platform pairs,
  including 206 outside the matrix across 12 distinct scenarios. These include
  software-oriented tests as well as hardware candidates.
- `drivers.flash` scenarios and `tests/drivers/flash` map to the
  `flash_controller` category as candidates; they can also exercise external
  flash and do not establish which controller was used. Flash simulator
  scenarios are not mapped to this category.
- Driver/API naming differences such as entropy/RNG and EEPROM/MTD are mapped
  as candidates. Some tests use generic APIs, software backends, external
  peripherals or simulators; a category match is not proof of STM32 hardware
  execution. Tests outside the scanned roots may still be missing.
- JUnit outcomes are reported testcase counts, not source-code coverage or
  necessarily on-device execution. Skips and reasons are retained. Results link
  to the pinned source XML. When a testcase name contains a longer known
  scenario than its JUnit class, the importer uses the longest matching
  revision-matched plan or catalogue scenario; otherwise it retains the class.
  When a scenario name alone is insufficient, an unambiguous plan or
  catalogue category can supply its candidate mapping.
- Select a matrix cell to see suggested actions for unreported test/board
  combinations, with links to test metadata. These are leads, not proof that
  the test applies or that the required change is missing. Search narrows the
  list. No action found is not proof that no test exists.
  Expand the reported scenario/platform pairs to see which boards contributed to
  that cell; a cell counts reports within one series, not all STM32 boards.
- A purple gear icon marks an additional coverage opportunity: a
  supported series/category has an unreported, non-filtered test on a farm
  device marked connected with its declared fixtures, and either a recognizable
  devicetree filter or no known metadata blocker. Matching highlighted next
  steps are purple.
  The map is a snapshot; this does not verify applicability, current availability,
  campaign selection, or that the change is easy. Other opportunities may be missed.
- For simple devicetree alias and compatible filters, suggested actions identify
  the required alias or node. They also show a declared missing farm fixture
  where applicable. These are independent leads: verify the board overlay,
  configuration, wiring and actual Twister campaign before concluding why a test
  was absent. For example, `drivers.pwm` requires a `pwm-test` alias;
  `drivers.pwm.loopback` requires a `test-pwm-loopback` node and the
  `pwm_loopback` fixture.
- **Test/board combinations absent from published reports** means no scenario
  with the same platform and name was found in the imported Twister reports.
  It does not mean a missing matrix cell: another test or board can already
  provide evidence for that series/API. It does not prove a missing test, missing
  hardware, or that a test was runnable. Build-time filtering, configuration,
  fixture availability and campaign selection still need investigation.
- Revision-matched test metadata separates expected exclusions from unresolved
  filters. Shared and scenario-specific filters are combined as Twister does.
  SoC-family symbols declared in the checkout identify filters that cannot
  match STM32, such as `CONFIG_SOC_FAMILY_NORDIC_NRF`. These and tests marked
  `build_only: true` are hidden from suggested scenarios. Excluded combinations
  are hidden by default and can be inspected with **Include excluded combinations**.
  Unknown Kconfig symbols, devicetree expressions and unsupported filter syntax
  remain **Needs configuration**, never assumed true or false. Run Twister
  configuration for those before changing the farm. **No known metadata blocker**
  is not proof of eligibility. Test names are not used to infer vendor exclusions.
- Suggested actions are investigation leads: missing fixtures, board connection,
  configuration or campaign selection still require verification. A fixture
  declared on a disconnected entry does not prove a connected device has it.
- “Platform not listed” and “declared fixture not listed” refer only to the
  supplied farm map. They are leads, not proof that hardware does not exist.
- The support dashboard's hardware/compatible mapping is approximate. The
  aggregate is a candidate-evidence measure, not verified coverage.

## Tests

```sh
python -m unittest discover -s tests -v
node --test tests/test_dashboard_ui.js
```

## Refresh history

The included history contains ten STM32 publications identified in
`data/history-snapshots.json`. To add a snapshot, add its Zephyr
`git describe` revision, test-results commit containing the files, publication
timestamp, and distinct support/catalogue paths in that manifest. With all
Zephyr commits available locally:

```sh
python scripts/prepare_history.py --zephyr /path/to/zephyr \
  --support-project /path/to/zephyr_stm32_hw_support
python scripts/build_history.py
```

Preparation creates temporary detached Zephyr worktrees with Git hooks disabled;
it never runs `west update`. It scans Zephyr at each exact revision and uses no
HAL input, so it does not classify absent hardware as not ported. All historical
catalogues are regenerated with the current mapping rules for comparability.
The history build downloads the public JUnit reports pinned by the manifest and
writes `data/history.json`. It fails on mismatched support/catalogue revisions.
The generated history has only aggregate public result information and no farm
map; inspect it before publication nonetheless.

To publish the static site, generate and review its JSON first, then deploy
`index.html`, `assets/`, `data/dashboard.json` and `data/history.json` with your chosen static
hosting. No CI or automatic synchronization is configured yet.

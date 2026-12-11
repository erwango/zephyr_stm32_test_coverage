# Agent instructions

This repository publishes a static STM32 test-coverage dashboard. Read
`README.md` for the data model and its limitations before changing data.

## Updating the farm or dashboard data

1. Establish which input the user wants changed. `data/farm-map.yaml` is the
   published farm snapshot; `data/dashboard.json` and `data/history.json` are
   generated. Do not edit the generated JSON by hand.
2. For a farm update, retain only `platform`, `connected`, and `fixtures` in
   the published map. Exclude probe IDs, serial paths, runner options and
   scripts, and do not commit a raw hardware map. Confirm that the platform
   and fixture information is approved for publication.
3. Regenerate the dashboard **before pushing**. A push to `main` deploys the
   committed JSON; it does not rebuild it. Scheduled and manual workflow runs
   rebuild only when new STM32 result files are found upstream.
4. Use the same result revision and test-results commit as the current
   dashboard unless the user asks for a different published STM32 report.
   Find these values in `data/dashboard.json`. Find the corresponding
   `published_at` in `data/history.json`; if absent, verify the timestamp of
   the test-results commit instead of inventing one.
5. Prepare a Zephyr west workspace checked out at the commit in the result
   revision, with the matching modules, Zephyr SDK, and Zephyr Python
   requirements. Use a disposable workspace or check hooks before creating a
   worktree: Zephyr Git hooks can change shared module checkouts. Obtain
   `erwango/zephyr_stm32_hw_support` for its `scripts/scan_zephyr.py`.
6. From this repository, with its `requirements.txt` installed, run:

   ```sh
   python scripts/refresh.py \
     --zephyr /path/to/zephyr-at-result-commit \
     --support-project /path/to/zephyr_stm32_hw_support \
     --revision RESULT_REVISION \
     --results-repo-ref TEST_RESULTS_COMMIT \
     --published-at RESULT_PUBLICATION_TIMESTAMP
   ```

   This regenerates support, a Twister plan for the farm platforms and driver
   test/sample roots, the current dashboard, and the matching history point.
   An authenticated `GH_TOKEN` can be used to increase GitHub API limits; do
   not print or commit it. The snapshot date of the farm map remains unknown.
7. Review the map and generated changes. Verify that the result revision,
   support commit, and Twister plan version match; check that expected platforms
   and fixtures appear and that no local paths or device identifiers are
   published. Run:

   ```sh
   python -m unittest discover -s tests -p 'test_*.py'
   node --test tests/test_dashboard_ui.js
   ```

8. When the user requests publication, commit the intended input, generated
   data, and any related code or tests, then push to `main` (or use the
   repository's normal review process). Confirm the **Publish STM32 test
   coverage** workflow succeeds and check the Pages site. Do not force-push.

`data/history-snapshots.json` and `data/history/` are inputs to the separate
historical rebuild in `scripts/build_history.py`. If changing historical metric
semantics or scenario mappings, review and regenerate all affected history
points rather than only the current point.

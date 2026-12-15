"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("coverage trend is collapsible and preserves its state on rerender", () => {
  const elements = new Map();
  const document = {querySelector(selector) {
    if (!elements.has(selector)) {
      elements.set(selector, {value: "", innerHTML: "", addEventListener() {}});
    }
    return elements.get(selector);
  }};
  const context = vm.createContext({document, fetch: () => new Promise(() => {})});
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../assets/app.js"), "utf8"), context);
  context.testHistory = {snapshots: [{published_at: "2026-01-01", revision: "v1",
    results_repo_ref: "abc", series: {}, overall: {reported: 1, supported: 2,
      series_with_reports: 1, series_without_reports: 0, excluded_supported: 0}}]};
  vm.runInContext("history = testHistory; renderHistory();", context);
  const output = () => document.querySelector("#history").innerHTML;
  assert.match(output(), /<details class="disclosure" id="history-trend"\s*>\s*<summary>Coverage trend<\/summary>/);
  assert.match(output(), /class="trend-chart"/);
  document.querySelector("#history-trend").open = true;
  vm.runInContext("renderHistory();", context);
  assert.match(output(), /<details class="disclosure" id="history-trend" open>/);
});

test("driver audit includes non-matrix results and paginates without hiding them", () => {
  const elements = new Map();
  const document = {querySelector(selector) {
    if (!elements.has(selector)) {
      elements.set(selector, {value: "", innerHTML: "", addEventListener() {}});
    }
    return elements.get(selector);
  }};
  const context = vm.createContext({document, fetch: () => new Promise(() => {})});
  const script = fs.readFileSync(path.join(__dirname, "../assets/app.js"), "utf8");
  vm.runInContext(script, context);

  const scenario = (name, category) =>
    ({name, category, passed: 1, failed: 0, error: 0, skipped: 0, reasons: []});
  const report = (platform, series, item) =>
    ({platform, series, source: "https://example.test/report.xml", scenarios: [item]});
  const reports = Array.from({length: 103}, (_, i) =>
    report(`board${i}`, ["stm32f4x"], scenario("drivers.missing", null)));
  reports.push(
    report("board103", ["stm32f4x"], scenario("custom.scenario", null)),
    report("board104", ["stm32f4x"], scenario("drivers.baseline", "base")),
    report("board105", [], scenario("drivers.unassociated", "adc")),
    report("board106", ["stm32f4x"], scenario("drivers.mapped", "adc")),
    report("board107", ["stm32f4x"], scenario("kernel.other", null))
  );
  context.testData = {
    reports,
    support: {series: [{name: "stm32f4x"}], categories: [
      {name: "adc", baseline: false}, {name: "base", baseline: true}
    ]}
  };
  vm.runInContext(`
    data = testData;
    driverPaths = new Map([["custom.scenario", new Set(["tests/drivers/example"])]]);
    renderDriverResults();
  `, context);
  const audit = document.querySelector("#driver-results");
  assert.match(audit.innerHTML, /106 scenario\/platform pairs/);
  assert.match(audit.innerHTML, /Showing 1–100/);
  vm.runInContext("driverResultsPage = 1; renderDriverResults();", context);
  assert.match(audit.innerHTML, /Showing 101–106/);
  assert.match(audit.innerHTML, /custom\.scenario/);
  assert.match(audit.innerHTML, /tests\/drivers\/example/);
  assert.match(audit.innerHTML, /not shown in matrix/);
  assert.match(audit.innerHTML, /no matching series/);
  assert.doesNotMatch(audit.innerHTML, /drivers\.mapped/);

  document.querySelector("#category").value = "adc";
  document.querySelector("#series").value = "stm32f4x";
  vm.runInContext("renderDriverResults();", context);
  assert.match(audit.innerHTML, /105 scenario\/platform pairs/);
  document.querySelector("#search").value = "custom.scenario";
  vm.runInContext("renderDriverResults();", context);
  assert.match(audit.innerHTML, /1 scenario\/platform pair,/);
  assert.match(audit.innerHTML, /Showing 1–1/);
  document.querySelector("#search").value = "not-found";
  vm.runInContext("renderDriverResults();", context);
  assert.match(audit.innerHTML, /No identified driver results/);

  document.querySelector("#category").value = "";
  document.querySelector("#series").value = "";
  document.querySelector("#search").value = "";
  context.testData.plan = {provided: true, instances: [
    {platform: "board106", name: "drivers.mapped", category: "adc", fixtures: []},
    {platform: "board106", name: "drivers.adc.other", category: "adc", fixtures: []},
    {platform: "board106", name: "drivers.spi.nrf_pm_runtime", category: "spi", fixtures: [],
      applicability: {status: "excluded", reason: "SoC-family filter does not match STM32",
        filter: "CONFIG_SOC_FAMILY_NORDIC_NRF"}},
  ]};
  context.testData.lab = {provided: false};
  vm.runInContext(`
    resultIndex = new Set(["board106\\0drivers.mapped"]);
    renderGaps();
  `, context);
  const gaps = document.querySelector("#gaps").innerHTML;
  assert.match(gaps, /1 combinations absent from the imported Twister reports/);
  assert.match(gaps, /drivers\.adc\.other/);
  assert.doesNotMatch(gaps, /drivers\.mapped/);
  assert.doesNotMatch(gaps, /drivers\.spi\.nrf_pm_runtime/);
  assert.match(gaps, /Needs configuration/);
  assert.match(gaps, /resolve its filter before considering farm changes/);
  document.querySelector("#show-filtered").checked = true;
  vm.runInContext("renderGaps();", context);
  const excluded = document.querySelector("#gaps").innerHTML;
  assert.match(excluded, /drivers\.spi\.nrf_pm_runtime/);
  assert.match(excluded, /Expected exclusion/);
  assert.match(excluded, /CONFIG_SOC_FAMILY_NORDIC_NRF/);
  assert.match(excluded, /no farm change suggested/);
});

test("PWM gaps show devicetree and fixture actions together", () => {
  const elements = new Map();
  const document = {querySelector(selector) {
    if (!elements.has(selector)) {
      elements.set(selector, {value: "", innerHTML: "", addEventListener() {}});
    }
    return elements.get(selector);
  }};
  const context = vm.createContext({document, fetch: () => new Promise(() => {})});
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../assets/app.js"), "utf8"), context);
  context.testData = {
    support: {zephyr_commit: "abc", series: [{name: "stm32f4x",
      socs: [{boards: ["board"]}]}], categories: [{name: "pwm", apis: []}]},
    lab: {provided: true, platforms: {"board/soc": [{connected: true, fixtures: []}]}},
    catalog: {provided: true, items: []},
    reports: [{platform: "board/soc", series: ["stm32f4x"], source: "https://example.test",
      scenarios: [{name: "drivers.pwm", category: "pwm", passed: 2, failed: 0, error: 0, skipped: 0}]}],
    plan: {provided: true, instances: [
      {name: "drivers.pwm", platform: "board/soc", category: "pwm", fixtures: [],
        applicability: {status: "needs_configuration", filter: '(dt_alias_exists("pwm-test"))'}},
      {name: "drivers.pwm.loopback", platform: "board/soc", category: "pwm",
        path: "tests/drivers/pwm/pwm_loopback", fixtures: ["pwm_loopback"],
        applicability: {status: "needs_configuration", filter: '(dt_compat_enabled("test-pwm-loopback"))'}},
    ]}
  };
  vm.runInContext(`
    data = testData;
    selected = {series: "stm32f4x", category: "pwm"};
    resultIndex = new Set(["board/soc\\0drivers.pwm"]);
    renderSelection();
    renderActions();
    renderGaps();
  `, context);
  assert.match(document.querySelector("#selection").innerHTML, /board\/soc.*drivers\.pwm/s);
  const actions = document.querySelector("#actions").innerHTML;
  assert.match(actions, /enabled test-pwm-loopback node/);
  assert.match(actions, /declared fixture\(s\): pwm_loopback/);
  assert.match(actions, /drivers\.pwm\.loopback.*board\/soc/s);
  assert.match(actions, /tests\/drivers\/pwm\/pwm_loopback\/tests\.yaml/);
  assert.doesNotMatch(actions, /matching scenarios|catalogued boards/);
  assert.doesNotMatch(actions, /pwm-test alias/);
  const gaps = document.querySelector("#gaps").innerHTML;
  assert.match(gaps, /enabled test-pwm-loopback node/);
  assert.match(gaps, /declared fixture\(s\): pwm_loopback/);
  assert.equal(vm.runInContext(`filterGuidance('(dt_alias_exists("pwm-test"))')[0]`, context)
    .includes("pwm-test alias"), true);
  assert.equal(vm.runInContext(`filterGuidance('not dt_alias_exists("pwm-test")').length`, context), 0);
  document.querySelector("#search").value = "not-a-scenario";
  vm.runInContext("renderActions();", context);
  assert.match(document.querySelector("#actions").textContent, /No unreported test\/board combinations/);
});

test("matrix highlights only supported cells with actionable farm evidence", () => {
  const elements = new Map();
  const document = {querySelector(selector) {
    if (!elements.has(selector)) {
      elements.set(selector, {value: "", innerHTML: "", addEventListener() {}});
    }
    return elements.get(selector);
  }};
  const context = vm.createContext({document, fetch: () => new Promise(() => {})});
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../assets/app.js"), "utf8"), context);
  const base = {platform: "board/soc", fixtures: [],
    applicability: {status: "needs_configuration", filter: '(dt_alias_exists("pwm-test"))'}};
  context.testData = {
    support: {series: [{name: "stm32f4x", socs: [{boards: ["board"]}]}],
      categories: [{name: "pwm", apis: [{series_support: {stm32f4x: "supported"}}]}]},
    reports: [],
    lab: {provided: true, platforms: {"board/soc": [{connected: true, fixtures: []}]}},
    plan: {provided: true, instances: [{...base, name: "drivers.pwm", category: "pwm"}]}
  };
  vm.runInContext("data = testData; resultIndex = new Set(); renderMatrix();", context);
  assert.match(document.querySelector("#matrix").innerHTML, /<th title="stm32f4x">F4<\/th>/);
  assert.match(document.querySelector("#matrix").innerHTML, /class="cell supported opportunity"/);
  assert.match(document.querySelector("#matrix").innerHTML, /additional coverage opportunity/);
  assert.match(document.querySelector("#matrix").innerHTML, /class="opportunity-mark" aria-hidden="true">⚙<\/span>/);
  assert.doesNotMatch(document.querySelector("#matrix").innerHTML, /▲/);

  context.testData.lab.platforms["board/soc"][0].connected = false;
  vm.runInContext("renderMatrix();", context);
  assert.doesNotMatch(document.querySelector("#matrix").innerHTML, /cell supported opportunity/);
  context.testData.lab.platforms["board/soc"][0].connected = true;
  context.testData.plan.instances[0].fixtures = ["pwm_loopback"];
  vm.runInContext("renderMatrix();", context);
  assert.doesNotMatch(document.querySelector("#matrix").innerHTML, /cell supported opportunity/);
  context.testData.plan.instances[0].fixtures = [];
  context.testData.plan.instances[0].status = "filtered";
  vm.runInContext("renderMatrix();", context);
  assert.doesNotMatch(document.querySelector("#matrix").innerHTML, /cell supported opportunity/);
  context.testData.plan.instances[0].status = null;
  vm.runInContext('resultIndex.add("board/soc\\0drivers.pwm"); renderMatrix();', context);
  assert.doesNotMatch(document.querySelector("#matrix").innerHTML, /cell supported opportunity/);
});

test("matrix percentages exclude matching-result opportunities from not-tested opportunities", () => {
  const elements = new Map();
  const document = {querySelector(selector) {
    if (!elements.has(selector)) {
      elements.set(selector, {value: "", innerHTML: "", addEventListener() {}});
    }
    return elements.get(selector);
  }};
  const context = vm.createContext({document, fetch: () => new Promise(() => {})});
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../assets/app.js"), "utf8"), context);
  const category = (name, state) =>
    ({name, apis: [{series_support: {stm32f4x: state}}]});
  const instance = (name, category) => ({name, category, platform: "board/soc",
    fixtures: [], applicability: {status: "no_known_blocker"}});
  context.testData = {
    support: {series: [{name: "stm32f4x", socs: [{boards: ["board"]}]}],
      categories: [category("adc", "supported"), category("pwm", "supported"),
        category("spi", "supported"), category("i2c", "not_available"),
        category("gpio", "unknown")]},
    reports: [{platform: "board/soc", series: ["stm32f4x"],
      scenarios: [{name: "adc.result", category: "adc", skipped: 1},
        {name: "i2c.result", category: "i2c"}, {name: "gpio.result", category: "gpio"}]}],
    lab: {provided: true, platforms: {"board/soc": [{connected: true, fixtures: []}]}},
    plan: {provided: true, instances: [instance("adc.extra", "adc"),
      instance("pwm.test", "pwm"), instance("i2c.test", "i2c")]}
  };
  vm.runInContext("data = testData; resultIndex = new Set(); renderMatrix();", context);
  const stats = () => document.querySelector("#matrix-stats").innerHTML;
  assert.match(stats(), /Coverage \(includes skipped tests\) <strong>33\.3%<\/strong> \(1\/3\)/);
  assert.match(stats(), /Additional coverage opportunity \(supported, not tested\) <strong>33\.3%<\/strong> \(1\/3\)/);
  const matrix = document.querySelector("#matrix").innerHTML;
  assert.match(matrix, /class="cell found opportunity"[^>]*1 matching platform report[^>]*excluded from not-tested opportunity statistic[^>]*> <span class="opportunity-mark"/);
  assert.match(matrix, /class="cell supported opportunity"[^>]*data-category="pwm"/);
  assert.match(matrix, /class="cell unknown"[^>]*data-category="i2c"[^>]*1 matching platform report; excluded from coverage[^>]*><\/button>/);
  assert.match(matrix, /class="cell unknown"[^>]*data-category="gpio"[^>]*1 matching platform report; excluded from coverage[^>]*><\/button>/);
  document.querySelector("#category").value = "pwm";
  vm.runInContext("renderMatrix();", context);
  assert.match(stats(), /Coverage \(includes skipped tests\) <strong>0\.0%<\/strong> \(0\/1\)/);
  assert.match(stats(), /Additional coverage opportunity \(supported, not tested\) <strong>100\.0%<\/strong> \(1\/1\)/);
  document.querySelector("#category").value = "i2c";
  vm.runInContext("renderMatrix();", context);
  assert.match(stats(), /Coverage \(includes skipped tests\) <strong>—<\/strong> \(0\/0\)/);
  context.testData.lab = {provided: false};
  document.querySelector("#category").value = "pwm";
  vm.runInContext("renderMatrix();", context);
  assert.match(stats(), /Additional coverage opportunity \(supported, not tested\) <strong>—<\/strong> \(plan or farm map unavailable\)/);
});

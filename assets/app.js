"use strict";

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[char]);
const num = (value) => Number(value).toLocaleString();
let data;
let selected = null;
let resultIndex;
let history = null;
let historyError = null;
let driverPaths;
let driverResultsPage = 0;
const pageSize = 100;

function supportState(category, series) {
  const states = (category.apis || []).map((api) => api.series_support[series]).filter(Boolean);
  return states.includes("supported") ? "supported" :
    states.includes("not_ported") ? "not ported" :
    states.includes("not_available") ? "not available" : "unknown";
}

function displaySeriesName(name) {
  return name.replace(/^stm32/i, "").replace(/x$/i, "").toUpperCase();
}

function matchingReports(series, category) {
  return data.reports.flatMap((report) =>
    (!series || report.series.includes(series))
      ? report.scenarios.filter((scenario) => !category || scenario.category === category)
        .map((scenario) => ({...scenario, report}))
      : []);
}

function matchingPlan(series, category) {
  if (!data.plan.provided) return [];
  return data.plan.instances.filter((instance) => {
    const board = instance.platform.split("/")[0].split("@")[0];
    const found = data.support.series.find((item) =>
      item.name === series && item.socs.some((soc) => soc.boards.includes(board)));
    return (!series || found) && (!category || instance.category === category);
  });
}

function matchesSearch(text) {
  return text.toLowerCase().includes($("#search").value.trim().toLowerCase());
}

function renderMetrics() {
  const reports = data.reports;
  const all = reports.flatMap((report) => report.scenarios);
  const counts = all.reduce((acc, item) => {
    for (const key of ["passed", "failed", "error", "skipped"]) acc[key] += item[key];
    return acc;
  }, {passed: 0, failed: 0, error: 0, skipped: 0});
  const metrics = [
    [reports.length, "Platform reports"],
    [all.length, "Reported scenario/platform pairs"],
    [counts.passed + counts.failed + counts.error + counts.skipped, "JUnit testcases"],
    [counts.failed + counts.error, "Failed / error testcases"],
    [counts.skipped, "Skipped testcases"]
  ];
  $("#metrics").innerHTML = metrics.map(([value, label]) =>
    `<div class="metric"><strong>${num(value)}</strong><span>${escapeHtml(label)}</span></div>`).join("");
}

function percentage(reported, supported) {
  return reported === null || supported === 0 ? "—" :
    `${(100 * reported / supported).toFixed(1)}%`;
}

function historyChart(snapshots, seriesFilter) {
  const width = 1050, height = 270, left = 58, right = 28, top = 18, bottom = 54;
  const plotWidth = width - left - right, plotHeight = height - top - bottom;
  const times = snapshots.map((snapshot) => Date.parse(snapshot.published_at));
  const start = Math.min(...times), end = Math.max(...times);
  const x = (time) => left + (end === start ? plotWidth / 2 : (time - start) / (end - start) * plotWidth);
  const y = (value) => top + (100 - value) * plotHeight / 100;
  const grid = [0, 25, 50, 75, 100].map((value) =>
    `<line x1="${left}" y1="${y(value)}" x2="${width - right}" y2="${y(value)}" class="chart-grid"/>
     <text x="${left - 10}" y="${y(value) + 4}" text-anchor="end">${value}%</text>`).join("");
  let segment = [];
  const segments = [];
  const dots = [], labels = [];
  for (const [index, snapshot] of snapshots.entries()) {
    const metric = seriesFilter ? snapshot.series[seriesFilter] : snapshot.overall;
    const px = x(times[index]);
    labels.push(`<text x="${px}" y="${height - 10}" text-anchor="middle">${escapeHtml(snapshot.published_at.slice(5, 10))}</text>`);
    if (!metric || metric.reported === null || metric.supported === 0) {
      if (segment.length) segments.push(segment);
      segment = [];
      dots.push(`<text x="${px}" y="${height - 29}" text-anchor="middle" class="chart-missing"><title>${escapeHtml(snapshot.published_at.slice(0, 10))}: no measurable report</title>—</text>`);
      continue;
    }
    const value = 100 * metric.reported / metric.supported;
    const py = y(value);
    segment.push(`${px},${py}`);
    dots.push(`<circle cx="${px}" cy="${py}" r="5" class="chart-point"><title>${escapeHtml(snapshot.published_at.slice(0, 10))}: ${percentage(metric.reported, metric.supported)} (${metric.reported}/${metric.supported})</title></circle>`);
  }
  if (segment.length) segments.push(segment);
  const lines = segments.map((points) => `<polyline points="${points.join(" ")}" class="chart-line"/>`).join("");
  const name = seriesFilter || "all reported series";
  return `<div class="chart-wrap"><svg class="trend-chart" viewBox="0 0 ${width} ${height}" role="img"
    aria-label="Reported test coverage trend for ${escapeHtml(name)}; exact values are in Snapshot details.">
    ${grid}${lines}${dots.join("")}${labels.join("")}</svg></div>
    <p class="muted chart-caption">Publication date (MM-DD) · fixed 0–100% scale · gaps represent missing reports or zero supported pairs. Hover points for exact counts.</p>`;
}

function seriesBars(snapshot, seriesFilter) {
  const names = Object.keys(snapshot.series).sort().filter((name) => !seriesFilter || name === seriesFilter);
  const rows = names.map((name) => {
    const metric = snapshot.series[name];
    const value = metric.reported !== null && metric.supported > 0
      ? 100 * metric.reported / metric.supported : null;
    const bar = value === null
      ? `<span class="muted">No report or supported pairs</span>`
      : `<progress max="100" value="${value}" aria-label="${escapeHtml(name)} reported test coverage"></progress>`;
    const count = value === null ? "—" : `${percentage(metric.reported, metric.supported)} (${metric.reported}/${metric.supported})`;
    return `<div class="series-bar"><span>${escapeHtml(name)}</span>${bar}<strong>${escapeHtml(count)}</strong></div>`;
  }).join("");
  return `<div class="series-bars">${rows || '<p class="muted">Series absent from this snapshot.</p>'}</div>`;
}

function renderHistory() {
  if (historyError) {
    $("#history").innerHTML = `<div class="empty">History unavailable: ${escapeHtml(historyError)}</div>`;
    return;
  }
  if (!history) return;
  const seriesFilter = $("#series").value;
  const snapshots = history.snapshots;
  if (!snapshots.length) {
    $("#history").innerHTML = '<div class="empty">No historical snapshots available.</div>';
    return;
  }
  const rows = snapshots.map((snapshot) => {
    const metric = seriesFilter ? snapshot.series[seriesFilter] : snapshot.overall;
    const count = metric ? `${metric.reported ?? "—"} / ${metric.supported}` : "—";
    const percent = metric ? percentage(metric.reported, metric.supported) : "—";
    const coverage = seriesFilter
      ? metric ? `${metric.platform_reports} platform reports` : "Series absent from snapshot"
      : `${metric.series_with_reports} series with reports; ${metric.series_without_reports} without (${metric.excluded_supported} supported pairs excluded)`;
    const url = `https://github.com/zephyrproject-rtos/test_results/tree/${snapshot.results_repo_ref}/results/${snapshot.revision}`;
    return `<tr><td>${escapeHtml(snapshot.published_at.slice(0, 10))}</td>
      <td><a href="${escapeHtml(url)}">${escapeHtml(snapshot.revision)}</a></td>
      <td><strong>${percent}</strong></td><td>${count}</td><td>${escapeHtml(coverage)}</td></tr>`;
  }).join("");
  const seriesNames = [...new Set(snapshots.flatMap((snapshot) => Object.keys(snapshot.series)))].sort()
    .filter((name) => !seriesFilter || name === seriesFilter);
  const seriesRows = seriesNames.map((name) => `<tr><td>${escapeHtml(name)}</td>${snapshots.map((snapshot) => {
    const metric = snapshot.series[name];
    if (!metric) return "<td>—<br><span class=\"muted\">Series absent</span></td>";
    if (!metric.platform_reports) return `<td>—<br><span class="muted">No report · ${metric.supported} supported</span></td>`;
    const missing = metric.unreported.map(escapeHtml).join(", ");
    return `<td><strong>${percentage(metric.reported, metric.supported)}</strong> <span class="muted">(${metric.reported}/${metric.supported})</span>
      <br><span class="muted">${metric.platform_reports} platform report(s)</span>
      ${missing ? `<details><summary>Without matching result</summary>${missing}</details>` : ""}</td>`;
  }).join("")}</tr>`).join("");
  const trendOpen = $("#history-trend")?.open ? "open" : "";
  const seriesOpen = $("#history-by-series")?.open ? "open" : "";
  const snapshotsOpen = $("#history-snapshots")?.open ? "open" : "";
  const seriesHistoryOpen = $("#history-series-history")?.open ? "open" : "";
  $("#history").innerHTML = `<details class="disclosure" id="history-trend" ${trendOpen}>
      <summary>Coverage trend</summary>${historyChart(snapshots, seriesFilter)}</details>
    <details class="disclosure" id="history-by-series" ${seriesOpen}>
      <summary>By series · ${escapeHtml(snapshots[snapshots.length - 1].published_at.slice(0, 10))}</summary>
      ${seriesBars(snapshots[snapshots.length - 1], seriesFilter)}</details>
    <details class="disclosure" id="history-snapshots" ${snapshotsOpen}><summary>Snapshot details</summary>
    <div class="scroll"><table><thead><tr><th>Published</th><th>Result snapshot</th>
    <th>Reported test coverage</th><th>Pairs reported / supported</th><th>Report scope</th></tr></thead>
    <tbody>${rows}</tbody></table></div>
    <p class="muted">Each snapshot uses its own Zephyr support and test catalogue; changes in support,
    available boards, mappings or campaign scope can change the denominator or score. A zero is not proof of no testing.</p></details>
    <details class="disclosure" id="history-series-history" ${seriesHistoryOpen}><summary>Series history</summary>
    <div class="scroll"><table><thead><tr><th>Series</th>${snapshots.map((snapshot) =>
    `<th>${escapeHtml(snapshot.published_at.slice(0, 10))}</th>`).join("")}</tr></thead>
    <tbody>${seriesRows}</tbody></table></div></details>`;
}

function renderMatrix() {
  const seriesFilter = $("#series").value;
  const categoryFilter = $("#category").value;
  const series = data.support.series.filter((item) => !seriesFilter || item.name === seriesFilter);
  const categories = data.support.categories.filter((item) =>
    !item.baseline && (!categoryFilter || item.name === categoryFilter));
  const lookup = new Map();
  const opportunityCells = new Set();
  const boardSeries = new Map();
  for (const item of data.support.series) {
    for (const board of item.socs.flatMap((soc) => soc.boards)) {
      if (!boardSeries.has(board)) boardSeries.set(board, new Set());
      boardSeries.get(board).add(item.name);
    }
  }
  for (const instance of data.plan?.instances || []) {
    if (!instance.category || !configurationOpportunity(instance)) continue;
    const board = instance.platform.split("/")[0].split("@")[0];
    for (const seriesName of boardSeries.get(board) || []) {
      opportunityCells.add(`${seriesName}|${instance.category}`);
    }
  }
  for (const report of data.reports) {
    const cats = new Set(report.scenarios.map((scenario) => scenario.category).filter(Boolean));
    for (const seriesName of report.series) {
      for (const category of cats) {
        const key = `${seriesName}|${category}`;
        lookup.set(key, (lookup.get(key) || 0) + 1);
      }
    }
  }
  let covered = 0, notTested = 0, opportunities = 0;
  for (const item of series) {
    for (const category of categories) {
      if (supportState(category, item.name) !== "supported") continue;
      const key = `${item.name}|${category.name}`;
      if (lookup.has(key)) {
        covered++;
      } else {
        notTested++;
        if (opportunityCells.has(key)) opportunities++;
      }
    }
  }
  const supported = covered + notTested;
  const opportunityPercent = data.plan?.provided && data.lab?.provided
    ? percentage(opportunities, supported) : "—";
  const opportunityCount = data.plan?.provided && data.lab?.provided
    ? `${num(opportunities)}/${num(supported)}` : "plan or farm map unavailable";
  $("#matrix-stats").innerHTML =
    `<span>Coverage (includes skipped tests) <strong>${percentage(covered, supported)}</strong> (${num(covered)}/${num(supported)})</span>
     <span>Additional coverage opportunity (supported, not tested) <strong>${opportunityPercent}</strong> (${opportunityCount})</span>`;
  $("#matrix").innerHTML = `<thead><tr><th>API category</th>${series.map((item) =>
    `<th title="${escapeHtml(item.name)}">${escapeHtml(displaySeriesName(item.name))}</th>`).join("")}</tr></thead><tbody>${categories.map((category) =>
    `<tr><td><strong class="matrix-category">${escapeHtml(category.name)}</strong><span class="matrix-group">${escapeHtml(category.group)}</span></td>${
      series.map((item) => {
        const count = lookup.get(`${item.name}|${category.name}`) || 0;
        const state = supportState(category, item.name);
        const opportunity = state === "supported" && opportunityCells.has(`${item.name}|${category.name}`);
        const style = state !== "supported" ? "unknown" : count ? "found" : "supported";
        const label = count ? "" : "—";
        const description = `${state}; ${count} matching platform report${count === 1 ? "" : "s"}${state !== "supported" ? "; excluded from coverage" : ""}${opportunity ? `; additional coverage opportunity, effort unverified${count ? "; excluded from not-tested opportunity statistic" : ""}` : ""}`;
        return `<td><button class="cell ${style}${opportunity ? " opportunity" : ""}" data-series="${escapeHtml(item.name)}" data-category="${escapeHtml(category.name)}" title="${escapeHtml(description)}" aria-label="${escapeHtml(`${item.name}, ${category.name}: ${description}`)}">${label}${opportunity ? ' <span class="opportunity-mark" aria-hidden="true">⚙</span>' : ""}</button></td>`;
      }).join("")}</tr>`).join("")}</tbody>`;
}

function renderSelection() {
  if (!selected) return;
  const category = data.support.categories.find((item) => item.name === selected.category);
  const series = data.support.series.find((item) => item.name === selected.series);
  const reports = matchingReports(selected.series, selected.category);
  const instances = matchingPlan(selected.series, selected.category);
  const compatible = (category.apis || []).map((api) =>
    `${escapeHtml(api.compatible)}: ${escapeHtml(api.series_support[selected.series] || "unknown")}`);
  const boardCount = new Set(series.socs.flatMap((soc) => soc.boards)).size;
  const resultRows = reports.map((item) =>
    `<li>${escapeHtml(item.report.platform)} · ${escapeHtml(item.name)}:
      ${num(item.passed)} pass, ${num(item.failed + item.error)} fail/error, ${num(item.skipped)} skip
      · <a href="${escapeHtml(item.report.source)}">JUnit</a></li>`).join("");
  $("#selection").innerHTML = `<h3>${escapeHtml(selected.series)} · ${escapeHtml(selected.category)}</h3>
    <p><strong>${escapeHtml(supportState(category, selected.series))}</strong> at series level;
    ${num(boardCount)} catalogued boards; ${num(reports.length)} matching reported scenario/platform pairs;
    ${data.plan.provided ? `${num(instances.length)} Twister test/board combinations` : "no Twister test selection supplied"}.</p>
    <p class="muted">Compatibles: ${compatible.join(" · ") || "none in support snapshot"}</p>
    <p>Category matches do not identify which compatible was tested.</p>
    ${reports.length ? `<details><summary>View ${num(reports.length)} reported scenario/platform pairs</summary><ul>${resultRows}</ul></details>` : ""}`;
}

function sourceLink(item) {
  const path = item.metadata || (item.path ? `${item.path}/tests.yaml` : "");
  if (!path) return "";
  const url = `https://github.com/zephyrproject-rtos/zephyr/blob/${data.support.zephyr_commit}/${path.split("/").map(encodeURIComponent).join("/")}`;
  return `<a href="${escapeHtml(url)}">metadata</a>`;
}

function renderActions() {
  if (!selected) {
    $("#actions").textContent = "Select a matrix cell to see suggested actions.";
    return;
  }
  if (!data.plan?.provided) {
    $("#actions").textContent = "Supply a revision-matched Twister plan to identify board-specific actions.";
    return;
  }
  const missing = matchingPlan(selected.series, selected.category).filter((item) =>
    item.status !== "filtered" && item.applicability?.status !== "excluded" &&
    !resultIndex.has(`${item.platform}\0${item.name}`) &&
    matchesSearch(`${item.platform} ${item.name} ${item.path || ""}`));
  if (!missing.length) {
    $("#actions").textContent = "No unreported test/board combinations in this plan and selection. Check other tests or platforms.";
    return;
  }
  missing.sort((a, b) => Number(configurationOpportunity(b)) - Number(configurationOpportunity(a)) ||
    a.platform.localeCompare(b.platform) || a.name.localeCompare(b.name));
  const rows = missing.slice(0, 100).map((item) => {
    const steps = actionSteps(item);
    const opportunity = configurationOpportunity(item);
    return `<li class="action-item${opportunity ? " opportunity-step" : ""}">
      <strong>${opportunity ? '<span class="opportunity-mark" role="img" aria-label="Additional coverage opportunity" title="Additional coverage opportunity">⚙</span> ' : ""}${escapeHtml(item.name)}</strong> · ${escapeHtml(item.platform)}
      ${sourceLink(item) ? `· ${sourceLink(item)}` : ""}
      <ul>${steps.map((step) => `<li>${escapeHtml(step)}</li>`).join("")}</ul></li>`;
  }).join("");
  $("#actions").innerHTML = `<p class="muted">Not reported; check test configuration and farm setup.</p>
    <ul class="action-list">${rows}</ul>
    ${missing.length > 100 ? `<p class="muted">Showing 100 of ${num(missing.length)}; use search to narrow.</p>` : ""}`;
}

function actionSteps(instance) {
  const steps = filterGuidance(instance.applicability?.filter);
  if (instance.applicability?.status !== "no_known_blocker" && !steps.length) {
    steps.push("Resolve the test filter with Twister.");
  }
  if (!data.lab?.provided) {
    steps.push("Check farm board and fixture availability.");
  } else {
    const devices = data.lab.platforms[instance.platform] || [];
    if (!devices.length) {
      steps.push("Check whether this board is available in the farm.");
    } else if (!Array.isArray(instance.fixtures)) {
      steps.push("Check required fixtures.");
    } else {
      const configured = devices.filter((device) =>
        instance.fixtures.every((fixture) => device.fixtures.includes(fixture)));
      if (!configured.length) {
        steps.push(`Check adding the declared fixture(s): ${instance.fixtures.join(", ")}.`);
      } else if (!configured.some((device) => device.connected === true)) {
        steps.push("Check the connection of a board with the required fixtures.");
      }
    }
  }
  if (!steps.length) steps.push("Check eligibility and campaign selection; run the test.");
  return steps;
}

function filterGuidance(filter) {
  const text = (filter || "").trim();
  const alias = text.match(/^\(*\s*dt_alias_exists\(["']([a-z0-9_-]+)["']\)\s*\)*$/);
  if (alias) {
    return [`Check the board/test devicetree for the ${alias[1]} alias; add or adapt a board overlay if missing, then configure the test.`];
  }
  const compatible = text.match(/^\(*\s*dt_compat_enabled\(["']([a-z0-9,_-]+)["']\)\s*\)*$/);
  if (compatible) {
    return [`Check the board/test devicetree for an enabled ${compatible[1]} node; add or adapt a board overlay if needed, then configure the test.`];
  }
  return [];
}

function configurationOpportunity(instance) {
  if (!data.plan?.provided || !data.lab?.provided || instance.status === "filtered" ||
      instance.applicability?.status === "excluded" ||
      resultIndex.has(`${instance.platform}\0${instance.name}`) ||
      !Array.isArray(instance.fixtures)) return false;
  const devices = data.lab.platforms[instance.platform] || [];
  if (!devices.some((device) => device.connected === true &&
      instance.fixtures.every((fixture) => device.fixtures.includes(fixture)))) return false;
  return instance.applicability?.status === "no_known_blocker" ||
    (instance.applicability?.status === "needs_configuration" &&
      filterGuidance(instance.applicability.filter).length > 0);
}

function labEvidence(instance) {
  if (!data.lab.provided) return "No farm map supplied";
  const devices = data.lab.platforms[instance.platform];
  if (!devices || devices.length === 0) return "Platform not listed in map";
  const fixtures = instance.fixtures;
  if (fixtures === null) return "Platform listed; fixtures unknown";
  if (fixtures.length && !devices.some((device) =>
    fixtures.every((fixture) => device.fixtures.includes(fixture)))) {
    return `Declared fixture not listed: ${fixtures.join(", ")}`;
  }
  return fixtures.length ? `Platform and declared fixture listed: ${fixtures.join(", ")}` : "Platform listed; no declared fixture";
}

function nextAction(instance) {
  if (instance.applicability?.status === "excluded") {
    return "Expected exclusion; no farm change suggested.";
  }
  if (instance.status === "filtered") {
    return `Review the Twister filter and board/test configuration. ${filterGuidance(instance.applicability?.filter).join(" ")}`.trim();
  }
  if (!instance.applicability || instance.applicability.status === "needs_configuration") {
    const steps = filterGuidance(instance.applicability?.filter);
    if (data.lab.provided && instance.fixtures?.length) {
      const devices = data.lab.platforms[instance.platform];
      if (devices?.length && !devices.some((device) =>
        instance.fixtures.every((fixture) => device.fixtures.includes(fixture)))) {
        steps.push(`Check adding the declared fixture(s): ${instance.fixtures.join(", ")}.`);
      }
    }
    return `Configure this test for this board with Twister and resolve its filter before considering farm changes. ${steps.join(" ")}`.trim();
  }
  if (!data.lab.provided) return "Provide a farm map and review board eligibility.";
  const devices = data.lab.platforms[instance.platform];
  if (!devices || devices.length === 0) return "Consider adding this platform to the farm; verify test eligibility first.";
  if (instance.fixtures === null) return "Check test fixture requirements and board configuration.";
  const configured = devices.filter((device) =>
    instance.fixtures.every((fixture) => device.fixtures.includes(fixture)));
  if (!configured.length) {
    return `Investigate adding required fixture(s): ${instance.fixtures.join(", ")}; verify eligibility first.`;
  }
  if (!configured.some((device) => device.connected === true)) {
    return "Check connection of a board with the required fixtures and verify test eligibility.";
  }
  return "Investigate campaign selection, board configuration and build-time filters; test execution is not established.";
}

function renderGaps() {
  if (!data.plan.provided) {
    $("#gaps").innerHTML = `<div class="empty">No revision-matched Twister test selection supplied.
      Add one to compare selected and filtered scenarios against published results.</div>`;
    return;
  }
  const series = selected?.series || $("#series").value;
  const category = selected?.category || $("#category").value;
  const allMissing = matchingPlan(series, category).filter((item) =>
    !resultIndex.has(`${item.platform}\0${item.name}`) &&
    matchesSearch(`${item.platform} ${item.name} ${item.reason || ""}`));
  const missing = allMissing.filter((item) => $("#show-filtered").checked ||
    (item.status !== "filtered" && item.applicability?.status !== "excluded"));
  if (!missing.length) {
    $("#gaps").innerHTML = `<div class="empty">No visible test/board combinations absent from the imported Twister reports match this selection.
      ${num(allMissing.length)} excluded combinations hidden. This is not proof of complete coverage.</div>`;
    return;
  }
  const rows = missing.slice(0, 250).map((item) => {
    const applicability = item.applicability;
    const status = applicability?.status === "excluded" ? "Expected exclusion" :
      item.status === "filtered" ? "Twister excluded" :
      applicability?.status === "no_known_blocker" ? "No known metadata blocker" : "Needs configuration";
    return `<tr><td>${escapeHtml(item.platform)}</td><td>${escapeHtml(item.name)}</td>
     <td><span class="status">${status}</span>
       <br><span class="muted">${escapeHtml(item.reason || applicability?.reason || "Metadata not assessed")}</span>
       ${applicability?.filter ? `<details><summary>Test filter</summary><code>${escapeHtml(applicability.filter)}</code></details>` : ""}
       ${sourceLink(item)}</td>
     <td>${escapeHtml(labEvidence(item))}</td><td>${escapeHtml(nextAction(item))}</td></tr>`;
  }).join("");
  const platforms = new Set(data.plan.instances.map((item) => item.platform)).size;
  $("#gaps").innerHTML = `<p class="muted">${num(missing.length)} combinations absent from the imported Twister reports; showing up to 250.
    ${num(allMissing.length - missing.length)} excluded combinations hidden.
    Twister covers ${num(platforms)} platforms and selected test directories; filters may be unresolved.
    Map entries do not prove availability or wiring.</p>
    <div class="scroll"><table><thead><tr><th>Platform</th><th>Scenario</th><th>Twister status / reason</th><th>Farm map evidence</th><th>Suggested investigation</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function renderDriverResults() {
  const series = selected?.series || $("#series").value;
  const matrixCategories = new Set(data.support.categories.filter((item) => !item.baseline)
    .map((item) => item.name));
  const matrixSeries = new Set(data.support.series.map((item) => item.name));
  const items = matchingReports(series, "").filter((item) => {
    const driverRelated = /^(drivers|sample\.drivers)\./.test(item.name) || driverPaths.has(item.name);
    const visibleCell = matrixCategories.has(item.category) &&
      item.report.series.some((name) => matrixSeries.has(name));
    return driverRelated && !visibleCell &&
      matchesSearch(`${item.name} ${item.report.platform} ${item.category || ""}`);
  });
  driverResultsPage = renderDriverResultTable(items, driverResultsPage);
}

function renderDriverResultTable(items, page) {
  const container = $("#driver-results");
  if (!items.length) {
    container.innerHTML = `<div class="empty">No identified driver results outside the matrix match the series and search filters.</div>`;
    return 0;
  }
  const pages = Math.ceil(items.length / pageSize);
  page = Math.min(page, pages - 1);
  const rows = items.slice(page * pageSize, (page + 1) * pageSize).map((item) => {
    const reasons = item.reasons.map((reason) => `${reason.reason} (${reason.count})`).join("; ");
    const paths = driverPaths.get(item.name);
    let explanation = item.category ? `Matching category: ${item.category}` : "No category mapping";
    if (item.category) {
      const category = data.support.categories.find((entry) => entry.name === item.category);
      explanation += !category || category.baseline ? " (not shown in matrix)" : " (no matching series)";
    }
    return `<tr><td>${escapeHtml(item.report.platform)}</td><td>${escapeHtml(item.name)}
      <br><span class="muted">${escapeHtml(explanation)}</span>
      ${paths ? `<br><span class="muted">Matching metadata directories: ${escapeHtml([...paths].join(", "))}</span>` : ""}</td>
      <td class="count"><span class="good">${num(item.passed)} pass</span> · <span class="bad">${num(item.failed)} fail · ${num(item.error)} error</span> · <span class="warn">${num(item.skipped)} skip</span>
      ${reasons ? `<br><span class="muted">${escapeHtml(reasons)}</span>` : ""}</td>
      <td><a href="${escapeHtml(item.report.source)}">JUnit</a><br><span class="muted">${escapeHtml(item.report.timestamp || "date unknown")}</span></td></tr>`;
  }).join("");
  const scenarios = new Map();
  for (const item of items) scenarios.set(item.name, (scenarios.get(item.name) || 0) + 1);
  const summary = `<details open><summary>Scenarios by platform-result count</summary>
    <div class="scenario-summary">${[...scenarios].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([name, count]) => `<span>${escapeHtml(name)} <strong>${num(count)}</strong></span>`).join("")}</div></details>`;
  container.innerHTML = `<p class="muted">${num(items.length)} scenario/platform ${items.length === 1 ? "pair" : "pairs"},
    ${num(scenarios.size)} distinct ${scenarios.size === 1 ? "scenario" : "scenarios"}.
    Showing ${num(page * pageSize + 1)}–${num(Math.min((page + 1) * pageSize, items.length))}.</p>
    ${summary}
    <div class="scroll"><table><thead><tr><th>Platform</th><th>Scenario</th><th>JUnit outcomes</th><th>Source / timestamp</th></tr></thead><tbody>${rows}</tbody></table></div>
    <nav class="pagination" aria-label="Driver results pages">
      <button type="button" data-page="previous" ${page === 0 ? "disabled" : ""}>Previous</button>
      <span>Page ${num(page + 1)} of ${num(pages)}</span>
      <button type="button" data-page="next" ${page === pages - 1 ? "disabled" : ""}>Next</button>
    </nav>`;
  return page;
}

function render() {
  renderHistory();
  renderMatrix();
  renderSelection();
  renderActions();
  renderGaps();
  renderDriverResults();
}

async function start() {
  try {
    const response = await fetch("data/dashboard.json", {cache: "no-store"});
    if (!response.ok) throw new Error(`data/dashboard.json: HTTP ${response.status}`);
    data = await response.json();
    driverPaths = new Map();
    const addDriverPath = (name, path) => {
      if (!/^(tests|samples)\/drivers\//.test(path || "")) return;
      if (!driverPaths.has(name)) driverPaths.set(name, new Set());
      driverPaths.get(name).add(path);
    };
    for (const [name, paths] of Object.entries(data.catalog?.driver_paths || {})) {
      for (const path of paths) addDriverPath(name, path);
    }
    for (const item of [...(data.catalog?.items || []), ...(data.plan?.instances || [])]) {
      addDriverPath(item.name, item.path);
    }
    resultIndex = new Set(data.reports.flatMap((report) =>
      report.scenarios.map((scenario) => `${report.platform}\0${scenario.name}`)));
    $("#provenance").textContent = `Zephyr ${data.support.zephyr_commit.slice(0, 12)} · Results ${data.results_revision} · Generated ${data.generated_at}` +
      (data.lab.provided ? ` · Farm map ${data.lab.observed_at || "date unknown"}` : " · No farm map");
    $("#series").innerHTML += data.support.series.map((item) =>
      `<option value="${escapeHtml(item.name)}">${escapeHtml(item.name)}</option>`).join("");
    $("#category").innerHTML += data.support.categories.filter((item) => !item.baseline).map((item) =>
      `<option value="${escapeHtml(item.name)}">${escapeHtml(item.name)}</option>`).join("");
    renderMetrics();
    render();
    $("#dashboard").hidden = false;
    try {
      const historyResponse = await fetch("data/history.json", {cache: "no-store"});
      if (!historyResponse.ok) throw new Error(`HTTP ${historyResponse.status}`);
      history = await historyResponse.json();
    } catch (error) {
      historyError = error.message;
    }
    renderHistory();
  } catch (error) {
    $("#error").hidden = false;
    $("#error").textContent = `Could not load dashboard: ${error.message}. Build the data and serve this directory over HTTP.`;
    $("#provenance").textContent = "Data unavailable";
  }
}

$("#matrix").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-series]");
  if (!button) return;
  selected = {series: button.dataset.series, category: button.dataset.category};
  driverResultsPage = 0;
  render();
});
for (const selector of ["#series", "#category"]) {
  $(selector).addEventListener("change", () => {
    selected = null; driverResultsPage = 0;
    $("#selection").textContent = "Select a matrix cell to see its evidence."; render();
  });
}
$("#search").addEventListener("input", () => {
  driverResultsPage = 0;
  renderActions(); renderGaps(); renderDriverResults();
});
$("#driver-results").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-page]");
  if (!button || button.disabled) return;
  driverResultsPage += button.dataset.page === "next" ? 1 : -1;
  renderDriverResults();
});
$("#show-filtered").addEventListener("change", renderGaps);
start();

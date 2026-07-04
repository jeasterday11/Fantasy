"use strict";

const state = {
  playersCsv: "",
  lineupsCsv: "",
  wideCsv: "",
  uploadCsv: "",
  swapCsv: "",
  updateAuditCsv: "",
};

const $ = (id) => document.getElementById(id);

function showToast(message) {
  const toast = $("toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => toast.classList.add("hidden"), 2800);
}

function setNotice(element, message, isError = false) {
  element.textContent = message;
  element.classList.remove("hidden", "error");
  if (isError) element.classList.add("error");
}

async function readFile(input, fallback = "") {
  const file = input.files && input.files[0];
  return file ? file.text() : fallback;
}

function bindFileName(inputId, labelId, emptyText) {
  $(inputId).addEventListener("change", () => {
    const file = $(inputId).files[0];
    $(labelId).textContent = file ? file.name : emptyText;
  });
}

async function postJson(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

async function withLoading(button, operation) {
  button.disabled = true;
  button.classList.add("loading");
  try {
    return await operation();
  } finally {
    button.disabled = false;
    button.classList.remove("loading");
  }
}

function downloadText(filename, text) {
  const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function commonControls() {
  return {
    sport: $("sport").value,
    mode: $("mode").value,
    covariance_weight: $("covariance-weight").value,
    ownership_weight: $("ownership-weight").value,
    robust_mean_weight: $("robust-mean-weight").value,
    covariance_shrinkage: $("covariance-shrinkage").value,
    nfl_qb_stack: $("qb-stack").value,
    nfl_bring_back: $("bring-back").value,
    forbid_dst_vs_offense: $("forbid-dst").checked,
    time_limit: 30,
    mip_gap: 0.01,
  };
}

function updateSession() {
  $("pool-state").textContent = state.playersCsv ? "Ready" : "Not loaded";
  $("lineup-state").textContent = state.lineupsCsv ? "Ready" : "Not built";
  $("sport-state").textContent = $("sport").value.toUpperCase();
}

function metric(label, value) {
  const wrapper = document.createElement("span");
  const strong = document.createElement("strong");
  strong.textContent = value;
  wrapper.append(strong, document.createTextNode(label));
  return wrapper;
}

function renderLineups(lineups) {
  const container = $("lineup-results");
  container.replaceChildren();
  lineups.forEach((lineup) => {
    const card = document.createElement("article");
    card.className = "lineup-card";
    const head = document.createElement("div");
    head.className = "lineup-head";
    const title = document.createElement("b");
    title.textContent = `Lineup ${lineup.lineup}`;
    const metrics = document.createElement("div");
    metrics.className = "metric-strip";
    metrics.append(
      metric("Salary", `$${Number(lineup.salary).toLocaleString()}`),
      metric("Projection", Number(lineup.projection).toFixed(2)),
      metric("Floor", lineup.minimum_scenario == null ? "—" : Number(lineup.minimum_scenario).toFixed(2))
    );
    head.append(title, metrics);
    card.append(head);
    lineup.assignments.forEach((assignment) => {
      const row = document.createElement("div");
      row.className = "roster-row";
      const slot = document.createElement("span");
      slot.className = "slot";
      slot.textContent = assignment.slot;
      const name = document.createElement("b");
      name.textContent = assignment.name;
      const team = document.createElement("span");
      team.className = "team";
      team.textContent = assignment.team;
      const salary = document.createElement("span");
      salary.className = "salary";
      salary.textContent = `$${Number(assignment.salary).toLocaleString()}`;
      const projection = document.createElement("span");
      projection.className = "projection";
      projection.textContent = Number(assignment.projection).toFixed(2);
      row.append(slot, name, team, salary, projection);
      card.append(row);
    });
    container.append(card);
  });
}

$("sport").addEventListener("change", updateSession);

$("prepare-button").addEventListener("click", async () => {
  const button = $("prepare-button");
  const resultBox = $("validation-result");
  try {
    await withLoading(button, async () => {
      const salariesCsv = await readFile($("salary-file"));
      const projectionsCsv = await readFile($("projection-file"));
      const data = await postJson("/api/prepare", {
        sport: $("sport").value,
        salaries_csv: salariesCsv,
        projections_csv: projectionsCsv,
        allow_missing: $("allow-missing").checked,
      });
      state.playersCsv = data.players_csv;
      state.lineupsCsv = "";
      state.wideCsv = "";
      const validation = data.validation;
      resultBox.replaceChildren();
      const headline = document.createElement("b");
      headline.textContent = validation.feasible ? "Slate is feasible." : "Slate is not feasible.";
      const details = document.createElement("span");
      details.textContent = ` ${data.merge.matched_count}/${data.merge.player_count} players matched · ${validation.team_count} teams · ${validation.scenario_count} scenarios.`;
      resultBox.append(headline, details);
      if (validation.warnings.length) {
        const warnings = document.createElement("p");
        warnings.textContent = validation.warnings.join(" · ");
        resultBox.append(warnings);
      }
      resultBox.classList.remove("hidden", "error");
      if (!validation.feasible) resultBox.classList.add("error");
      $("download-players").disabled = false;
      updateSession();
      showToast("Player pool prepared");
    });
  } catch (error) {
    setNotice(resultBox, error.message, true);
  }
});

$("optimizer-player-file").addEventListener("change", async () => {
  const file = $("optimizer-player-file").files[0];
  $("optimizer-player-name").textContent = file ? file.name : "No override selected";
  if (file) {
    state.playersCsv = await file.text();
    state.lineupsCsv = "";
    updateSession();
  }
});

$("optimize-button").addEventListener("click", async () => {
  const button = $("optimize-button");
  const notice = $("optimize-notice");
  notice.classList.add("hidden");
  try {
    await withLoading(button, async () => {
      if (!state.playersCsv) throw new Error("Prepare or upload a player pool first.");
      const data = await postJson("/api/optimize", {
        ...commonControls(),
        players_csv: state.playersCsv,
        lineups: $("lineup-count").value,
        max_overlap: $("max-overlap").value,
        max_exposure: $("max-exposure").value,
      });
      state.lineupsCsv = data.lineups_csv;
      state.wideCsv = data.wide_csv;
      renderLineups(data.lineups);
      $("download-audit").disabled = false;
      $("download-wide").disabled = false;
      updateSession();
      const approximate = data.lineups.some((lineup) => !lineup.solver_optimal);
      setNotice(
        notice,
        approximate
          ? `Built ${data.lineups.length} feasible lineup(s); time limit reached before proof of optimality.`
          : `Built ${data.lineups.length} optimal lineup(s).`
      );
      showToast("Lineups generated");
    });
  } catch (error) {
    setNotice(notice, error.message, true);
  }
});

$("export-button").addEventListener("click", async () => {
  const button = $("export-button");
  const notice = $("export-notice");
  try {
    await withLoading(button, async () => {
      if (!state.playersCsv || !state.lineupsCsv) throw new Error("Generate lineups first.");
      const templateCsv = await readFile($("entry-template-file"));
      const data = await postJson("/api/export", {
        sport: $("sport").value,
        players_csv: state.playersCsv,
        lineups_csv: state.lineupsCsv,
        entry_template_csv: templateCsv,
      });
      state.uploadCsv = data.upload_csv;
      $("download-upload").disabled = false;
      setNotice(notice, "Upload CSV is ready. Review it before submitting.");
      showToast("DraftKings CSV created");
    });
  } catch (error) {
    setNotice(notice, error.message, true);
  }
});

$("swap-button").addEventListener("click", async () => {
  const button = $("swap-button");
  const notice = $("swap-notice");
  try {
    await withLoading(button, async () => {
      const playersCsv = await readFile($("swap-player-file"), state.playersCsv);
      const lineupsCsv = await readFile($("swap-lineup-file"), state.lineupsCsv);
      const updatesCsv = await readFile($("update-file"));
      if (!playersCsv || !lineupsCsv) throw new Error("Provide a player pool and existing lineups.");
      const data = await postJson("/api/late-swap", {
        ...commonControls(),
        players_csv: playersCsv,
        lineups_csv: lineupsCsv,
        updates_csv: updatesCsv,
      });
      state.swapCsv = data.lineups_csv;
      state.updateAuditCsv = data.audit_csv;
      state.playersCsv = data.adjusted_players_csv;
      state.lineupsCsv = data.lineups_csv;
      renderLineups(data.lineups);
      $("download-swap").disabled = false;
      $("download-update-audit").disabled = false;
      updateSession();
      const changed = data.changed_counts.reduce((sum, value) => sum + value, 0);
      const locked = data.locked_counts.reduce((sum, value) => sum + value, 0);
      setNotice(notice, `${locked} slot(s) locked · ${changed} roster change(s) made.`);
      showToast("Late swap complete");
    });
  } catch (error) {
    setNotice(notice, error.message, true);
  }
});

$("download-players").addEventListener("click", () => downloadText("prepared-players.csv", state.playersCsv));
$("download-audit").addEventListener("click", () => downloadText("lineup-audit.csv", state.lineupsCsv));
$("download-wide").addEventListener("click", () => downloadText("lineups-wide.csv", state.wideCsv));
$("download-upload").addEventListener("click", () => downloadText("draftkings-upload.csv", state.uploadCsv));
$("download-swap").addEventListener("click", () => downloadText("late-swap-lineups.csv", state.swapCsv));
$("download-update-audit").addEventListener("click", () => downloadText("live-update-audit.csv", state.updateAuditCsv));

bindFileName("salary-file", "salary-name", "Choose CSV");
bindFileName("projection-file", "projection-name", "Choose CSV");
bindFileName("entry-template-file", "entry-template-name", "Choose DKEntries.csv");
bindFileName("swap-player-file", "swap-player-name", "Uses current pool by default");
bindFileName("swap-lineup-file", "swap-lineup-name", "Uses generated audit by default");
bindFileName("update-file", "update-name", "Required structured event CSV");
updateSession();

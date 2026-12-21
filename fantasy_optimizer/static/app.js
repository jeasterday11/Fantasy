"use strict";

const state = {
  playersCsv: "",
  lineupsCsv: "",
  wideCsv: "",
  uploadCsv: "",
  swapCsv: "",
  updateAuditCsv: "",
  draftBoard: null,
  draftAdvice: null,
  draftedIds: [],
  myPlayerIds: [],
  draftHistory: [],
  connectedLeagues: [],
  activeLeague: null,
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
  $("league-state").textContent = state.activeLeague
    ? state.activeLeague.name
    : "Not linked";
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
      const projection = document.createElement("span");
      projection.className = "projection";
      projection.textContent = Number(assignment.projection).toFixed(2);
      row.append(slot, name, team, projection);
      card.append(row);
    });
    container.append(card);
  });
}

function draftSettings() {
  const leagueSize = Number($("draft-league-size").value);
  const draftSlot = Number($("draft-slot").value);
  const currentPick = Number($("draft-current-pick").value);
  if (leagueSize < 4 || leagueSize > 20) throw new Error("League size must be between 4 and 20.");
  if (draftSlot < 1 || draftSlot > leagueSize) throw new Error("Your draft slot must be inside the league size.");
  if (currentPick < 1) throw new Error("Current pick must be positive.");
  return {
    scoring: $("draft-scoring").value,
    draft_type: $("draft-type").value,
    league_size: leagueSize,
    draft_slot: draftSlot,
    current_pick: currentPick,
  };
}

function draftSlotForPick(pick, leagueSize, draftType) {
  const round = Math.floor((pick - 1) / leagueSize) + 1;
  const withinRound = ((pick - 1) % leagueSize) + 1;
  return draftType === "snake" && round % 2 === 0
    ? leagueSize - withinRound + 1
    : withinRound;
}

function upcomingDraftPicks(draftSlot, leagueSize, currentPick, draftType, count = 4) {
  const picks = [];
  const finalPick = leagueSize * 25;
  for (let pick = currentPick; pick <= finalPick && picks.length < count; pick += 1) {
    if (draftSlotForPick(pick, leagueSize, draftType) === draftSlot) {
      picks.push(pick);
    }
  }
  return picks;
}

function rosterForDraftSlot(slot) {
  return state.draftHistory
    .filter((pick) => pick.ownerSlot === slot)
    .map((pick) => pick.playerId);
}

function pickNumberForSlot(round, slot, leagueSize, draftType) {
  const withinRound =
    draftType === "snake" && round % 2 === 0
      ? leagueSize - slot + 1
      : slot;
  return (round - 1) * leagueSize + withinRound;
}

function configureDraftTeamSelector() {
  const select = $("draft-team-view");
  const leagueSize = Number($("draft-league-size").value);
  const userSlot = Number($("draft-slot").value);
  const previous = Number(select.value);
  select.replaceChildren();
  for (let slot = 1; slot <= leagueSize; slot += 1) {
    const option = document.createElement("option");
    option.value = slot;
    option.textContent = slot === userSlot
      ? `Slot ${slot} · You`
      : `Slot ${slot}`;
    select.append(option);
  }
  select.value = previous >= 1 && previous <= leagueSize
    ? previous
    : userSlot;
}

function renderDraftTeamRoster() {
  const container = $("draft-team-roster");
  container.replaceChildren();
  const slot = Number($("draft-team-view").value || $("draft-slot").value);
  const userSlot = Number($("draft-slot").value);
  const heading = document.createElement("b");
  const teamName = slot === userSlot && state.activeLeague?.team_name
    ? state.activeLeague.team_name
    : `Slot ${slot}`;
  heading.textContent = `${teamName} roster`;
  container.append(heading);
  const roster = rosterForDraftSlot(slot)
    .map(playerById)
    .filter(Boolean);
  if (!roster.length) {
    const empty = document.createElement("span");
    empty.className = "empty-roster";
    empty.textContent = "No picks recorded.";
    container.append(empty);
    return;
  }
  roster.forEach((player) => {
    const chip = document.createElement("span");
    chip.className = "roster-chip";
    chip.append(
      positionBadge(player.position),
      document.createTextNode(`${player.name} · ${player.team}`)
    );
    container.append(chip);
  });
}

function renderDraftGrid() {
  if (!state.draftBoard) return;
  const grid = $("draft-grid");
  grid.replaceChildren();
  const settings = draftSettings();
  const currentRound = Math.floor(
    (settings.current_pick - 1) / settings.league_size
  ) + 1;
  const rounds = Math.min(25, Math.max(4, currentRound + 2));
  grid.style.gridTemplateColumns =
    `70px repeat(${settings.league_size}, minmax(74px, 1fr))`;
  const corner = document.createElement("div");
  corner.className = "draft-grid-cell header";
  corner.textContent = "Round";
  grid.append(corner);
  for (let slot = 1; slot <= settings.league_size; slot += 1) {
    const header = document.createElement("div");
    header.className = `draft-grid-cell header${slot === settings.draft_slot ? " user-team" : ""}`;
    header.textContent = slot === settings.draft_slot
      ? `Slot ${slot} · You`
      : `Slot ${slot}`;
    grid.append(header);
  }
  const picksByNumber = new Map(
    state.draftHistory.map((selection) => [
      Number(selection.previousPick),
      selection,
    ])
  );
  for (let round = 1; round <= rounds; round += 1) {
    const label = document.createElement("div");
    label.className = "draft-grid-cell round-label";
    label.textContent = `Round ${round}`;
    grid.append(label);
    for (let slot = 1; slot <= settings.league_size; slot += 1) {
      const pickNumber = pickNumberForSlot(
        round,
        slot,
        settings.league_size,
        settings.draft_type
      );
      const selection = picksByNumber.get(pickNumber);
      const cell = document.createElement("div");
      cell.className = [
        "draft-grid-cell",
        slot === settings.draft_slot ? "user-team" : "",
        pickNumber === settings.current_pick ? "current-pick" : "",
        selection ? "filled" : "",
      ].filter(Boolean).join(" ");
      const number = document.createElement("small");
      number.textContent = `Pick ${pickNumber}`;
      cell.append(number);
      if (selection) {
        const player = playerById(selection.playerId);
        if (player) {
          const name = document.createElement("b");
          name.textContent = player.name;
          const meta = document.createElement("span");
          meta.textContent = `${player.position} · ${player.team}`;
          cell.append(name, meta);
        }
      } else if (pickNumber === settings.current_pick) {
        const status = document.createElement("b");
        status.textContent = "On the clock";
        cell.append(status);
      }
      grid.append(cell);
    }
  }
  renderDraftTeamRoster();
}

function selectedOptionValues(select) {
  return [...select.selectedOptions].map((option) => option.value);
}

function addTradePlayerOptions(select, playerIds, selectedIds = []) {
  const selected = new Set(selectedIds);
  select.replaceChildren();
  playerIds
    .map(playerById)
    .filter(Boolean)
    .sort((left, right) => left.overall_rank - right.overall_rank)
    .forEach((player) => {
      const option = document.createElement("option");
      option.value = player.player_id;
      option.textContent = `${player.position} · ${player.name} (${player.team}) · rank ${player.overall_rank}`;
      option.selected = selected.has(player.player_id);
      select.append(option);
    });
}

function populateTradePartnerRoster() {
  const selectedReceive = selectedOptionValues($("trade-receive"));
  const partnerSlot = Number($("trade-partner").value);
  addTradePlayerOptions(
    $("trade-receive"),
    partnerSlot ? rosterForDraftSlot(partnerSlot) : [],
    selectedReceive
  );
}

function populateTradeControls() {
  const userSlot = Number($("draft-slot").value);
  const giveSelected = selectedOptionValues($("trade-give"));
  const previousPartner = $("trade-partner").value;
  addTradePlayerOptions(
    $("trade-give"),
    rosterForDraftSlot(userSlot),
    giveSelected
  );
  const partner = $("trade-partner");
  partner.replaceChildren();
  const leagueSize = Number($("draft-league-size").value);
  for (let slot = 1; slot <= leagueSize; slot += 1) {
    if (slot === userSlot || !rosterForDraftSlot(slot).length) continue;
    const option = document.createElement("option");
    option.value = slot;
    option.textContent = `Slot ${slot} · ${rosterForDraftSlot(slot).length} players`;
    partner.append(option);
  }
  partner.disabled = !partner.options.length;
  if ([...partner.options].some((option) => option.value === previousPartner)) {
    partner.value = previousPartner;
  }
  populateTradePartnerRoster();
}

function tradePayload() {
  const settings = draftSettings();
  const partnerSlot = $("trade-partner").value;
  if (!state.draftBoard) throw new Error("Load today’s player board first.");
  if (!partnerSlot) throw new Error("Record or sync a trade partner’s roster first.");
  return {
    scoring: settings.scoring,
    league_size: settings.league_size,
    league_format: $("trade-format").value,
    roster_targets: state.activeLeague?.roster_targets || {},
    my_roster_ids: rosterForDraftSlot(settings.draft_slot),
    partner_roster_ids: rosterForDraftSlot(Number(partnerSlot)),
    unavailable_player_ids: state.draftedIds,
    give_player_ids: selectedOptionValues($("trade-give")),
    receive_player_ids: selectedOptionValues($("trade-receive")),
  };
}

function impactText(value) {
  const number = Number(value);
  return `${number >= 0 ? "+" : ""}${number.toFixed(2)} pts`;
}

function renderTradeAnalysis(analysis) {
  const result = $("trade-result");
  result.classList.remove("hidden", "positive", "negative", "neutral");
  result.classList.add(analysis.verdict_tone);
  $("trade-verdict").textContent = analysis.verdict;
  $("trade-reasons").textContent = analysis.reasons.join(" · ");
  $("trade-give-value").textContent = Number(analysis.give_value).toFixed(1);
  $("trade-receive-value").textContent = Number(analysis.receive_value).toFixed(1);
  $("trade-my-impact").textContent = impactText(analysis.my_roster_change);
  $("trade-partner-impact").textContent = impactText(analysis.partner_roster_change);
  $("trade-fairness").textContent = `${Number(analysis.fairness_score).toFixed(0)}/100`;
  $("trade-realism").textContent = `${Number(analysis.realism_score).toFixed(0)}/100`;
  const risk = Number(analysis.my_risk_change);
  $("trade-risk").textContent = Math.abs(risk) < 0.05
    ? "No change"
    : `${Math.abs(risk).toFixed(2)} ${risk < 0 ? "safer" : "riskier"}`;
  $("trade-confidence").textContent = `${Number(analysis.confidence_score).toFixed(0)}/100`;
  $("trade-outlook").textContent = analysis.negotiation_outlook;
  $("trade-fairness-bar").style.width = `${Math.max(
    0,
    Math.min(100, Number(analysis.fairness_score))
  )}%`;
}

async function analyzeSelectedTrade() {
  const data = await postJson("/api/trade/analyze", tradePayload());
  renderTradeAnalysis(data);
  setNotice(
    $("trade-notice"),
    `${data.verdict} · ${data.value_edge_percent >= 0 ? "+" : ""}${Number(data.value_edge_percent).toFixed(1)}% value edge for you.`
  );
  return data;
}

function setTradeSelections(select, ids) {
  const selected = new Set(ids);
  [...select.options].forEach((option) => {
    option.selected = selected.has(option.value);
  });
}

function renderTradeSuggestions(suggestions, mode = "search") {
  const container = $("trade-suggestions");
  container.replaceChildren();
  suggestions.forEach((suggestion, index) => {
    const analysis = suggestion.analysis;
    const card = document.createElement("article");
    card.className = "trade-suggestion";
    const rank = document.createElement("span");
    rank.textContent = index === 0
      ? mode === "balance"
        ? "FAIREST"
        : suggestion.pareto_efficient ? "PARETO FIT" : "BEST FIT"
      : `#${index + 1}`;
    const give = document.createElement("div");
    const giveTitle = document.createElement("b");
    giveTitle.textContent = analysis.give.map((player) => player.name).join(" + ");
    const giveLabel = document.createElement("small");
    giveLabel.textContent = "You give";
    give.append(giveTitle, giveLabel);
    const receive = document.createElement("div");
    const receiveTitle = document.createElement("b");
    receiveTitle.textContent = analysis.receive.map((player) => player.name).join(" + ");
    const receiveLabel = document.createElement("small");
    receiveLabel.textContent = mode === "balance"
      ? `${analysis.negotiation_outlook} · fairness ${analysis.fairness_score}/100`
      : `Receive from slot ${suggestion.partner_slot} · realism ${analysis.realism_score}/100`;
    receive.append(receiveTitle, receiveLabel);
    const load = draftAction("Load proposal", "button ghost", async () => {
      $("trade-partner").value = suggestion.partner_slot;
      populateTradePartnerRoster();
      setTradeSelections(
        $("trade-give"),
        analysis.give.map((player) => player.player_id)
      );
      setTradeSelections(
        $("trade-receive"),
        analysis.receive.map((player) => player.player_id)
      );
      try {
        await analyzeSelectedTrade();
        document.querySelector("#trade-result").scrollIntoView({
          behavior: "smooth",
          block: "center",
        });
      } catch (error) {
        setNotice($("trade-notice"), error.message, true);
      }
    });
    card.append(rank, give, receive, load);
    container.append(card);
  });
  if (!suggestions.length) {
    setNotice(
      $("trade-notice"),
      mode === "balance"
        ? "This trade is already near the fair range, or no small roster change makes it meaningfully fairer."
        : "No mutually plausible trades were found with the recorded rosters. Add more picks or inspect a proposal manually."
    );
  }
}

async function balanceSelectedTrade() {
  const payload = tradePayload();
  if (!payload.give_player_ids.length || !payload.receive_player_ids.length) {
    throw new Error("Select at least one player on each side first.");
  }
  const data = await postJson("/api/trade/balance", {
    ...payload,
    limit: 5,
  });
  const partnerSlot = $("trade-partner").value;
  const counters = data.counteroffers.map((counter) => ({
    ...counter,
    partner_slot: partnerSlot,
  }));
  renderTradeSuggestions(counters, "balance");
  if (counters.length) {
    setNotice(
      $("trade-notice"),
      `${counters.length} counteroffer(s) found. FAIREST changes the fewest pieces while improving balance.`
    );
  }
}

async function findRealisticTrades() {
  const settings = draftSettings();
  if (!state.draftBoard) throw new Error("Load today’s player board first.");
  const opponents = {};
  for (let slot = 1; slot <= settings.league_size; slot += 1) {
    if (slot === settings.draft_slot) continue;
    const roster = rosterForDraftSlot(slot);
    if (roster.length) opponents[String(slot)] = roster;
  }
  if (!Object.keys(opponents).length) {
    throw new Error("Record or sync at least one opponent roster first.");
  }
  const data = await postJson("/api/trade/suggest", {
    scoring: settings.scoring,
    league_size: settings.league_size,
    league_format: $("trade-format").value,
    roster_targets: state.activeLeague?.roster_targets || {},
    my_roster_ids: rosterForDraftSlot(settings.draft_slot),
    opponent_rosters: opponents,
    limit: 10,
  });
  renderTradeSuggestions(data.suggestions);
  if (data.suggestions.length) {
    setNotice(
      $("trade-notice"),
      `${data.suggestions.length} realistic proposal(s) found and ranked by mutual roster fit.`
    );
  }
}

function playerById(playerId) {
  return state.draftBoard?.players.find((player) => player.player_id === playerId);
}

function availableDraftPlayers() {
  const drafted = new Set(state.draftedIds);
  return state.draftBoard ? state.draftBoard.players.filter((player) => !drafted.has(player.player_id)) : [];
}

function positionBadge(position) {
  const badge = document.createElement("span");
  badge.className = `position-badge pos-${position.replace("/", "")}`;
  badge.textContent = position;
  return badge;
}

function draftAction(label, className, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = label;
  button.addEventListener("click", handler);
  return button;
}

function renderDraftRoster() {
  const container = $("draft-roster");
  container.replaceChildren();
  if (!state.myPlayerIds.length) {
    const empty = document.createElement("span");
    empty.className = "empty-roster";
    empty.textContent = "No picks recorded yet.";
    container.append(empty);
    return;
  }
  state.myPlayerIds.forEach((playerId) => {
    const player = playerById(playerId);
    if (!player) return;
    const chip = document.createElement("span");
    chip.className = "roster-chip";
    chip.append(positionBadge(player.position), document.createTextNode(`${player.name} · ${player.team}`));
    container.append(chip);
  });
}

function renderDraftHistory() {
  const container = $("draft-pick-history");
  container.replaceChildren();
  if (!state.draftHistory.length) {
    const empty = document.createElement("span");
    empty.className = "empty-roster";
    empty.textContent = "No selections yet.";
    container.append(empty);
    return;
  }
  state.draftHistory.slice(-14).reverse().forEach((selection) => {
    const player = playerById(selection.playerId);
    if (!player) return;
    const chip = document.createElement("span");
    chip.className = `pick-chip${selection.mine ? " mine" : ""}`;
    chip.textContent = `${selection.previousPick}. S${selection.ownerSlot} · ${player.name}`;
    container.append(chip);
  });
}

function renderDraftBoard() {
  const body = $("draft-board-body");
  body.replaceChildren();
  const search = $("draft-search").value.trim().toLowerCase();
  const position = $("draft-position").value;
  const available = availableDraftPlayers();
  const filtered = available.filter((player) => {
    const matchesPosition = !position || player.position === position;
    const haystack = `${player.name} ${player.team}`.toLowerCase();
    return matchesPosition && (!search || haystack.includes(search));
  });
  $("draft-player-count").textContent = `${filtered.length} of ${available.length} available`;
  filtered.forEach((player) => {
    const row = document.createElement("tr");
    const rank = document.createElement("td");
    rank.textContent = player.overall_rank;
    const identity = document.createElement("td");
    const name = document.createElement("b");
    name.textContent = player.name;
    const meta = document.createElement("small");
    meta.textContent = `${player.team} · tier ${player.tier}${player.injury_status ? ` · ${player.injury_status}` : ""}`;
    identity.append(name, meta);
    const positionCell = document.createElement("td");
    positionCell.append(positionBadge(player.position));
    const projection = document.createElement("td");
    projection.textContent = Number(player.projected_points).toFixed(1);
    const value = document.createElement("td");
    value.textContent = Number(player.value_over_replacement).toFixed(1);
    const actions = document.createElement("td");
    actions.className = "board-actions";
    actions.append(
      draftAction("Mine", "mini-action mine", () => recordDraftPick(player.player_id, true)),
      draftAction("Taken", "mini-action", () => recordDraftPick(player.player_id, false))
    );
    row.append(rank, identity, positionCell, projection, value, actions);
    body.append(row);
  });
  if (!filtered.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 6;
    cell.className = "empty-board";
    cell.textContent = "No available players match this filter.";
    row.append(cell);
    body.append(row);
  }
}

function renderDraftRecommendations() {
  const container = $("draft-recommendations");
  container.replaceChildren();
  const recommendations = state.draftAdvice?.recommendations || [];
  const userSlot = Number($("draft-slot").value);
  const onClock = state.draftAdvice?.on_clock_slot;
  const isMyTurn = onClock === userSlot;
  recommendations.forEach((player, index) => {
    const card = document.createElement("article");
    card.className = `recommendation-card${index === 0 ? " best-pick" : ""}`;
    const rank = document.createElement("span");
    rank.className = "recommendation-rank";
    rank.textContent = `#${index + 1}`;
    const identity = document.createElement("div");
    identity.className = "recommendation-identity";
    const title = document.createElement("div");
    const name = document.createElement("b");
    name.textContent = player.name;
    const meta = document.createElement("span");
    meta.textContent = `${player.team} · ${player.position}${player.position_rank} · tier ${player.tier} · ${player.decision_label}`;
    title.append(name, meta);
    const reasons = document.createElement("small");
    reasons.textContent = player.reasons.join(" · ");
    identity.append(title, reasons);
    const numbers = document.createElement("div");
    numbers.className = "recommendation-numbers";
    const projected = document.createElement("span");
    projected.innerHTML = `<b>${Number(player.projected_points).toFixed(1)}</b><small>projected</small>`;
    const marginal = document.createElement("span");
    marginal.innerHTML = `<b>${Number(player.marginal_roster_value).toFixed(1)}</b><small>roster gain</small>`;
    const survival = document.createElement("span");
    survival.innerHTML = `<b>${Math.round(Number(player.availability_next_pick) * 100)}%</b><small>survives</small>`;
    const waitCost = document.createElement("span");
    waitCost.innerHTML = `<b>${Number(player.wait_cost).toFixed(1)}</b><small>wait cost</small>`;
    numbers.append(projected, marginal, survival, waitCost);
    const actions = document.createElement("div");
    actions.className = "recommendation-actions";
    actions.append(
      draftAction(
        isMyTurn ? "Draft to my team" : `Pick for slot ${onClock}`,
        "button primary",
        () => recordDraftPick(player.player_id, isMyTurn)
      ),
      draftAction("Mark taken", "button ghost", () => recordDraftPick(player.player_id, false))
    );
    card.append(rank, identity, numbers, actions);
    container.append(card);
  });
}

function renderDraftSummary() {
  const advice = state.draftAdvice;
  if (!advice) return;
  $("draft-round").textContent = advice.current_round;
  $("draft-on-clock").textContent = `Slot ${advice.on_clock_slot}`;
  $("draft-next-picks").textContent = advice.your_upcoming_picks.length
    ? advice.your_upcoming_picks.join(" · ")
    : "Draft complete";
  const isMyTurn = advice.on_clock_slot === Number($("draft-slot").value);
  $("draft-pick-context").textContent = isMyTurn
    ? `You’re on the clock at pick ${advice.current_pick}`
    : `Best options while slot ${advice.on_clock_slot} picks`;
}

async function recommendDraftPicks() {
  if (!state.draftBoard) return;
  const settings = draftSettings();
  const onClock = draftSlotForPick(
    settings.current_pick,
    settings.league_size,
    settings.draft_type
  );
  const leagueRosters = {};
  for (let slot = 1; slot <= settings.league_size; slot += 1) {
    leagueRosters[String(slot)] = rosterForDraftSlot(slot);
  }
  state.draftAdvice = await postJson("/api/draft/recommend", {
    ...settings,
    draft_slot: onClock,
    drafted_player_ids: state.draftedIds,
    my_player_ids: rosterForDraftSlot(onClock),
    league_rosters: leagueRosters,
    roster_targets: state.activeLeague?.roster_targets || {},
    recommendation_count: 10,
  });
  state.draftAdvice.your_upcoming_picks = upcomingDraftPicks(
    settings.draft_slot,
    settings.league_size,
    settings.current_pick,
    settings.draft_type
  );
  renderDraftSummary();
  renderDraftRoster();
  renderDraftHistory();
  renderDraftGrid();
  populateTradeControls();
  renderDraftRecommendations();
  renderDraftBoard();
  $("draft-undo-button").disabled = !state.draftHistory.length;
  $("draft-reset-button").disabled = !state.draftedIds.length;
  $("draft-auto-button").disabled = !state.draftAdvice.recommendations.length;
  $("draft-sim-button").disabled =
    state.draftAdvice.on_clock_slot === Number($("draft-slot").value);
}

async function recordDraftPick(playerId, mine) {
  if (state.draftedIds.includes(playerId)) return false;
  const settings = draftSettings();
  const previousPick = Number($("draft-current-pick").value);
  const ownerSlot = mine
    ? settings.draft_slot
    : draftSlotForPick(previousPick, settings.league_size, settings.draft_type);
  state.draftedIds.push(playerId);
  if (mine) state.myPlayerIds.push(playerId);
  state.draftHistory.push({ playerId, mine, previousPick, ownerSlot });
  $("draft-current-pick").value = previousPick + 1;
  try {
    await recommendDraftPicks();
    return true;
  } catch (error) {
    state.draftedIds = state.draftedIds.filter((id) => id !== playerId);
    if (mine) state.myPlayerIds = state.myPlayerIds.filter((id) => id !== playerId);
    state.draftHistory.pop();
    $("draft-current-pick").value = previousPick;
    setNotice($("draft-notice"), error.message, true);
    return false;
  }
}

function setDraftAutomationBusy(button, busy) {
  $("draft-workspace").classList.toggle("automation-busy", busy);
  if (busy) {
    ["draft-sync-button", "draft-auto-button", "draft-sim-button", "draft-undo-button", "draft-reset-button"].forEach((id) => {
      $(id).disabled = true;
    });
  } else {
    $("draft-sync-button").disabled =
      !state.draftBoard || !state.activeLeague?.draft_picks?.length;
    $("draft-auto-button").disabled =
      !state.draftAdvice?.recommendations?.length;
    $("draft-sim-button").disabled =
      !state.draftAdvice
      || state.draftAdvice.on_clock_slot === Number($("draft-slot").value);
    $("draft-undo-button").disabled = !state.draftHistory.length;
    $("draft-reset-button").disabled = !state.draftedIds.length;
  }
  button.classList.toggle("loading", busy);
}

async function autoPickBest() {
  const selection = state.draftAdvice?.recommendations?.[0];
  if (!selection) throw new Error("No available player can be auto-picked.");
  const mine =
    state.draftAdvice.on_clock_slot === Number($("draft-slot").value);
  const picked = await recordDraftPick(selection.player_id, mine);
  if (!picked) throw new Error("The best available player could not be selected.");
  showToast(
    `${selection.name} auto-picked for slot ${state.draftHistory[state.draftHistory.length - 1].ownerSlot}`
  );
}

async function simulateToMyPick() {
  const settings = draftSettings();
  let simulated = 0;
  const safetyLimit = settings.league_size * 2 + 2;
  while (
    state.draftAdvice?.on_clock_slot !== settings.draft_slot
    && simulated < safetyLimit
  ) {
    const selection = state.draftAdvice?.recommendations?.[0];
    if (!selection) throw new Error("The simulator ran out of available players.");
    const picked = await recordDraftPick(selection.player_id, false);
    if (!picked) throw new Error("The simulated pick could not be recorded.");
    simulated += 1;
  }
  if (state.draftAdvice?.on_clock_slot !== settings.draft_slot) {
    throw new Error("Could not reach your next draft turn.");
  }
  showToast(
    simulated
      ? `${simulated} opponent pick(s) simulated—your turn`
      : "You’re already on the clock"
  );
}

async function loadDraftBoard(forceRefresh = false) {
  const settings = draftSettings();
  const previous = state.draftBoard;
  if (previous && (previous.scoring !== settings.scoring || previous.league_size !== settings.league_size)) {
    state.draftedIds = [];
    state.myPlayerIds = [];
    state.draftHistory = [];
  }
  const data = await postJson("/api/draft/refresh", {
    scoring: settings.scoring,
    league_size: settings.league_size,
    force_refresh: forceRefresh,
  });
  state.draftBoard = data;
  configureDraftTeamSelector();
  const asOf = new Date(data.as_of);
  $("draft-as-of").textContent = Number.isNaN(asOf.getTime())
    ? data.as_of
    : asOf.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  $("draft-summary").classList.remove("hidden");
  $("draft-grid-wrap").classList.remove("hidden");
  $("draft-roster-wrap").classList.remove("hidden");
  $("draft-workspace").classList.remove("hidden");
  $("draft-model-note").classList.remove("hidden");
  $("draft-refresh-button").disabled = false;
  $("draft-sync-button").disabled = !state.activeLeague?.draft_picks?.length;
  setNotice(
    $("draft-notice"),
    `${data.players.length.toLocaleString()} current NFL players loaded · production through ${data.latest_stat_season}.`
  );
  await recommendDraftPicks();
}

function invalidateDraftBoard() {
  if (!state.draftBoard) return;
  state.draftBoard = null;
  state.draftAdvice = null;
  state.draftedIds = [];
  state.myPlayerIds = [];
  state.draftHistory = [];
  $("draft-summary").classList.add("hidden");
  $("draft-grid-wrap").classList.add("hidden");
  $("draft-roster-wrap").classList.add("hidden");
  $("draft-workspace").classList.add("hidden");
  $("draft-model-note").classList.add("hidden");
  $("draft-refresh-button").disabled = true;
  $("draft-sync-button").disabled = true;
  $("draft-auto-button").disabled = true;
  $("draft-sim-button").disabled = true;
  $("draft-undo-button").disabled = true;
  $("draft-reset-button").disabled = true;
  $("trade-partner").replaceChildren();
  $("trade-partner").disabled = true;
  $("trade-give").replaceChildren();
  $("trade-receive").replaceChildren();
  $("trade-result").classList.add("hidden");
  $("trade-suggestions").replaceChildren();
  setNotice($("draft-notice"), "Format changed. Load the board again to recalculate every player.");
}

function providerConnectionPayload() {
  const provider = $("league-provider").value;
  if (provider === "sleeper") {
    return {
      provider,
      username: $("sleeper-username").value,
      season: $("sleeper-season").value,
    };
  }
  if (provider === "espn") {
    return {
      provider,
      league_id: $("espn-league-id").value,
      season: $("espn-season").value,
      team_id: $("espn-team-id").value,
      espn_s2: $("espn-s2").value,
      swid: $("espn-swid").value,
    };
  }
  return {
    provider,
    access_token: $("yahoo-access-token").value,
    season: $("yahoo-season").value,
  };
}

function renderProviderFields() {
  const provider = $("league-provider").value;
  ["sleeper", "espn", "yahoo"].forEach((name) => {
    $(`${name}-fields`).classList.toggle("hidden", name !== provider);
  });
  const labels = {
    sleeper: "Find my Sleeper leagues",
    espn: "Connect ESPN league",
    yahoo: "Find my Yahoo leagues",
  };
  $("league-connect-button").textContent = labels[provider];
}

function leagueKey(league) {
  return `${league.provider}:${league.league_id}:${league.season}`;
}

function selectedLeagueProfile() {
  const key = $("connected-league").value;
  return state.connectedLeagues.find((league) => leagueKey(league) === key);
}

function renderConnectedLeagues(selectedKey = "") {
  const select = $("connected-league");
  select.replaceChildren();
  state.connectedLeagues.forEach((league) => {
    const option = document.createElement("option");
    option.value = leagueKey(league);
    option.textContent = `${league.provider.toUpperCase()} · ${league.name} (${league.season})`;
    select.append(option);
  });
  select.disabled = !state.connectedLeagues.length;
  $("league-apply-button").disabled = !state.connectedLeagues.length;
  if (selectedKey) select.value = selectedKey;
}

function scoringLabel(scoring) {
  return scoring === "ppr"
    ? "Full PPR"
    : scoring === "half_ppr"
      ? "Half PPR"
      : "Standard";
}

function renderLeagueProfile(league) {
  $("profile-provider").textContent = `${league.provider.toUpperCase()} · ${league.season}`;
  $("profile-teams").textContent = `${league.league_size} teams`;
  $("profile-scoring").textContent = `${scoringLabel(league.scoring)} · ${Number(league.reception_points).toFixed(2)} per catch`;
  const pickCount = league.draft_picks?.length || 0;
  $("profile-draft").textContent = `${league.draft_type_label}${league.draft_slot ? ` · slot ${league.draft_slot}` : ""}${pickCount ? ` · ${pickCount} picks` : ""}`;
  $("profile-roster").textContent = league.roster_positions.length
    ? league.roster_positions.join(" · ")
    : "Roster positions unavailable";
  $("league-profile").classList.remove("hidden");
}

function applySelectedLeague() {
  const league = selectedLeagueProfile();
  if (!league) throw new Error("Select a connected league first.");
  if (league.league_size < 4 || league.league_size > 20) {
    throw new Error("This draft assistant currently supports leagues with 4–20 teams.");
  }
  invalidateDraftBoard();
  state.activeLeague = league;
  $("draft-scoring").value = league.scoring;
  $("draft-type").value = league.draft_type;
  $("draft-league-size").value = league.league_size;
  $("draft-slot").max = league.league_size;
  $("draft-slot").value = league.draft_slot || 1;
  $("draft-current-pick").max = league.league_size * 25;
  $("draft-current-pick").value = 1;
  $("draft-sync-button").disabled = true;
  renderLeagueProfile(league);
  updateSession();
  const details = [
    `${league.name} applied to Draft Room`,
    `${league.league_size} teams`,
    scoringLabel(league.scoring),
    league.draft_type_label,
  ];
  if (!league.draft_slot) details.push("draft slot was unavailable; set it manually");
  if (league.warnings?.length) details.push(...league.warnings);
  setNotice($("league-notice"), details.join(" · "));
}

function providerPlayerId(player, provider) {
  if (provider === "sleeper") return String(player.player_id || "");
  if (provider === "espn") return String(player.espn_id || "");
  if (provider === "yahoo") return String(player.yahoo_id || "");
  return "";
}

async function syncConnectedDraft() {
  if (!state.draftBoard) throw new Error("Load today’s NFL board first.");
  const league = state.activeLeague;
  if (!league?.draft_picks?.length) {
    throw new Error("The selected league has no published draft picks yet.");
  }
  const byProviderId = new Map(
    state.draftBoard.players
      .map((player) => [providerPlayerId(player, league.provider), player])
      .filter(([providerId]) => providerId)
  );
  state.draftedIds = [];
  state.myPlayerIds = [];
  state.draftHistory = [];
  let unmatched = 0;
  let latestPick = 0;
  [...league.draft_picks]
    .sort((left, right) => left.pick_no - right.pick_no)
    .forEach((pick) => {
      const player = byProviderId.get(String(pick.provider_player_id));
      if (!player || state.draftedIds.includes(player.player_id)) {
        unmatched += 1;
        return;
      }
      const pickNumber = Number(pick.pick_no);
      const ownerSlot = Number(pick.draft_slot) || draftSlotForPick(
        pickNumber,
        Number($("draft-league-size").value),
        $("draft-type").value
      );
      state.draftedIds.push(player.player_id);
      if (pick.is_mine) state.myPlayerIds.push(player.player_id);
      state.draftHistory.push({
        playerId: player.player_id,
        mine: Boolean(pick.is_mine),
        previousPick: pickNumber,
        ownerSlot,
      });
      latestPick = Math.max(latestPick, pickNumber);
    });
  $("draft-current-pick").value = latestPick + 1;
  await recommendDraftPicks();
  const matched = state.draftHistory.length;
  setNotice(
    $("draft-notice"),
    `${matched} league draft pick(s) synced${unmatched ? ` · ${unmatched} provider ID(s) could not be mapped` : ""}.`
  );
  showToast("League draft state synchronized");
}

$("sport").addEventListener("change", updateSession);

$("prepare-button").addEventListener("click", async () => {
  const button = $("prepare-button");
  const resultBox = $("validation-result");
  try {
    await withLoading(button, async () => {
      const playerPoolCsv = await readFile($("player-pool-file"));
      const projectionsCsv = await readFile($("projection-file"));
      const data = await postJson("/api/prepare", {
        sport: $("sport").value,
        player_pool_csv: playerPoolCsv,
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

$("league-provider").addEventListener("change", renderProviderFields);

$("league-connect-button").addEventListener("click", async () => {
  const button = $("league-connect-button");
  try {
    await withLoading(button, async () => {
      const data = await postJson("/api/leagues/connect", providerConnectionPayload());
      data.leagues.forEach((league) => {
        const key = leagueKey(league);
        state.connectedLeagues = state.connectedLeagues.filter(
          (existing) => leagueKey(existing) !== key
        );
        state.connectedLeagues.push(league);
      });
      const selectedKey = leagueKey(data.leagues[0]);
      renderConnectedLeagues(selectedKey);
      applySelectedLeague();
      showToast(`${data.leagues.length} ${data.provider} league(s) connected`);
    });
  } catch (error) {
    setNotice($("league-notice"), error.message, true);
  } finally {
    $("espn-s2").value = "";
    $("espn-swid").value = "";
    $("yahoo-access-token").value = "";
  }
});

$("connected-league").addEventListener("change", () => {
  try {
    applySelectedLeague();
  } catch (error) {
    setNotice($("league-notice"), error.message, true);
  }
});

$("league-apply-button").addEventListener("click", () => {
  try {
    applySelectedLeague();
    showToast("League settings applied");
  } catch (error) {
    setNotice($("league-notice"), error.message, true);
  }
});

$("trade-partner").addEventListener("change", populateTradePartnerRoster);

$("trade-analyze-button").addEventListener("click", async () => {
  const button = $("trade-analyze-button");
  try {
    await withLoading(button, analyzeSelectedTrade);
  } catch (error) {
    setNotice($("trade-notice"), error.message, true);
  }
});

$("trade-balance-button").addEventListener("click", async () => {
  const button = $("trade-balance-button");
  try {
    await withLoading(button, balanceSelectedTrade);
  } catch (error) {
    setNotice($("trade-notice"), error.message, true);
  }
});

$("trade-suggest-button").addEventListener("click", async () => {
  const button = $("trade-suggest-button");
  try {
    await withLoading(button, findRealisticTrades);
  } catch (error) {
    setNotice($("trade-notice"), error.message, true);
  }
});

$("draft-load-button").addEventListener("click", async () => {
  const button = $("draft-load-button");
  try {
    await withLoading(button, () => loadDraftBoard(false));
    showToast("Current draft board loaded");
  } catch (error) {
    setNotice($("draft-notice"), error.message, true);
  }
});

$("draft-refresh-button").addEventListener("click", async () => {
  const button = $("draft-refresh-button");
  try {
    await withLoading(button, () => loadDraftBoard(true));
    showToast("Draft data refreshed");
  } catch (error) {
    setNotice($("draft-notice"), error.message, true);
  }
});

$("draft-sync-button").addEventListener("click", async () => {
  const button = $("draft-sync-button");
  try {
    await withLoading(button, syncConnectedDraft);
  } catch (error) {
    setNotice($("draft-notice"), error.message, true);
  }
});

$("draft-auto-button").addEventListener("click", async () => {
  const button = $("draft-auto-button");
  setDraftAutomationBusy(button, true);
  try {
    await autoPickBest();
  } catch (error) {
    setNotice($("draft-notice"), error.message, true);
  } finally {
    setDraftAutomationBusy(button, false);
  }
});

$("draft-sim-button").addEventListener("click", async () => {
  const button = $("draft-sim-button");
  setDraftAutomationBusy(button, true);
  try {
    await simulateToMyPick();
  } catch (error) {
    setNotice($("draft-notice"), error.message, true);
  } finally {
    setDraftAutomationBusy(button, false);
  }
});

$("draft-undo-button").addEventListener("click", async () => {
  const last = state.draftHistory.pop();
  if (!last) return;
  state.draftedIds = state.draftedIds.filter((id) => id !== last.playerId);
  if (last.mine) state.myPlayerIds = state.myPlayerIds.filter((id) => id !== last.playerId);
  $("draft-current-pick").value = last.previousPick;
  try {
    await recommendDraftPicks();
  } catch (error) {
    setNotice($("draft-notice"), error.message, true);
  }
});

$("draft-reset-button").addEventListener("click", async () => {
  state.draftedIds = [];
  state.myPlayerIds = [];
  state.draftHistory = [];
  $("draft-current-pick").value = 1;
  try {
    await recommendDraftPicks();
  } catch (error) {
    setNotice($("draft-notice"), error.message, true);
  }
});

$("draft-search").addEventListener("input", renderDraftBoard);
$("draft-position").addEventListener("change", renderDraftBoard);
$("draft-type").addEventListener("change", () => recommendDraftPicks().catch((error) => setNotice($("draft-notice"), error.message, true)));
$("draft-slot").addEventListener("change", () => {
  configureDraftTeamSelector();
  recommendDraftPicks().catch((error) => setNotice($("draft-notice"), error.message, true));
});
$("draft-current-pick").addEventListener("change", () => recommendDraftPicks().catch((error) => setNotice($("draft-notice"), error.message, true)));
$("draft-team-view").addEventListener("change", renderDraftTeamRoster);
$("draft-scoring").addEventListener("change", invalidateDraftBoard);
$("draft-league-size").addEventListener("change", () => {
  $("draft-slot").max = $("draft-league-size").value;
  $("draft-current-pick").max = Number($("draft-league-size").value) * 25;
  invalidateDraftBoard();
});

bindFileName("player-pool-file", "player-pool-name", "Choose CSV");
bindFileName("projection-file", "projection-name", "Choose CSV");
bindFileName("entry-template-file", "entry-template-name", "Choose DKEntries.csv");
bindFileName("swap-player-file", "swap-player-name", "Uses current pool by default");
bindFileName("swap-lineup-file", "swap-lineup-name", "Uses generated audit by default");
bindFileName("update-file", "update-name", "Required structured event CSV");
renderProviderFields();
updateSession();

# Local Dashboard Test

Run the automated verification first:

```bash
./scripts/test-local.sh
```

Expected final line:

```text
PASS: Local code, APIs, automated tests, and available smoke checks are ready.
```

The script checks Python and dependencies, imports the installed package,
verifies the draft/league/trade API routes, runs the complete test suite,
checks dashboard JavaScript when Node.js is installed, and checks the live
page when `fantasy-gui` is already running. It does not modify league data or
submit transactions.

Start the application and leave its Terminal window open:

```bash
fantasy-gui
```

Open <http://127.0.0.1:8765>. Complete the sections in order so later
sections can reuse the browser session data.

## 1. Prepare slate

Use:

- Sport: **NFL Classic**
- Player pool: `examples/nfl_players.csv`
- Projection feed: `examples/projection_feed.csv`
- Allow missing projections: **off**

Click **Validate & prepare**.

Expected:

- “Slate is feasible.”
- `22/22 players matched`
- `4 teams`
- `3 scenarios`
- Session player pool changes to **Ready**

Click **Download player pool** and confirm `prepared-players.csv` downloads.

## 2. Build lineups

The prepared pool is already selected. Use:

- Strategy: **Projection**
- Lineups: **2**
- Maximum overlap: **7**
- Max player exposure: **1**
- NFL QB stack: **1** under Strategy controls

Click **Generate lineups**.

Expected:

- Two lineup cards
- Lineup 1 projection: `176.00`
- Lineup 2 projection: `173.50`
- Session lineups changes to **Ready**

Click **Download audit CSV** and **Download wide CSV**. Confirm both files
download.

### Test every optimization strategy

Set Lineups to **1** and test each strategy:

| Strategy | Expected projection | Expected floor |
| --- | ---: | ---: |
| Projection | 176.00 | 116.00 |
| Tournament · covariance | 174.00 | 114.00 |
| Robust · scenario floor | 174.00 | 122.00 |
| Cash · scenario floor | 174.00 | 122.00 |

For Tournament, leave covariance weight at `0.05`. For Robust and Cash, leave
robust mean weight at `0.05`. The tournament result should display a positive
covariance value.

After these checks, rebuild **2 Projection lineups** using the original
settings so Export and Late Swap have two lineups available.

The normal dashboard workflow has no cost or cap assumption. The minimum
player-pool columns are `id`, `name`, `position`, `team`, `opponent`, and
`projection`.

## 3. Export entries

Upload `examples/dk_entries_template.csv`, then click **Create upload CSV**.

Expected:

- “Upload CSV is ready.”
- **Download upload** becomes available
- The downloaded `draftkings-upload.csv` has two entry rows
- Entry IDs `1001` and `1002` remain unchanged
- Every roster slot is filled

## 4. Late swap

Leave Player pool and Existing lineups empty so the dashboard reuses the
current session. Upload:

- Live updates: `examples/dashboard_live_updates.csv`

Use Projection strategy with NFL QB stack `1`, then click **Run late swap**.

Expected:

- `2 slot(s) locked`
- At least one roster change
- `buf_qb` remains at QB in both lineups
- `phi_rb` no longer appears
- **Download swapped lineups** and **Download update audit** become available

The update audit should show `buf_qb` as locked, `phi_rb` as out, and
`mia_wr2` with reduced projection and ownership.

## 5. Connected leagues

### Sleeper

1. Select **Sleeper**.
2. Enter your Sleeper username and `2026`.
3. Click **Find my Sleeper leagues**.
4. Switch leagues with the Connected league selector.

Expected: league name, team count, reception scoring, draft style, draft slot
when published, and roster positions appear. Draft Room inputs update whenever
the selector changes. A prior-season league that has not been renewed should
also appear; renewed leagues should appear only once under their latest season.

### ESPN Fantasy

Enter every numeric league ID from your ESPN league URLs, separated by commas,
and the latest season. A public league may work without cookies. For a private
league, `espn_s2` and `SWID` are sensitive browser-session cookies—treat them
like passwords. They are cleared immediately after the request. Team ID is
optional but helps identify your draft position. Any ID unavailable in the
latest season is retried against the prior season.

### Yahoo Fantasy Sports

Yahoo requires an OAuth token from an approved Fantasy Sports API application.
Paste the short-lived bearer token, select the latest season, connect, and
confirm current plus unrenewed prior NFL leagues appear in the selector.
Renewed predecessors should be removed. The token is cleared immediately.

Provider credentials should never appear in the league profile or browser
storage. Imported profiles are read-only and last only for this browser session.

## 6. Draft room

Use:

- Scoring: **Half PPR**
- Draft type: **Snake**
- League teams: **12**
- Your draft slot: **3**
- Current overall pick: **1**

Click **Load today’s NFL board**. The first load needs internet access and can
take several seconds.

If the connected profile reports existing picks, click **Sync league draft**.

Expected:

- Drafted players disappear from the available table.
- Your provider roster appears under Your roster.
- Recent picks preserve provider pick numbers and draft slots.
- Current overall pick advances to one after the latest imported selection.

Reconnect the provider before syncing again to retrieve newer picks. Sleeper
can update live; Yahoo depends on its draft-results endpoint; ESPN may not
publish `mDraftDetail` picks until the draft has completed.

Expected:

- A current-player count and latest completed statistical season
- Your next picks: `3 · 22 · 27 · 46`
- Searchable recommendations and a complete available-player table
- A league grid with slot 3 highlighted as your column
- An Inspect team selector that shows every slot's recorded roster
- Each recommendation shows roster gain, estimated next-pick survival, wait
  cost, and a TAKE NOW / CAN WAIT / ROSTER FIT / BEST VALUE signal
- Recommendation reasons identify elevated positional demand and tier cliffs
  when they materially affect the pick

Test the interactions:

1. Search for a known player and filter to their position.
2. Click **Sim to my pick**. Slots 1 and 2 should make roster-aware automatic
   selections, Recent picks should show both, and the draft should stop at
   overall pick `3` with your slot on the clock. The first-round grid cells
   should contain those two players.
3. Click **Auto-pick best**. The top recommendation should be added to Your
   roster and the current pick should advance to `4`.
4. Click **Sim to my pick** again. Opponent teams should select automatically
   until the snake returns to your slot at pick `22`.
   Switch **Inspect team** among several slots and confirm each roster matches
   its pick-grid column.
5. Click **Taken** on any available player. The player should disappear and
   be assigned to the slot currently on the clock.
6. Click **Draft to my team** on a recommendation when your slot is on the
   clock. The player should appear under Your roster and recommendations
   should recalculate.
7. Click **Undo last pick**. The player and prior pick number should return.
8. Change Current overall pick to `22`. It should show that slot 3 is on the
   clock in round 2.
9. Click **Reset draft**. Drafted players, recent picks, and your roster should
   clear.
10. Click **Force data refresh**. The board timestamp should update after the
    source requests finish.

Changing scoring or league size intentionally clears the loaded board. Click
**Load today’s NFL board** again to recalculate replacement values for the new
format.

## 7. Trade analyzer

Record picks manually, simulate a draft, or use **Sync league draft** so your
team and at least one opponent have players. Then:

1. Select Redraft or Dynasty / keeper.
2. Choose a populated partner slot.
3. Select one or more players under You give and You receive.
4. Click **Analyze proposed trade**.

Expected:

- A fair, underpay, or overpay verdict from your perspective.
- Separate model values for each side.
- Projected starting-roster impact for both managers.
- Fairness, realism, data confidence, risk change, and a plain-language
  negotiation outlook.
- Two-for-one proposals include a consolidation premium.
- Uneven proposals name any modeled waiver addition or required roster cut;
  players recorded on any league team must never appear as waiver additions.

For an obvious underpay or overpay, click **Balance this trade**. Expected: up
to five counteroffers that add or remove the fewest pieces while improving the
fairness gap. Click **Load proposal** and confirm the revised players and
metrics appear in the analyzer.

Click **Find best realistic trades**. Expected: up to ten proposals drawn from
all populated opponents, filtered so neither team takes a severe projected
roster loss. The best nondominated result is labeled **PARETO FIT**. Click
**Load proposal** to place one into the manual analyzer.

Switch to Dynasty / keeper and confirm younger RB/WR assets generally gain
relative value while older assets decline.

## Expected validation errors

These checks verify that bad input is rejected safely:

- Prepare without files: required CSV error
- Optimize before preparing a player pool: player-pool error
- Export before generating lineups: generate-lineups error
- Late swap without update data: required updates error
- Draft slot greater than league size: draft-slot validation error

No dashboard action submits a contest entry or draft pick to an external
platform.

The bundled names reflect active rosters checked on July 4, 2026. Their
projections, ownership, scenarios, and results are synthetic testing
values rather than current betting or fantasy-market estimates.

"""Zero-dependency localhost GUI for the fantasy optimizer."""

import argparse
import json
import mimetypes
import tempfile
import threading
import webbrowser
from dataclasses import asdict
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, Mapping, Optional, Sequence

from .draft import (
    DraftBoard,
    advice_to_dict,
    board_to_dict,
    build_draft_board,
    fetch_current_draft_data,
    recommend_draft_picks,
)
from .io import (
    covariance_from_scenarios,
    load_covariance,
    load_players,
    write_lineups,
    write_wide_lineups,
)
from .live import (
    apply_player_updates,
    late_swap_lineups,
    load_lineup_assignments,
    load_player_updates,
    write_adjusted_players,
    write_live_audit,
)
from .league_sync import (
    connect_espn,
    connect_sleeper,
    connect_yahoo,
    profile_to_dict,
)
from .models import OptimizationConfig
from .optimizer import OptimizationError, optimize_lineups
from .rules import get_ruleset
from .slate import (
    prepare_player_pool,
    write_draftkings_upload,
    write_prepared_players,
)
from .trade import (
    analysis_to_dict,
    analyze_trade,
    balance_trade,
    suggest_trades,
)


STATIC_DIR = Path(__file__).with_name("static")
MAX_REQUEST_BYTES = 50 * 1024 * 1024
_DRAFT_BOARDS: Dict[tuple, DraftBoard] = {}
_DRAFT_LOCK = threading.RLock()


def _required_text(payload: Mapping, key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is required")
    return value


def _integer(payload: Mapping, key: str, default: int) -> int:
    value = payload.get(key, default)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be an integer") from exc


def _number(payload: Mapping, key: str, default: float) -> float:
    value = payload.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a number") from exc


def _boolean(payload: Mapping, key: str, default: bool = False) -> bool:
    value = payload.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _write_text(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def _config_from_payload(payload: Mapping, *, lineup_count: int) -> OptimizationConfig:
    max_overlap = payload.get("max_overlap")
    if max_overlap in ("", None):
        max_overlap = None
    else:
        max_overlap = int(max_overlap)
    return OptimizationConfig(
        mode=str(payload.get("mode", "projection")),
        covariance_weight=_number(payload, "covariance_weight", 0.0),
        ownership_weight=_number(payload, "ownership_weight", 0.0),
        robust_mean_weight=_number(payload, "robust_mean_weight", 0.0),
        lineup_count=lineup_count,
        max_overlap=max_overlap,
        time_limit=_number(payload, "time_limit", 30.0),
        mip_gap=_number(payload, "mip_gap", 0.01),
        nfl_qb_stack=_integer(payload, "nfl_qb_stack", 0),
        nfl_bring_back=_integer(payload, "nfl_bring_back", 0),
        forbid_dst_vs_offense=_boolean(payload, "forbid_dst_vs_offense"),
        max_exposure=_number(payload, "max_exposure", 1.0),
    )


def prepare_request(payload: Mapping) -> Dict:
    sport = str(payload.get("sport", "nfl"))
    with tempfile.TemporaryDirectory(prefix="fantasy-gui-") as directory:
        root = Path(directory)
        player_pool = root / "player-pool.csv"
        projections = root / "projections.csv"
        output = root / "prepared.csv"
        pool_text = payload.get("player_pool_csv")
        if not isinstance(pool_text, str) or not pool_text.strip():
            raise ValueError("player_pool_csv is required")
        _write_text(player_pool, pool_text)
        _write_text(projections, _required_text(payload, "projections_csv"))
        merged, validation = prepare_player_pool(
            player_pool,
            projections,
            get_ruleset(sport),
            allow_missing=_boolean(payload, "allow_missing"),
        )
        write_prepared_players(output, merged)
        return {
            "players_csv": output.read_text(encoding="utf-8"),
            "merge": {
                "matched_count": merged.matched_count,
                "player_count": len(merged.players),
                "missing_player_ids": list(merged.missing_player_ids),
                "extra_feed_ids": list(merged.extra_feed_ids),
            },
            "validation": {
                **asdict(validation),
                "eligible_by_slot": dict(validation.eligible_by_slot),
                "warnings": list(validation.warnings),
            },
        }


def _covariance_for_request(payload: Mapping, players, root: Path):
    if str(payload.get("mode", "projection")) != "tournament":
        return None
    covariance_csv = str(payload.get("covariance_csv", "")).strip()
    if covariance_csv:
        path = root / "covariance.csv"
        _write_text(path, covariance_csv)
        return load_covariance(path, players)
    return covariance_from_scenarios(
        players,
        shrinkage=_number(payload, "covariance_shrinkage", 0.1),
    )


def _lineup_payload(lineup, lineup_number: int) -> Dict:
    return {
        "lineup": lineup_number,
        "projection": lineup.projected_points,
        "ownership": lineup.ownership_sum,
        "covariance": lineup.covariance,
        "minimum_scenario": lineup.minimum_scenario,
        "solver_optimal": lineup.solver_optimal,
        "assignments": [
            {
                "slot": assignment.slot,
                "id": assignment.player.player_id,
                "name": assignment.player.name,
                "team": assignment.player.team,
                "projection": assignment.player.projection,
            }
            for assignment in lineup.assignments
        ],
    }


def optimize_request(payload: Mapping) -> Dict:
    sport = str(payload.get("sport", "nfl"))
    lineup_count = _integer(payload, "lineups", 1)
    with tempfile.TemporaryDirectory(prefix="fantasy-gui-") as directory:
        root = Path(directory)
        players_path = root / "players.csv"
        audit_path = root / "lineups.csv"
        wide_path = root / "lineups-wide.csv"
        _write_text(players_path, _required_text(payload, "players_csv"))
        config = _config_from_payload(payload, lineup_count=lineup_count)
        players = load_players(players_path)
        covariance = _covariance_for_request(payload, players, root)
        lineups = optimize_lineups(
            players,
            get_ruleset(sport),
            config=config,
            covariance=covariance,
        )
        write_lineups(audit_path, lineups)
        write_wide_lineups(wide_path, lineups)
        return {
            "lineups_csv": audit_path.read_text(encoding="utf-8"),
            "wide_csv": wide_path.read_text(encoding="utf-8"),
            "lineups": [
                _lineup_payload(lineup, index)
                for index, lineup in enumerate(lineups, start=1)
            ],
        }


def export_request(payload: Mapping) -> Dict:
    sport = str(payload.get("sport", "nfl"))
    with tempfile.TemporaryDirectory(prefix="fantasy-gui-") as directory:
        root = Path(directory)
        players_path = root / "players.csv"
        lineups_path = root / "lineups.csv"
        output_path = root / "upload.csv"
        _write_text(players_path, _required_text(payload, "players_csv"))
        _write_text(lineups_path, _required_text(payload, "lineups_csv"))
        template_csv = str(payload.get("entry_template_csv", "")).strip()
        template_path = None
        if template_csv:
            template_path = root / "entries.csv"
            _write_text(template_path, template_csv)
        write_draftkings_upload(
            output_path,
            lineups_path,
            load_players(players_path),
            get_ruleset(sport),
            entry_template=template_path,
        )
        return {"upload_csv": output_path.read_text(encoding="utf-8")}


def late_swap_request(payload: Mapping) -> Dict:
    sport = str(payload.get("sport", "nfl"))
    with tempfile.TemporaryDirectory(prefix="fantasy-gui-") as directory:
        root = Path(directory)
        players_path = root / "players.csv"
        lineups_path = root / "lineups.csv"
        updates_path = root / "updates.csv"
        output_path = root / "late-swap.csv"
        audit_path = root / "updates-audit.csv"
        adjusted_path = root / "adjusted-players.csv"
        _write_text(players_path, _required_text(payload, "players_csv"))
        _write_text(lineups_path, _required_text(payload, "lineups_csv"))
        _write_text(updates_path, _required_text(payload, "updates_csv"))
        config = _config_from_payload(payload, lineup_count=1)
        live_slate = apply_player_updates(
            load_players(players_path),
            load_player_updates(updates_path),
        )
        covariance = _covariance_for_request(payload, live_slate.players, root)
        result = late_swap_lineups(
            live_slate,
            get_ruleset(sport),
            load_lineup_assignments(lineups_path),
            config,
            covariance,
        )
        write_lineups(output_path, result.lineups)
        write_live_audit(audit_path, live_slate)
        write_adjusted_players(adjusted_path, live_slate.players)
        return {
            "lineups_csv": output_path.read_text(encoding="utf-8"),
            "audit_csv": audit_path.read_text(encoding="utf-8"),
            "adjusted_players_csv": adjusted_path.read_text(encoding="utf-8"),
            "locked_counts": list(result.locked_counts),
            "changed_counts": list(result.changed_counts),
            "lineups": [
                _lineup_payload(lineup, index)
                for index, lineup in enumerate(result.lineups, start=1)
            ],
        }


def _draft_settings(payload: Mapping) -> tuple:
    scoring = str(payload.get("scoring", "half_ppr"))
    league_size = _integer(payload, "league_size", 12)
    return scoring, league_size


def draft_refresh_request(payload: Mapping) -> Dict:
    scoring, league_size = _draft_settings(payload)
    sleeper, stats, as_of = fetch_current_draft_data(
        force=_boolean(payload, "force_refresh")
    )
    board = build_draft_board(
        sleeper,
        stats,
        scoring=scoring,
        league_size=league_size,
        as_of=as_of,
    )
    with _DRAFT_LOCK:
        _DRAFT_BOARDS[(scoring, league_size)] = board
    return board_to_dict(board)


def _draft_ids(payload: Mapping, key: str) -> Sequence[str]:
    values = payload.get(key, [])
    if not isinstance(values, list):
        raise ValueError(f"{key} must be a list")
    return [str(value) for value in values]


def draft_recommend_request(payload: Mapping) -> Dict:
    scoring, league_size = _draft_settings(payload)
    with _DRAFT_LOCK:
        board = _DRAFT_BOARDS.get((scoring, league_size))
    if board is None:
        draft_refresh_request(payload)
        with _DRAFT_LOCK:
            board = _DRAFT_BOARDS[(scoring, league_size)]
    advice = recommend_draft_picks(
        board,
        draft_type=str(payload.get("draft_type", "snake")),
        draft_slot=_integer(payload, "draft_slot", 1),
        current_pick=_integer(payload, "current_pick", 1),
        drafted_player_ids=_draft_ids(payload, "drafted_player_ids"),
        my_player_ids=_draft_ids(payload, "my_player_ids"),
        recommendation_count=_integer(payload, "recommendation_count", 10),
        starter_targets=_draft_roster_targets(payload),
        league_rosters=_draft_league_rosters(payload),
    )
    return advice_to_dict(advice)


def _draft_roster_targets(payload: Mapping) -> Optional[Mapping[str, int]]:
    values = payload.get("roster_targets")
    if values in (None, {}):
        return None
    if not isinstance(values, dict):
        raise ValueError("roster_targets must be an object")
    allowed = {"QB", "RB", "WR", "TE", "K", "DEF", "FLEX", "SUPER_FLEX"}
    targets = {}
    for raw_position, raw_count in values.items():
        position = str(raw_position).upper()
        if position not in allowed:
            continue
        count = int(raw_count)
        if count < 0 or count > 20:
            raise ValueError("roster target counts must be between 0 and 20")
        targets[position] = count
    return targets or None


def _draft_league_rosters(
    payload: Mapping,
) -> Mapping[str, Sequence[str]]:
    values = payload.get("league_rosters", {})
    if values in (None, {}):
        return {}
    if not isinstance(values, dict):
        raise ValueError("league_rosters must be an object")
    rosters = {}
    for slot, player_ids in values.items():
        if not isinstance(player_ids, list):
            raise ValueError("each league roster must be a list")
        rosters[str(slot)] = [str(player_id) for player_id in player_ids]
    return rosters


def league_connect_request(payload: Mapping) -> Dict:
    provider = str(payload.get("provider", "")).strip().lower()
    season = _integer(payload, "season", datetime.now().year)
    if season < 2000 or season > datetime.now().year + 1:
        raise ValueError("season is outside the supported range")
    if provider == "sleeper":
        profiles = connect_sleeper(
            _required_text(payload, "username"),
            season,
        )
    elif provider == "espn":
        team_id = payload.get("team_id")
        profiles = connect_espn(
            _required_text(payload, "league_id"),
            season,
            espn_s2=str(payload.get("espn_s2", "")),
            swid=str(payload.get("swid", "")),
            team_id=None if team_id in (None, "") else int(team_id),
        )
    elif provider == "yahoo":
        profiles = connect_yahoo(
            _required_text(payload, "access_token"),
            season,
        )
    else:
        raise ValueError("provider must be sleeper, espn, or yahoo")
    if not profiles:
        raise ValueError(f"No {provider.title()} NFL leagues were found")
    return {
        "provider": provider,
        "leagues": [profile_to_dict(profile) for profile in profiles],
        "credentials_stored": False,
    }


def _trade_board(payload: Mapping) -> DraftBoard:
    scoring, league_size = _draft_settings(payload)
    with _DRAFT_LOCK:
        board = _DRAFT_BOARDS.get((scoring, league_size))
    if board is None:
        raise ValueError("Load today’s draft board before analyzing trades")
    return board


def trade_analyze_request(payload: Mapping) -> Dict:
    board = _trade_board(payload)
    analysis = analyze_trade(
        board,
        give_player_ids=_draft_ids(payload, "give_player_ids"),
        receive_player_ids=_draft_ids(payload, "receive_player_ids"),
        my_roster_ids=_draft_ids(payload, "my_roster_ids"),
        partner_roster_ids=_draft_ids(payload, "partner_roster_ids"),
        unavailable_player_ids=_draft_ids(
            payload,
            "unavailable_player_ids",
        ),
        roster_targets=_draft_roster_targets(payload),
        league_format=str(payload.get("league_format", "redraft")),
    )
    return analysis_to_dict(analysis)


def trade_suggest_request(payload: Mapping) -> Dict:
    board = _trade_board(payload)
    raw_rosters = payload.get("opponent_rosters", {})
    if not isinstance(raw_rosters, dict):
        raise ValueError("opponent_rosters must be an object")
    opponent_rosters = {}
    for slot, player_ids in raw_rosters.items():
        if not isinstance(player_ids, list):
            raise ValueError("each opponent roster must be a list")
        opponent_rosters[str(slot)] = [
            str(player_id) for player_id in player_ids
        ]
    suggestions = suggest_trades(
        board,
        my_roster_ids=_draft_ids(payload, "my_roster_ids"),
        opponent_rosters=opponent_rosters,
        roster_targets=_draft_roster_targets(payload),
        league_format=str(payload.get("league_format", "redraft")),
        limit=_integer(payload, "limit", 10),
    )
    return {"suggestions": suggestions}


def trade_balance_request(payload: Mapping) -> Dict:
    board = _trade_board(payload)
    counters = balance_trade(
        board,
        give_player_ids=_draft_ids(payload, "give_player_ids"),
        receive_player_ids=_draft_ids(payload, "receive_player_ids"),
        my_roster_ids=_draft_ids(payload, "my_roster_ids"),
        partner_roster_ids=_draft_ids(payload, "partner_roster_ids"),
        unavailable_player_ids=_draft_ids(
            payload,
            "unavailable_player_ids",
        ),
        roster_targets=_draft_roster_targets(payload),
        league_format=str(payload.get("league_format", "redraft")),
        limit=_integer(payload, "limit", 5),
    )
    return {"counteroffers": counters}


API_ROUTES: Dict[str, Callable[[Mapping], Dict]] = {
    "/api/prepare": prepare_request,
    "/api/optimize": optimize_request,
    "/api/export": export_request,
    "/api/late-swap": late_swap_request,
    "/api/draft/refresh": draft_refresh_request,
    "/api/draft/recommend": draft_recommend_request,
    "/api/leagues/connect": league_connect_request,
    "/api/trade/analyze": trade_analyze_request,
    "/api/trade/balance": trade_balance_request,
    "/api/trade/suggest": trade_suggest_request,
}


class FantasyRequestHandler(BaseHTTPRequestHandler):
    server_version = "FantasyLocal/1.0"

    def log_message(self, format_string: str, *args) -> None:
        print(f"[fantasy-gui] {self.address_string()} - {format_string % args}")

    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'",
        )
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, status: int, payload: Mapping) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _send_file(self, path: Path) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content = path.read_bytes()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self._security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        if route == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "local": True})
            return
        static_routes = {
            "/": STATIC_DIR / "index.html",
            "/index.html": STATIC_DIR / "index.html",
            "/app.js": STATIC_DIR / "app.js",
            "/styles.css": STATIC_DIR / "styles.css",
        }
        path = static_routes.get(route)
        if path is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self._send_file(path)

    def do_POST(self) -> None:
        route = self.path.split("?", 1)[0]
        handler = API_ROUTES.get(route)
        if handler is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown endpoint"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                raise ValueError("request body is empty")
            if length > MAX_REQUEST_BYTES:
                self._send_json(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"error": "request exceeds the 50 MB local limit"},
                )
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("request body must be a JSON object")
            result = handler(payload)
        except (
            json.JSONDecodeError,
            OSError,
            OptimizationError,
            RuntimeError,
            ValueError,
        ) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, result)


def create_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), FantasyRequestHandler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-gui",
        description="Launch the local Fantasy Optimizer browser interface.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            "warning: binding beyond localhost exposes uploaded slate data "
            "to the network"
        )
    server = create_server(args.host, args.port)
    url = f"http://{args.host}:{server.server_port}"
    print(f"Fantasy Optimizer GUI running at {url}")
    print("Press Ctrl-C to stop. Uploaded data remains in memory/temporary files.")
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Fantasy Optimizer GUI.")
    finally:
        server.server_close()
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()

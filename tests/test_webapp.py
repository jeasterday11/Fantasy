import json
import threading
import urllib.request
from pathlib import Path

import pytest

from fantasy_optimizer.webapp import (
    create_server,
    export_request,
    late_swap_request,
    optimize_request,
    prepare_request,
)


ROOT = Path(__file__).resolve().parents[1]


def read_example(name):
    return (ROOT / "examples" / name).read_text()


def test_gui_business_workflow_prepare_optimize_and_export():
    prepared = prepare_request(
        {
            "sport": "nfl",
            "salaries_csv": read_example("nfl_players.csv"),
            "projections_csv": read_example("projection_feed.csv"),
        }
    )
    assert prepared["validation"]["feasible"]
    assert prepared["merge"]["matched_count"] == 22

    optimized = optimize_request(
        {
            "sport": "nfl",
            "players_csv": prepared["players_csv"],
            "mode": "projection",
            "lineups": 2,
            "max_overlap": 7,
            "nfl_qb_stack": 1,
        }
    )
    assert len(optimized["lineups"]) == 2
    assert "lineup,slot,id" in optimized["lineups_csv"]

    exported = export_request(
        {
            "sport": "nfl",
            "players_csv": prepared["players_csv"],
            "lineups_csv": optimized["lineups_csv"],
            "entry_template_csv": read_example("dk_entries_template.csv"),
        }
    )
    assert "Entry ID,Contest Name" in exported["upload_csv"]
    assert "1001,Example Contest" in exported["upload_csv"]


def test_gui_late_swap_preserves_a_rostered_lock():
    players_csv = read_example("nfl_players.csv")
    optimized = optimize_request(
        {
            "sport": "nfl",
            "players_csv": players_csv,
            "mode": "projection",
            "lineups": 1,
        }
    )
    quarterback = next(
        assignment
        for assignment in optimized["lineups"][0]["assignments"]
        if assignment["slot"] == "QB"
    )
    updates = (
        "id,status,projection_multiplier,projection_delta,"
        "ownership_multiplier,event_time,note\n"
        f"{quarterback['id']},locked,1,0,1,2026-01-01T13:00:00Z,start\n"
    )
    swapped = late_swap_request(
        {
            "sport": "nfl",
            "players_csv": players_csv,
            "lineups_csv": optimized["lineups_csv"],
            "updates_csv": updates,
            "mode": "projection",
        }
    )
    swapped_qb = next(
        assignment
        for assignment in swapped["lineups"][0]["assignments"]
        if assignment["slot"] == "QB"
    )
    assert swapped_qb["id"] == quarterback["id"]
    assert swapped["locked_counts"] == [1]


def test_local_server_serves_health_and_gui():
    try:
        server = create_server(port=0)
    except PermissionError:
        pytest.skip("environment forbids binding a localhost test socket")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with urllib.request.urlopen(f"{base}/api/health") as response:
            health = json.loads(response.read())
        assert health == {"status": "ok", "local": True}
        with urllib.request.urlopen(base) as response:
            html = response.read().decode()
        assert "Fantasy Optimizer" in html
        assert "Prepare your slate" in html
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

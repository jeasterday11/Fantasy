"""Built-in DraftKings Classic roster templates."""

from typing import Dict

from .models import Ruleset, Slot


def _slot(name: str, *positions: str) -> Slot:
    return Slot(name=name, eligible_positions=frozenset(positions))


RULESETS: Dict[str, Ruleset] = {
    "nfl": Ruleset(
        name="DraftKings NFL Classic",
        slots=(
            _slot("QB", "QB"),
            _slot("RB1", "RB"),
            _slot("RB2", "RB"),
            _slot("WR1", "WR"),
            _slot("WR2", "WR"),
            _slot("WR3", "WR"),
            _slot("TE", "TE"),
            _slot("FLEX", "RB", "WR", "TE"),
            _slot("DST", "DST"),
        ),
    ),
    "nba": Ruleset(
        name="DraftKings NBA Classic",
        slots=(
            _slot("PG", "PG"),
            _slot("SG", "SG"),
            _slot("SF", "SF"),
            _slot("PF", "PF"),
            _slot("C", "C"),
            _slot("G", "PG", "SG"),
            _slot("F", "SF", "PF"),
            _slot("UTIL", "*"),
        ),
    ),
    "mlb": Ruleset(
        name="DraftKings MLB Classic",
        slots=(
            _slot("P1", "P", "SP", "RP"),
            _slot("P2", "P", "SP", "RP"),
            _slot("C", "C"),
            _slot("1B", "1B"),
            _slot("2B", "2B"),
            _slot("3B", "3B"),
            _slot("SS", "SS"),
            _slot("OF1", "OF"),
            _slot("OF2", "OF"),
            _slot("OF3", "OF"),
        ),
    ),
}


def get_ruleset(sport: str) -> Ruleset:
    try:
        return RULESETS[sport.strip().lower()]
    except KeyError as exc:
        choices = ", ".join(sorted(RULESETS))
        raise ValueError(f"unknown sport {sport!r}; choose one of: {choices}") from exc

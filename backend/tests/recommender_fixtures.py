"""Deterministic SQLite/catalog fixtures for recommender tests."""
from __future__ import annotations

import copy
from datetime import date
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

from backend.models import List as ListModel
from backend.models import Match, PlayerStanding, Tournament

from .build_fixtures import fake_catalog


def snapshot_catalog() -> dict[str, Any]:
    """Fake catalog with an extra expensive Modification card for cap tests."""
    catalog = copy.deepcopy(fake_catalog())
    catalog["upgrades"]["expensive_mod"] = {
        "id": "expensive_mod",
        "xws": "expensive_mod",
        "name": "Expensive Mod",
        "limited": 0,
        "restricted": 0,
        "cost": 9,
        "type": "Modification",
        "slot_category": "",
        "slots": ["Modification"],
        "slot_options": [["Modification"]],
        "slot_grants": [],
        "restrictions": [],
        "sides": [],
        "standard": True,
        "extended": True,
        "standard_loadout_only": False,
        "image": "",
        "artwork": "",
        "yasb_id": None,
    }
    catalog["upgrades"]["cheap_mod"] = {
        **catalog["upgrades"]["expensive_mod"],
        "id": "cheap_mod",
        "xws": "cheap_mod",
        "name": "Cheap Mod",
        "cost": 1,
    }
    catalog["manifest_hash"] = "fixturehash"
    return catalog


def new_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(
        engine,
        tables=[
            Tournament.__table__,
            ListModel.__table__,
            PlayerStanding.__table__,
            Match.__table__,
        ],
    )
    return Session(engine)


def add_tournament(
    session: Session,
    *,
    day: date,
    fmt: str = "xwa",
    source: str = "listfortress",
    is_team_event: bool = False,
    name: str = "Test Event",
) -> int:
    t = Tournament(
        name=name,
        date=day,
        url="https://example.test/event",
        source=source,
        format=fmt,
        is_team_event=is_team_event,
    )
    session.add(t)
    session.commit()
    session.refresh(t)
    return int(t.id)


def add_list_row(
    session: Session,
    *,
    canonical_signature: str,
    faction: str,
    points: int,
    pilots: list[dict[str, Any]],
    obstacles: list[str] | None = None,
    ship_list: str = "shipx,shipx,shipx",
) -> int:
    payload: dict[str, Any] = {
        "faction": faction,
        "points": points,
        "version": "50P-2.1.1",
        "pilots": pilots,
    }
    if obstacles is not None:
        payload["obstacles"] = obstacles
    row = ListModel(
        canonical_signature=canonical_signature,
        faction=faction,
        faction_xws_normalized=faction.lower().replace(" ", "").replace("-", ""),
        name="Test List",
        points=points,
        pilot_count=len(pilots),
        ship_list=ship_list,
        list_json=payload,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return int(row.id)


def add_standing(
    session: Session,
    *,
    tournament_id: int,
    list_id: int | None,
    player_name: str,
    swiss_wins: int = 0,
    swiss_losses: int = 0,
    swiss_draws: int = 0,
    cut_wins: int = 0,
    cut_losses: int = 0,
    cut_draws: int = 0,
    is_team_member: bool = False,
) -> int:
    ps = PlayerStanding(
        tournament_id=tournament_id,
        player_name=player_name,
        swiss_wins=swiss_wins,
        swiss_losses=swiss_losses,
        swiss_draws=swiss_draws,
        cut_wins=cut_wins,
        cut_losses=cut_losses,
        cut_draws=cut_draws,
        list_id=list_id,
        list_json={},
        is_team_member=is_team_member,
    )
    session.add(ps)
    session.commit()
    session.refresh(ps)
    return int(ps.id)


def add_match(
    session: Session,
    *,
    tournament_id: int,
    player1_id: int,
    player2_id: int,
    round_number: int = 1,
    round_type: str = "swiss",
    scenario: str | None = None,
    player1_score: int = 100,
    player2_score: int = 80,
    winner_id: int | None = None,
    is_bye: bool = False,
) -> int:
    match = Match(
        tournament_id=tournament_id,
        round_number=round_number,
        round_type=round_type,
        scenario=scenario,
        player1_id=player1_id,
        player2_id=player2_id,
        player1_score=player1_score,
        player2_score=player2_score,
        winner_id=winner_id,
        is_bye=is_bye,
    )
    session.add(match)
    session.commit()
    session.refresh(match)
    return int(match.id)


def squad_pilots(
    *,
    p1_upgrades: dict[str, list[str]] | None = None,
    extra_pilots: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    pilots = [
        {"id": "p1", "ship": "shipx", "upgrades": p1_upgrades or {}},
        {"id": "p2", "ship": "shipx", "upgrades": {}},
        {"id": "p3", "ship": "shipx", "upgrades": {}},
    ]
    if extra_pilots:
        pilots.extend(extra_pilots)
    return pilots


def seed_recommender_db() -> Session:
    """Build a small deterministic database with several pool edge cases."""
    session = new_session()
    catalog = snapshot_catalog()
    assert catalog["pilots"]["p1"]["cost"] == 16

    t_recent = add_tournament(session, day=date(2026, 12, 1), name="Recent")
    t_old = add_tournament(session, day=date(2026, 9, 1), name="Old")
    t_too_old = add_tournament(session, day=date(2025, 10, 1), name="Pre-50P")
    t_legacy = add_tournament(session, day=date(2026, 12, 2), fmt="legacy_x2po", name="Legacy")
    t_team = add_tournament(session, day=date(2026, 12, 3), is_team_event=True, name="Team")

    list_a = add_list_row(
        session,
        canonical_signature="sig_a",
        faction="rebelalliance",
        points=48,
        pilots=squad_pilots(p1_upgrades={"talent": ["talent"]}),
    )
    # Same canonical squad as A (different historical signature) -> merged.
    list_b = add_list_row(
        session,
        canonical_signature="sig_b",
        faction="rebelalliance",
        points=48,
        pilots=squad_pilots(p1_upgrades={"talent": ["talent"]}),
    )
    list_c = add_list_row(
        session,
        canonical_signature="sig_c",
        faction="rebelalliance",
        points=48,
        pilots=squad_pilots(p1_upgrades={"talent": ["talent"], "crew": ["crew"]}),
    )
    list_d = add_list_row(
        session,
        canonical_signature="sig_d",
        faction="rebelalliance",
        points=48,
        pilots=squad_pilots(
            p1_upgrades={"talent": ["talent"], "crew": ["crew"], "modification": ["expensive_mod"]}
        ),
    )
    list_points_bad = add_list_row(
        session,
        canonical_signature="sig_points_bad",
        faction="rebelalliance",
        points=20,
        pilots=squad_pilots(),
    )

    # list A submissions: recent 2 players (5-3, 5-3) + old 1 (4-1)
    add_standing(session, tournament_id=t_recent, list_id=list_a, player_name="Alice", swiss_wins=3, swiss_losses=2)
    add_standing(session, tournament_id=t_recent, list_id=list_a, player_name="Bob", swiss_wins=3, swiss_losses=1, swiss_draws=1)
    add_standing(session, tournament_id=t_old, list_id=list_a, player_name="Carol", swiss_wins=1, swiss_losses=4)
    # list B: same canonical squad, recent 1 player (4-2)
    add_standing(session, tournament_id=t_recent, list_id=list_b, player_name="Dave", swiss_wins=4, swiss_losses=2)
    # list C: recent (8-2) + old (2-3)
    add_standing(session, tournament_id=t_recent, list_id=list_c, player_name="Eve", swiss_wins=8, swiss_losses=2)
    add_standing(session, tournament_id=t_old, list_id=list_c, player_name="Frank", swiss_wins=2, swiss_losses=3)
    # list D: illegal full squad (loadout cap) but loadout config stats still count
    add_standing(session, tournament_id=t_recent, list_id=list_d, player_name="Grace", swiss_wins=5, swiss_losses=3)
    add_standing(session, tournament_id=t_recent, list_id=list_d, player_name="Heidi", swiss_wins=4, swiss_losses=4)

    # Excluded rows
    add_standing(session, tournament_id=t_too_old, list_id=list_a, player_name="OldEra", swiss_wins=5, swiss_losses=0)
    add_standing(session, tournament_id=t_legacy, list_id=list_a, player_name="Legacy", swiss_wins=5, swiss_losses=0)
    add_standing(session, tournament_id=t_team, list_id=list_a, player_name="TeamPlaceholder", swiss_wins=5, swiss_losses=0)
    add_standing(session, tournament_id=t_team, list_id=list_a, player_name="TeamMember", swiss_wins=2, swiss_losses=3, is_team_member=True)
    add_standing(session, tournament_id=t_recent, list_id=list_a, player_name="ZeroGames", swiss_wins=0, swiss_losses=0)
    add_standing(session, tournament_id=t_recent, list_id=None, player_name="NoList", swiss_wins=5, swiss_losses=0)
    add_standing(session, tournament_id=t_recent, list_id=list_points_bad, player_name="BadPoints", swiss_wins=5, swiss_losses=0)

    return session

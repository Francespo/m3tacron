"""Facade over the server-authoritative ``backend.build`` catalog and rules."""
from __future__ import annotations

from collections import Counter
from typing import Any

from ..build import rules as build_rules
from ..build.catalog import get_catalog as _get_build_catalog
from ..build.codec import normalize_squad, to_xws
from ..build.schemas import BUILD_FORMAT_STANDARD_XWA, SQUAD_SCHEMA
from ..points_history import get_latest_points_date

DEFAULT_OBSTACLES_FALLBACK = ["coreasteroid2", "coreasteroid4", "coreasteroid5"]


def get_catalog() -> dict[str, Any]:
    return _get_build_catalog()


def manifest_hash(catalog: dict[str, Any] | None = None) -> str:
    catalog = catalog or get_catalog()
    return str(catalog.get("manifest_hash") or "")


def points_date(catalog: dict[str, Any] | None = None) -> str:
    catalog = catalog or get_catalog()
    value = str(catalog.get("points_date") or "")
    if value:
        return value
    return str(get_latest_points_date("xwa") or "")


def points_revision(catalog: dict[str, Any] | None = None) -> str:
    """Owner-approved format: ``xwa-50p-<points_date>``."""
    date = points_date(catalog)
    return f"xwa-50p-{date}" if date else "xwa-50p-unknown"


def default_obstacles(catalog: dict[str, Any] | None = None) -> list[str]:
    catalog = catalog or get_catalog()
    value = catalog.get("default_obstacles")
    if isinstance(value, list) and value:
        return [str(x) for x in value]
    return list(DEFAULT_OBSTACLES_FALLBACK)


def pilot_available_slots(pilot_card: dict[str, Any]) -> Counter:
    """Effective slot capacities including Force value and weapon wildcards."""
    available, _wildcards = build_rules._pilot_available_slots(pilot_card)
    return available


def pilot_wildcards(pilot_card: dict[str, Any]) -> list[tuple[str, frozenset[str]]]:
    return build_rules._pilot_wildcard_specs(pilot_card)


def expand_upgrade_options(card: dict[str, Any], pilot_card: dict[str, Any]) -> list[list[str]]:
    options = build_rules._upgrade_options(card)
    wildcards = build_rules._pilot_wildcard_specs(pilot_card)
    return build_rules._expand_options_with_wildcards(options, wildcards)


def upgrade_options(card: dict[str, Any]) -> list[list[str]]:
    return build_rules._upgrade_options(card)


def validate_fragment(
    pilot_xws: str,
    upgrades: Any,
    catalog: dict[str, Any] | None = None,
    *,
    faction: str | None = None,
) -> dict[str, Any]:
    """Validate one pilot's upgrades against current catalog rules."""
    catalog = catalog or get_catalog()
    return build_rules.validate_pilot_loadout(
        pilot_xws,
        upgrades,
        catalog,
        faction=faction,
    )


def validate_squad(
    squad: dict[str, Any],
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    catalog = catalog or get_catalog()
    return build_rules.validate_squad(squad, catalog)


def normalize_squad_for_user(
    raw: Any,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Strict-ish build codec normalization for user supplied XWS."""
    catalog = catalog or get_catalog()
    return normalize_squad(raw, catalog)


def squad_to_xws(squad: Any, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    catalog = catalog or get_catalog()
    return to_xws(squad, catalog)


def normalize_and_validate_squad(
    raw: Any,
    catalog: dict[str, Any] | None = None,
    *,
    fill_obstacles: bool = True,
) -> dict[str, Any]:
    """Normalize and validate a full squad.

    Returns a dict with ``normalized``, ``xws``, ``validation``, ``points``
    and ``obstacles_defaulted``.  Missing/empty obstacles are filled with the
    canonical Standard default set for full squads.
    """
    catalog = catalog or get_catalog()
    normalized = normalize_squad(raw, catalog)
    obstacles_defaulted = False
    if fill_obstacles and not (normalized.get("obstacles") or []):
        normalized["obstacles"] = default_obstacles(catalog)
        obstacles_defaulted = True
    validation = validate_squad(normalized, catalog)
    return {
        "normalized": normalized,
        "xws": to_xws(normalized, catalog),
        "validation": validation,
        "points": int(validation.get("points") or 0),
        "obstacles_defaulted": obstacles_defaulted,
    }


def build_squad_document(
    faction: str,
    pilots: list[dict[str, Any]],
    *,
    obstacles: list[str] | None = None,
    name: str = "",
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    catalog = catalog or get_catalog()
    return {
        "schema": SQUAD_SCHEMA,
        "format": BUILD_FORMAT_STANDARD_XWA,
        "faction": faction,
        "name": name,
        "obstacles": list(obstacles) if obstacles is not None else default_obstacles(catalog),
        "pilots": pilots,
        "vendor": {"m3tacron": {"version": 1}},
    }

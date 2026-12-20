"""Standard obstacle catalog and default loadout for XWA 50P squads.

The XWA 50P squad-building appendix requires exactly three unique obstacles
chosen from the asteroids, debris clouds, and gas clouds available from
official X-Wing products (including first edition products, except those found
in Epic expansions). The ids below are the shared XWS/YASB/Infinite Arenas
spellings for the current official non-Epic obstacle pool (30 obstacles).
"""
from __future__ import annotations

from typing import Any

OBSTACLE_CATEGORY_LABELS: dict[str, str] = {
    "asteroid": "Asteroid",
    "debris": "Debris Cloud",
    "gas": "Gas Cloud",
}

# Canonical default set for new squads: the three asteroids from the Second
# Edition Core Set. All three are Standard-legal and available in one product.
DEFAULT_STANDARD_OBSTACLES: list[str] = [
    "coreasteroid2",
    "coreasteroid4",
    "coreasteroid5",
]


def _obs(
    obstacle_id: str,
    name: str,
    category: str,
    sources: list[str],
) -> dict[str, Any]:
    return {
        "id": obstacle_id,
        "xws": obstacle_id,
        "name": name,
        "category": category,
        "type": OBSTACLE_CATEGORY_LABELS[category],
        "sources": list(sources),
        "standard": True,
    }


_SECOND_EDITION_CORE = "Second Edition Core Set"
_ODDS_PACK = "Never Tell Me the Odds Obstacles Pack"

STANDARD_OBSTACLES: list[dict[str, Any]] = [
    # First Edition Core Set asteroids (also in Never Tell Me the Odds)
    _obs("coreasteroid0", "Core Asteroid 1", "asteroid", ["First Edition Core Set", _ODDS_PACK]),
    _obs("coreasteroid1", "Core Asteroid 2", "asteroid", ["First Edition Core Set", _ODDS_PACK]),
    _obs("coreasteroid2", "Core Asteroid 3", "asteroid", ["First Edition Core Set", _SECOND_EDITION_CORE]),
    _obs("coreasteroid3", "Core Asteroid 4", "asteroid", ["First Edition Core Set", _ODDS_PACK]),
    _obs("coreasteroid4", "Core Asteroid 5", "asteroid", ["First Edition Core Set", _SECOND_EDITION_CORE]),
    _obs("coreasteroid5", "Core Asteroid 6", "asteroid", ["First Edition Core Set", _SECOND_EDITION_CORE]),
    # First Edition The Force Awakens Core Set asteroids
    _obs("core2asteroid0", "FA Asteroid 1", "asteroid", ["First Edition Force Awakens Core Set", _ODDS_PACK]),
    _obs("core2asteroid1", "FA Asteroid 2", "asteroid", ["First Edition Force Awakens Core Set", _ODDS_PACK]),
    _obs("core2asteroid2", "FA Asteroid 3", "asteroid", ["First Edition Force Awakens Core Set", _ODDS_PACK]),
    _obs("core2asteroid3", "FA Asteroid 4", "asteroid", ["First Edition Force Awakens Core Set", _ODDS_PACK]),
    _obs("core2asteroid4", "FA Asteroid 5", "asteroid", ["First Edition Force Awakens Core Set", _ODDS_PACK]),
    _obs("core2asteroid5", "FA Asteroid 6", "asteroid", ["First Edition Force Awakens Core Set", _ODDS_PACK]),
    # Pride of Mandalore Reinforcements Pack asteroids
    _obs("pomasteroid1", "Mandalore Asteroid 1", "asteroid", ["Pride of Mandalore Reinforcements Pack"]),
    _obs("pomasteroid2", "Mandalore Asteroid 2", "asteroid", ["Pride of Mandalore Reinforcements Pack"]),
    _obs("pomasteroid3", "Mandalore Asteroid 3", "asteroid", ["Pride of Mandalore Reinforcements Pack"]),
    # First Edition YT-2400 debris clouds
    _obs("yt2400debris0", "YT-2400 Debris 1", "debris", ["First Edition YT-2400 Freighter Expansion Pack", _ODDS_PACK]),
    _obs("yt2400debris1", "YT-2400 Debris 2", "debris", ["First Edition YT-2400 Freighter Expansion Pack", _ODDS_PACK]),
    _obs("yt2400debris2", "YT-2400 Debris 3", "debris", ["First Edition YT-2400 Freighter Expansion Pack", _SECOND_EDITION_CORE]),
    # First Edition VT-49 Decimator debris clouds
    _obs("vt49decimatordebris0", "VT-49 Debris 1", "debris", ["First Edition VT-49 Decimator Expansion Pack", _ODDS_PACK]),
    _obs("vt49decimatordebris1", "VT-49 Debris 2", "debris", ["First Edition VT-49 Decimator Expansion Pack", _SECOND_EDITION_CORE]),
    _obs("vt49decimatordebris2", "VT-49 Debris 3", "debris", ["First Edition VT-49 Decimator Expansion Pack", _SECOND_EDITION_CORE]),
    # Pride of Mandalore Reinforcements Pack debris
    _obs("pomdebris1", "Mandalore Debris 1", "debris", ["Pride of Mandalore Reinforcements Pack"]),
    _obs("pomdebris2", "Mandalore Debris 2", "debris", ["Pride of Mandalore Reinforcements Pack"]),
    _obs("pomdebris3", "Mandalore Debris 3", "debris", ["Pride of Mandalore Reinforcements Pack"]),
    # Gas clouds: squadron packs + Never Tell Me the Odds
    _obs("gascloud1", "Gas Cloud 1", "gas", ["Servants of Strife Squadron Pack", "Guardians of the Republic Squadron Pack"]),
    _obs("gascloud2", "Gas Cloud 2", "gas", ["Servants of Strife Squadron Pack", "Guardians of the Republic Squadron Pack"]),
    _obs("gascloud3", "Gas Cloud 3", "gas", ["Servants of Strife Squadron Pack", "Guardians of the Republic Squadron Pack"]),
    _obs("gascloud4", "Gas Cloud 4", "gas", [_ODDS_PACK]),
    _obs("gascloud5", "Gas Cloud 5", "gas", [_ODDS_PACK]),
    _obs("gascloud6", "Gas Cloud 6", "gas", [_ODDS_PACK]),
]

STANDARD_OBSTACLE_BY_ID: dict[str, dict[str, Any]] = {
    str(obstacle["id"]): obstacle for obstacle in STANDARD_OBSTACLES
}


def standard_obstacle_catalog() -> list[dict[str, Any]]:
    """Return copies of the Standard obstacle catalog entries."""
    return [
        {**obstacle, "sources": list(obstacle.get("sources") or [])}
        for obstacle in STANDARD_OBSTACLES
    ]


def default_standard_obstacles() -> list[str]:
    return list(DEFAULT_STANDARD_OBSTACLES)

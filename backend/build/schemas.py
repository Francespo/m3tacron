"""Pydantic contracts for the /build feature.

The builder is server-authoritative for catalog data, legality, and points.
Squads only persist card identities; costs and legality are recalculated from
the current catalog on every read.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SQUAD_SCHEMA = "m3tacron.squad.v1"
BUILD_FORMAT_STANDARD_XWA = "standard_xwa"


class SquadPilot(BaseModel):
    id: str
    ship: str = ""
    # XWS-compatible map: slot key -> ordered list of upgrade XWS ids.
    upgrades: dict[str, list[str]] = Field(default_factory=dict)


class SquadDocument(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    schema_: str = Field(default=SQUAD_SCHEMA, alias="schema", serialization_alias="schema")
    format: str = BUILD_FORMAT_STANDARD_XWA
    faction: str = ""
    name: str = ""
    pilots: list[SquadPilot] = Field(default_factory=list)
    obstacles: list[str] = Field(default_factory=list)
    vendor: dict[str, Any] = Field(default_factory=dict)


class BuildRules(BaseModel):
    squad_format: str = "50P"
    points_system: str = "XWA 50P"
    points_budget: int = 50
    min_points: int = 46
    min_ships: int = 3
    max_ships: int = 8
    obstacles_required: int = 3
    faction_mode: str = "single"


class BuildFormatInfo(BaseModel):
    id: str = BUILD_FORMAT_STANDARD_XWA
    label: str = "XWA Standard (50P)"
    game: str = "xwa"
    ruleset: str = "standard"
    points_system: str = "50P"
    points_budget: int = 50


class CatalogFaction(BaseModel):
    xws: str
    name: str
    icon: str = ""


class CatalogObstacle(BaseModel):
    id: str
    xws: str
    name: str
    category: str = ""
    type: str = ""
    sources: list[str] = Field(default_factory=list)
    standard: bool = True


class CatalogShip(BaseModel):
    xws: str
    name: str
    size: str = "Small"
    icon: str = ""
    stats: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    factions: list[str] = Field(default_factory=list)
    has_standard_pilots: bool = True


class CatalogPilot(BaseModel):
    id: str
    xws: str
    name: str
    caption: str = ""
    ship: str
    ship_name: str = ""
    ship_size: str = "Small"
    ship_icon: str = ""
    faction: str
    initiative: int = 0
    limited: int = 0
    restricted: int = 0
    cost: int = 0
    loadout: int = 0
    slots: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    charges: dict[str, Any] | None = None
    force: dict[str, Any] | None = None
    ability: str = ""
    text: str = ""
    ship_ability: dict[str, Any] | None = None
    ship_actions: list[dict[str, Any]] = Field(default_factory=list)
    arcs: dict[str, int] = Field(default_factory=dict)
    stats: dict[str, int] = Field(default_factory=dict)
    image: str = ""
    artwork: str = ""
    standard: bool = True
    extended: bool = False
    standard_loadout: list[str] | None = None
    is_standard_loadout: bool = False
    yasb_id: int | None = None


class CatalogUpgradeSide(BaseModel):
    title: str = ""
    type: str = ""
    ability: str = ""
    slots: list[str] = Field(default_factory=list)
    image: str = ""
    artwork: str = ""
    grants: list[dict[str, Any]] = Field(default_factory=list)


class CatalogUpgrade(BaseModel):
    id: str
    xws: str
    name: str
    limited: int = 0
    restricted: int = 0
    cost: int = 0
    type: str = ""
    slot_category: str = ""
    slots: list[str] = Field(default_factory=list)
    slot_options: list[list[str]] = Field(default_factory=list)
    slot_grants: list[dict[str, Any]] = Field(default_factory=list)
    restrictions: list[dict[str, Any]] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    sides: list[CatalogUpgradeSide] = Field(default_factory=list)
    standard: bool = True
    extended: bool = False
    standard_loadout_only: bool = False
    image: str = ""
    artwork: str = ""
    yasb_id: int | None = None


class BuildCatalogResponse(BaseModel):
    schema_version: str = "m3tacron.build.catalog.v1"
    format: str = BUILD_FORMAT_STANDARD_XWA
    game: str = "xwa"
    ruleset: str = "standard"
    points_system: str = "50P"
    version: str = ""
    points_date: str = ""
    manifest_hash: str = ""
    rules: BuildRules = Field(default_factory=BuildRules)
    factions: list[CatalogFaction] = Field(default_factory=list)
    ships: dict[str, CatalogShip] = Field(default_factory=dict)
    pilots: dict[str, CatalogPilot] = Field(default_factory=dict)
    upgrades: dict[str, CatalogUpgrade] = Field(default_factory=dict)
    obstacles: list[CatalogObstacle] = Field(default_factory=list)
    default_obstacles: list[str] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    code: str
    message: str
    path: str = ""
    pilot_index: int | None = None
    card_id: str | None = None
    requirements: list[str] = Field(default_factory=list)


class ValidatedUpgrade(BaseModel):
    id: str
    slot: str
    name: str = ""
    type: str = ""
    cost: int = 0
    fixed: bool = False
    image: str = ""
    limited: int = 0
    restricted: int = 0


class PilotValidationResult(BaseModel):
    index: int
    pilot_id: str
    name: str = ""
    ship: str = ""
    faction: str = ""
    points: int = 0
    loadout_cap: int = 0
    loadout_spent: int = 0
    loadout_remaining: int = 0
    slots: list[str] = Field(default_factory=list)
    upgrades: list[ValidatedUpgrade] = Field(default_factory=list)
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)


class ValidationResult(BaseModel):
    legal: bool
    format: str = BUILD_FORMAT_STANDARD_XWA
    points: int = 0
    budget: int = 50
    min_points: int = 46
    remaining_points: int = 50
    ship_count: int = 0
    min_ships: int = 3
    max_ships: int = 8
    pilots: list[PilotValidationResult] = Field(default_factory=list)
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)


class ValidateRequest(BaseModel):
    # Also accepts raw XWS-like squad documents directly as the body; they are
    # normalized through codec.normalize_squad before validation.
    squad: SquadDocument | dict[str, Any]
    format: str = BUILD_FORMAT_STANDARD_XWA

    @model_validator(mode="before")
    @classmethod
    def _wrap_raw_squad(cls, data: Any) -> Any:
        if isinstance(data, dict) and "squad" not in data:
            if any(key in data for key in ("pilots", "faction", "schema")):
                if data.get("format") == BUILD_FORMAT_STANDARD_XWA:
                    return {"squad": data, "format": BUILD_FORMAT_STANDARD_XWA}
                return {"squad": data}
        return data


class ValidateResponse(BaseModel):
    format: str = BUILD_FORMAT_STANDARD_XWA
    points_date: str = ""
    manifest_hash: str = ""
    squad: SquadDocument
    result: ValidationResult


# ---------------------------------------------------------------------------
# Provider-neutral suggestion contracts (P2 implementation plugs into these)
# ---------------------------------------------------------------------------

SuggestionKind = Literal["loadout", "squad", "completion"]


class SuggestionProofPool(BaseModel):
    date_start: str | None = None
    date_end: str | None = None
    sources: list[str] = Field(default_factory=list)


class SuggestionProof(BaseModel):
    sample_size: int
    lists: int
    games: int
    wins: int
    win_rate: float
    pool: SuggestionProofPool = Field(default_factory=SuggestionProofPool)
    points_era: str = ""


class SuggestionContext(BaseModel):
    faction: str | None = None
    ship: str | None = None
    pilot: str | None = None
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    budget: int = 50
    collection: list[str] | None = None


class SuggestionItem(BaseModel):
    id: str
    kind: SuggestionKind
    squad: SquadDocument
    rank: int = 0
    proof: SuggestionProof | None = None


class SuggestionSet(BaseModel):
    schema_version: str = "m3tacron.suggestions.v1"
    format: str = BUILD_FORMAT_STANDARD_XWA
    points_date: str = ""
    manifest_hash: str = ""
    generated_at: datetime
    context: SuggestionContext
    items: list[SuggestionItem] = Field(default_factory=list)


class ProofThresholds(BaseModel):
    min_lists: int = 10
    min_games: int = 20


class BuildFeatures(BaseModel):
    suggestions: bool = False
    discovery: bool = False


class BuildConfigResponse(BaseModel):
    schema_version: str = "m3tacron.build.config.v1"
    format: str = BUILD_FORMAT_STANDARD_XWA
    format_info: BuildFormatInfo = Field(default_factory=BuildFormatInfo)
    points_date: str = ""
    manifest_hash: str = ""
    features: BuildFeatures = Field(default_factory=BuildFeatures)
    discovery_enabled: bool = False
    suggestion_provider: str = "none"
    proof_thresholds: ProofThresholds = Field(default_factory=ProofThresholds)
    default_obstacles: list[str] = Field(default_factory=list)

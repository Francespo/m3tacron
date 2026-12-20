"""Pydantic contracts for the public recommender API (``m3ta-rec/v1``)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RECOMMENDER_SCHEMA_VERSION = "m3ta-rec/v1"
Source = Literal["meta_v1", "neural_v2"]
SourceFilter = Literal["all", "meta_v1", "neural_v2"]
IncludeMode = Literal["all", "any"]
ExcludeMode = Literal["any", "all"]


class Evidence(BaseModel):
    games: int = 0
    wins: int = 0
    win_rate: float = 0.0
    lists: int = 0
    show_badge: bool = False


class NeuralMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model_version: str
    predicted_wr_vs_meta: float | None = None
    sim_wr_vs_meta: float | None = None
    sim_games: int | None = None
    novelty_score: float | None = None
    synergy_highlights: list[str] = Field(default_factory=list)


class LoadoutRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pilot_xws: str
    faction: str | None = None
    current_squad_xws: dict[str, Any] | str | None = None
    exclude_cards: list[str] = Field(default_factory=list)
    exclude_mode: ExcludeMode = "any"
    owned_card_ids: list[str] | None = None  # accepted no-op for forward compatibility
    exclude_signatures: list[str] = Field(default_factory=list)
    count: int = Field(default=3, ge=1, le=10)
    seed: int = 0
    include_experimental: bool = False
    source_filter: SourceFilter | None = None


class LoadoutProposal(BaseModel):
    signature: str
    source: Source = "meta_v1"
    upgrades: dict[str, list[str]] = Field(default_factory=dict)
    loadout_spent: int = 0
    adapted_for_points: bool = False
    score: float = 0.0
    diversity_tag: str = "primary"
    evidence: Evidence = Field(default_factory=Evidence)
    neural_meta: NeuralMeta | None = None


class LoadoutResponse(BaseModel):
    schema_version: Literal["m3ta-rec/v1"] = RECOMMENDER_SCHEMA_VERSION
    points_revision: str
    pilot_xws: str
    loadout_budget: int
    proposals: list[LoadoutProposal] = Field(default_factory=list)


class ListsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    faction: str | None = None
    include_pilots: list[str] = Field(default_factory=list)
    include_ships: list[str] = Field(default_factory=list)
    include_cards: list[str] = Field(default_factory=list)
    include_mode: IncludeMode = "all"
    exclude_cards: list[str] = Field(default_factory=list)
    exclude_mode: ExcludeMode = "any"
    min_points: int = Field(default=47, ge=0, le=50)
    max_points: int = Field(default=50, ge=0, le=50)
    owned_card_ids: list[str] | None = None  # accepted no-op for forward compatibility
    limit: int = Field(default=6, ge=1, le=50)
    offset: int = Field(default=0, ge=0)
    include_experimental: bool = False
    source_filter: SourceFilter | None = None

    @model_validator(mode="after")
    def _check_bounds(self) -> "ListsRequest":
        if self.min_points > self.max_points:
            raise ValueError("min_points must be less than or equal to max_points")
        return self


class ListProposal(BaseModel):
    signature: str
    faction: str | None = None
    xws: dict[str, Any]
    points: int
    source: Source = "meta_v1"
    evidence: Evidence = Field(default_factory=Evidence)
    neural_meta: NeuralMeta | None = None


class ListsResponse(BaseModel):
    schema_version: Literal["m3ta-rec/v1"] = RECOMMENDER_SCHEMA_VERSION
    points_revision: str
    lists: list[ListProposal] = Field(default_factory=list)
    total: int | None = None
    limit: int | None = None
    offset: int | None = None


class CompleteRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    partial_squad_xws: dict[str, Any] | str
    exclude_cards: list[str] = Field(default_factory=list)
    exclude_mode: ExcludeMode = "any"
    owned_card_ids: list[str] | None = None  # accepted no-op for forward compatibility
    max_points: int = Field(default=50, ge=1, le=50)
    count: int = Field(default=3, ge=1, le=10)
    include_experimental: bool = False
    source_filter: SourceFilter | None = None


class AddedPilot(BaseModel):
    id: str
    ship: str = ""


class AddedUpgrade(BaseModel):
    pilot_id: str
    slot: str
    upgrade_xws: str


class AddedDelta(BaseModel):
    pilots: list[AddedPilot] = Field(default_factory=list)
    upgrades: list[AddedUpgrade] = Field(default_factory=list)
    obstacles_defaulted: bool = False


class CompletionProposal(BaseModel):
    signature: str
    source: Source = "meta_v1"
    xws: dict[str, Any]
    points: int
    added: AddedDelta = Field(default_factory=AddedDelta)
    adapted_for_points: bool = False
    evidence: Evidence = Field(default_factory=Evidence)
    neural_meta: NeuralMeta | None = None


class CompleteResponse(BaseModel):
    schema_version: Literal["m3ta-rec/v1"] = RECOMMENDER_SCHEMA_VERSION
    points_revision: str
    proposals: list[CompletionProposal] = Field(default_factory=list)


class RecommenderConfigResponse(BaseModel):
    schema_version: Literal["m3ta-rec/v1"] = RECOMMENDER_SCHEMA_VERSION
    points_revision: str = ""
    badge_thresholds: dict[str, int] = Field(default_factory=dict)
    recency: dict[str, Any] = Field(default_factory=dict)
    diversity: dict[str, Any] = Field(default_factory=dict)
    scoring: dict[str, Any] = Field(default_factory=dict)
    pool: dict[str, Any] = Field(default_factory=dict)
    neural_available: bool = False
    neural_enabled: bool = False
    neural_bundle_configured: bool = False
    experimental_enabled: bool = False
    snapshot_version: str = ""
    built_at: str | None = None
    totals: dict[str, Any] = Field(default_factory=dict)

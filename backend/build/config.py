"""Build feature configuration and server-side feature flags.

Discovery is experimental and remains default-off. The flag lives here (and in
the config contract) only; no discovery endpoint or UI is exposed.
"""
from __future__ import annotations

import os

from .catalog import get_catalog
from .schemas import (
    BUILD_FORMAT_STANDARD_XWA,
    BuildConfigResponse,
    BuildFeatures,
    BuildFormatInfo,
    ProofThresholds,
)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return max(0, int(raw.strip()))
    except ValueError:
        return default


def get_proof_thresholds() -> ProofThresholds:
    return ProofThresholds(
        min_lists=_env_int("BUILD_PROOF_MIN_LISTS", 10),
        min_games=_env_int("BUILD_PROOF_MIN_GAMES", 20),
    )


def get_build_config() -> BuildConfigResponse:
    catalog = get_catalog()
    discovery_enabled = _env_bool("BUILD_DISCOVERY_ENABLED", False)
    suggestions_enabled = _env_bool("BUILD_SUGGESTIONS_ENABLED", False)
    provider = (os.getenv("BUILD_SUGGESTION_PROVIDER") or "none").strip() or "none"
    return BuildConfigResponse(
        format=BUILD_FORMAT_STANDARD_XWA,
        format_info=BuildFormatInfo(),
        points_date=str(catalog.get("points_date") or ""),
        manifest_hash=str(catalog.get("manifest_hash") or ""),
        features=BuildFeatures(
            suggestions=suggestions_enabled,
            discovery=discovery_enabled,
        ),
        discovery_enabled=discovery_enabled,
        suggestion_provider=provider,
        proof_thresholds=get_proof_thresholds(),
        default_obstacles=list(catalog.get("default_obstacles") or []),
    )

"""Squad builder API: Standard catalog, validation, and config contracts."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..build.catalog import get_catalog
from ..build.codec import normalize_squad
from ..build.config import get_build_config
from ..build.rules import validate_squad
from ..build.schemas import (
    BUILD_FORMAT_STANDARD_XWA,
    BuildCatalogResponse,
    BuildConfigResponse,
    SquadDocument,
    ValidateRequest,
    ValidateResponse,
    ValidationResult,
)

router = APIRouter(prefix="/api/build", tags=["Build"])


def _require_standard_format(fmt: str | None) -> str:
    value = (fmt or BUILD_FORMAT_STANDARD_XWA).strip().lower()
    if value != BUILD_FORMAT_STANDARD_XWA:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported builder format '{fmt}'. Only '{BUILD_FORMAT_STANDARD_XWA}' is available.",
        )
    return value


@router.get("/catalog", response_model=BuildCatalogResponse)
def get_build_catalog(
    format: str = Query(BUILD_FORMAT_STANDARD_XWA),
):
    _require_standard_format(format)
    catalog = get_catalog()
    return BuildCatalogResponse(**catalog)


@router.get("/config", response_model=BuildConfigResponse)
def get_build_config_endpoint():
    return get_build_config()


@router.post("/validate", response_model=ValidateResponse)
def validate_build_squad(request: ValidateRequest):
    fmt = _require_standard_format(request.format)
    catalog = get_catalog()
    raw_squad: Any = (
        request.squad.model_dump(by_alias=True)
        if isinstance(request.squad, SquadDocument)
        else request.squad
    )
    normalized = normalize_squad(raw_squad, catalog)
    result = validate_squad(normalized, catalog)
    return ValidateResponse(
        format=fmt,
        points_date=str(catalog.get("points_date") or ""),
        manifest_hash=str(catalog.get("manifest_hash") or ""),
        squad=SquadDocument(**normalized).model_dump(by_alias=True),
        result=ValidationResult(**result),
    )

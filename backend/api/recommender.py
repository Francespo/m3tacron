"""Public recommender API router mounted under ``/api/recommender``."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..recommender.errors import RecommenderError
from ..recommender.schemas import (
    LoadoutRequest,
    LoadoutResponse,
    RecommenderConfigResponse,
)
from ..recommender.service import get_config_response, get_loadouts

router = APIRouter(prefix="/api/recommender", tags=["Recommender"])


@router.get("/config", response_model=RecommenderConfigResponse)
def recommender_config_endpoint():
    return get_config_response()


@router.post("/loadouts", response_model=LoadoutResponse)
def recommender_loadouts_endpoint(request: LoadoutRequest):
    try:
        return get_loadouts(request)
    except RecommenderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc

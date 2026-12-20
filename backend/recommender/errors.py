"""Structured errors for the recommender API."""
from __future__ import annotations


class RecommenderError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message

    def detail(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def validate_source_request(request: object) -> None:
    """Reject ``source_filter='neural_v2'`` unless experimental is requested."""
    source_filter = getattr(request, "source_filter", None)
    include_experimental = bool(getattr(request, "include_experimental", False))
    if source_filter == "neural_v2" and not include_experimental:
        raise RecommenderError(
            400,
            "experimental_required",
            "source_filter='neural_v2' requires include_experimental=true.",
        )

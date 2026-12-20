"""M3Tacron public recommender v1 (contract ``m3ta-rec/v1``).

The package reuses the server-authoritative Standard XWA 50P catalog and
legality engine from :mod:`backend.build` and builds a cached in-memory
snapshot from the existing tournament database for sub-20ms suggestions.
"""

from .schemas import RECOMMENDER_SCHEMA_VERSION

__all__ = ["RECOMMENDER_SCHEMA_VERSION"]

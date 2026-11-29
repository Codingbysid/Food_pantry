"""Dependency-free process health; this does not certify AI or database readiness."""
import os

from fastapi import APIRouter

router = APIRouter()


@router.get("/health", tags=["operations"])
def health():
    return {
        "status": "ok",
        "revision": os.getenv("RAILWAY_GIT_COMMIT_SHA", "unknown"),
    }

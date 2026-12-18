"""Aggregate numbers for the dashboard's overview page."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.services import stats_service
from app.services.stats_service import Overview

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/overview", response_model=Overview)
def get_overview(db: Session = Depends(get_db)) -> Overview:
    """Totals, approval rate, failures by category / response code / merchant / entry mode, and per day."""
    return stats_service.overview(db)

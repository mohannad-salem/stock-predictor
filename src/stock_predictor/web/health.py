"""GET /health: JSON including overdue_count (D-017, D-038)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from stock_predictor.db.session import get_session
from stock_predictor.db.tables import Prediction

OVERDUE_AFTER = timedelta(minutes=10)

router = APIRouter()


@router.get("/health")
def health(session: Session = Depends(get_session)) -> JSONResponse:  # noqa: B008
    """overdue_count: pending predictions more than 10 minutes past their result_due_at."""
    cutoff = datetime.now(UTC) - OVERDUE_AFTER
    try:
        overdue_count = session.scalar(
            select(func.count())
            .select_from(Prediction)
            .where(Prediction.status == "pending", Prediction.result_due_at < cutoff)
        )
    except SQLAlchemyError:
        return JSONResponse({"status": "error"}, status_code=503)
    return JSONResponse({"status": "ok", "overdue_count": overdue_count or 0})

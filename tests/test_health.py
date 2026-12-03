from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from stock_predictor.db.tables import ModelVersion, Prediction


def _add_prediction(session: Session, *, due_ago: timedelta, status: str = "pending") -> Prediction:
    now = datetime.now(UTC)
    if session.get(ModelVersion, "stand-in-test") is None:
        session.add(
            ModelVersion(
                id="stand-in-test",
                kind="stand-in",
                trained_at=now,
                accuracy_source="generated_sample",
            )
        )
        session.flush()
    prediction = Prediction(
        ticker="AAPL",
        timeframe="15m",
        end_time=now - due_ago - timedelta(minutes=15),
        result_due_at=now - due_ago,
        direction="up",
        probability=0.5,
        model_version_id="stand-in-test",
        status=status,
        requester_ip_hash="hash",
    )
    session.add(prediction)
    session.flush()
    return prediction


def test_health_returns_json_with_overdue_count(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["overdue_count"] == 0


def test_overdue_count_counts_only_pending_predictions_over_ten_minutes_late(
    client: TestClient, db_session: Session
) -> None:
    _add_prediction(db_session, due_ago=timedelta(minutes=11))
    _add_prediction(db_session, due_ago=timedelta(minutes=30))
    _add_prediction(db_session, due_ago=timedelta(minutes=9))  # not late enough yet
    _add_prediction(db_session, due_ago=timedelta(hours=2), status="scored")  # already scored
    _add_prediction(db_session, due_ago=timedelta(minutes=-30))  # not due yet

    assert client.get("/health").json()["overdue_count"] == 2

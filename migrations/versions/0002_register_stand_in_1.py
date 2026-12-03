"""Register the stand-in model `stand-in-1` and its accuracy per timeframe (D-036, D-051).

The accuracy numbers are measured on the generated sample (tests/sample_accuracy.py explains how).
`tests/test_model_registration.py` recomputes them and fails if they differ from these.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

VERSION_ID = 'stand-in-1'
# (timeframe, accuracy, sample_size). 1mo has no window inside the 3-week sample (placeholder, D-060).
ACCURACY = [
    ('15m', 0.5103, 15031),
    ('1h', 0.5360, 13238),
    ('4h', 0.6326, 5836),
    ('1d', 0.6224, 14614),
    ('1w', 0.6611, 9974),
    ('1mo', 0.5, 0),
]


def upgrade() -> None:
    version = sa.table(
        'model_version',
        sa.column('id', sa.String),
        sa.column('kind', sa.String),
        sa.column('trained_at', sa.DateTime(timezone=True)),
        sa.column('accuracy_source', sa.String),
        sa.column('model_data', sa.LargeBinary),
    )
    accuracy = sa.table(
        'model_accuracy',
        sa.column('model_version_id', sa.String),
        sa.column('timeframe', sa.String),
        sa.column('accuracy', sa.Float),
        sa.column('sample_size', sa.Integer),
    )
    op.bulk_insert(version, [{
        'id': VERSION_ID,
        'kind': 'stand-in',
        'trained_at': datetime(2026, 12, 3, tzinfo=timezone.utc),
        'accuracy_source': 'generated_sample',
        'model_data': None,
    }])
    op.bulk_insert(accuracy, [
        {'model_version_id': VERSION_ID, 'timeframe': t, 'accuracy': a, 'sample_size': n}
        for t, a, n in ACCURACY
    ])


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM model_accuracy WHERE model_version_id = 'stand-in-1'"))
    op.execute(sa.text("DELETE FROM model_version WHERE id = 'stand-in-1'"))

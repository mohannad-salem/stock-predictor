"""Baseline schema: every table in docs/data-model.md (D-055, D-057).

Revision ID: 0001
Revises:
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('alpaca_call',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('called_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_alpaca_call_called_at', 'alpaca_call', ['called_at'], unique=False)
    op.create_table('market_day',
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('open_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('close_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('date')
    )
    op.create_table('model_version',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('trained_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('accuracy_source', sa.String(), nullable=False),
    sa.Column('model_data', sa.LargeBinary(), nullable=True),
    sa.CheckConstraint("accuracy_source IN ('generated_sample', 'real_data')", name='ck_model_version_accuracy_source'),
    sa.CheckConstraint("kind IN ('stand-in', 'logistic')", name='ck_model_version_kind'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('price_bar',
    sa.Column('ticker', sa.String(), nullable=False),
    sa.Column('resolution', sa.String(), nullable=False),
    sa.Column('bar_start', sa.DateTime(timezone=True), nullable=False),
    sa.Column('open', sa.Numeric(precision=18, scale=6), nullable=False),
    sa.Column('high', sa.Numeric(precision=18, scale=6), nullable=False),
    sa.Column('low', sa.Numeric(precision=18, scale=6), nullable=False),
    sa.Column('close', sa.Numeric(precision=18, scale=6), nullable=False),
    sa.Column('volume', sa.BigInteger(), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("resolution IN ('1m', '1d')", name='ck_price_bar_resolution'),
    sa.PrimaryKeyConstraint('ticker', 'resolution', 'bar_start')
    )
    op.create_table('model_accuracy',
    sa.Column('model_version_id', sa.String(), nullable=False),
    sa.Column('timeframe', sa.String(), nullable=False),
    sa.Column('accuracy', sa.Double(), nullable=False),
    sa.Column('sample_size', sa.Integer(), nullable=False),
    sa.CheckConstraint("timeframe IN ('15m', '1h', '4h', '1d', '1w', '1mo')", name='ck_model_accuracy_timeframe'),
    sa.ForeignKeyConstraint(['model_version_id'], ['model_version.id'], ),
    sa.PrimaryKeyConstraint('model_version_id', 'timeframe')
    )
    op.create_table('prediction',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('ticker', sa.String(), nullable=False),
    sa.Column('timeframe', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('start_price', sa.Numeric(precision=18, scale=6), nullable=True),
    sa.Column('start_price_time', sa.DateTime(timezone=True), nullable=True),
    sa.Column('end_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('result_due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('direction', sa.String(), nullable=False),
    sa.Column('probability', sa.Double(), nullable=False),
    sa.Column('model_version_id', sa.String(), nullable=False),
    sa.Column('status', sa.String(), server_default='pending', nullable=False),
    sa.Column('outcome', sa.String(), nullable=True),
    sa.Column('end_price', sa.Numeric(precision=18, scale=6), nullable=True),
    sa.Column('end_price_time', sa.DateTime(timezone=True), nullable=True),
    sa.Column('scored_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('requester_ip_hash', sa.String(), nullable=False),
    sa.CheckConstraint("direction IN ('up', 'down')", name='ck_prediction_direction'),
    sa.CheckConstraint("outcome IS NULL OR outcome IN ('yes', 'no', 'no_change')", name='ck_prediction_outcome'),
    sa.CheckConstraint("status IN ('pending', 'scored')", name='ck_prediction_status'),
    sa.CheckConstraint("timeframe IN ('15m', '1h', '4h', '1d', '1w', '1mo')", name='ck_prediction_timeframe'),
    sa.ForeignKeyConstraint(['model_version_id'], ['model_version.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_prediction_requester_ip_hash_created_at', 'prediction', ['requester_ip_hash', 'created_at'], unique=False)
    op.create_index('ix_prediction_status_result_due_at', 'prediction', ['status', 'result_due_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_prediction_status_result_due_at', table_name='prediction')
    op.drop_index('ix_prediction_requester_ip_hash_created_at', table_name='prediction')
    op.drop_table('prediction')
    op.drop_table('model_accuracy')
    op.drop_table('price_bar')
    op.drop_table('model_version')
    op.drop_table('market_day')
    op.drop_index('ix_alpaca_call_called_at', table_name='alpaca_call')
    op.drop_table('alpaca_call')

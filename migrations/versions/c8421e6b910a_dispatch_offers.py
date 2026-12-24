"""Durable dispatch offers and unique pending/accepted offer per order."""
from alembic import op
import sqlalchemy as sa

revision = 'c8421e6b910a'
down_revision = '9cc1dbff6391'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('dispatch_offers',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('order_id', sa.Uuid(), nullable=False),
        sa.Column('rider_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id']),
        sa.ForeignKeyConstraint(['rider_id'], ['actors.id']),
        sa.CheckConstraint("status IN ('PENDING','ACCEPTED','EXPIRED')", name='ck_offer_status'))
    op.create_index('ix_dispatch_offers_order_id', 'dispatch_offers', ['order_id'])
    op.create_index('ix_offers_rider_status', 'dispatch_offers', ['rider_id','status','expires_at'])
    op.create_index('uq_offer_pending_order', 'dispatch_offers', ['order_id'], unique=True, postgresql_where=sa.text("status = 'PENDING'"))
    op.create_index('uq_offer_accepted_order', 'dispatch_offers', ['order_id'], unique=True, postgresql_where=sa.text("status = 'ACCEPTED'"))


def downgrade():
    op.drop_table('dispatch_offers')

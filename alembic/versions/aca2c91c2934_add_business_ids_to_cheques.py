"""add business ids to cheques

Revision ID: aca2c91c2934
Revises: fa7766db4aa9
Create Date: 2026-12-21 22:39:37.915725

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'aca2c91c2934'
down_revision: Union[str, Sequence[str], None] = 'fa7766db4aa9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    import uuid

    op.add_column('cheques', sa.Column('drawer_business_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('cheques', sa.Column('payee_business_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index('ix_cheques_drawer_business_id', 'cheques', ['drawer_business_id'])
    op.create_index('ix_cheques_payee_business_id', 'cheques', ['payee_business_id'])
    op.create_foreign_key('fk_cheques_drawer_business', 'cheques', 'businesses', ['drawer_business_id'], ['id'])
    op.create_foreign_key('fk_cheques_payee_business', 'cheques', 'businesses', ['payee_business_id'], ['id'])

    conn = op.get_bind()

    # safety net: any user without a business gets a personal one
    orphans = conn.execute(sa.text(
        "SELECT id, name, phone_number FROM users u WHERE NOT EXISTS ("
        "SELECT 1 FROM business_members bm WHERE bm.user_id = u.id AND bm.status = 'active')"
    )).fetchall()
    for user_id, name, phone in orphans:
        business_id = uuid.uuid4()
        conn.execute(sa.text(
            "INSERT INTO businesses (id, legal_name, invoice_prefix, default_terms_days) "
            "VALUES (:id, :name, 'INV', 30)"),
            {"id": business_id, "name": (name or "").strip() or phone})
        conn.execute(sa.text(
            "INSERT INTO business_members (id, business_id, user_id, role, status) "
            "VALUES (:id, :b, :u, 'owner', 'active')"),
            {"id": uuid.uuid4(), "b": business_id, "u": user_id})

    first_business = (
        "(SELECT bm.business_id FROM business_members bm "
        "JOIN businesses b ON b.id = bm.business_id "
        "WHERE bm.user_id = c.{col} AND bm.status = 'active' "
        "ORDER BY b.created_at ASC LIMIT 1)"
    )
    conn.execute(sa.text(f"UPDATE cheques c SET drawer_business_id = {first_business.format(col='drawer_id')}"))
    conn.execute(sa.text(
        f"UPDATE cheques c SET payee_business_id = {first_business.format(col='payee_id')} "
        "WHERE c.payee_id IS NOT NULL"))

    op.alter_column('cheques', 'drawer_business_id', nullable=False)


def downgrade() -> None:
    op.drop_constraint('fk_cheques_payee_business', 'cheques', type_='foreignkey')
    op.drop_constraint('fk_cheques_drawer_business', 'cheques', type_='foreignkey')
    op.drop_index('ix_cheques_payee_business_id', table_name='cheques')
    op.drop_index('ix_cheques_drawer_business_id', table_name='cheques')
    op.drop_column('cheques', 'payee_business_id')
    op.drop_column('cheques', 'drawer_business_id')
"""timezone aware datetimes

Revision ID: c87b10e5cce5
Revises: aca2c91c2934
Create Date: 2026-12-21 23:05:44.341194

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c87b10e5cce5'
down_revision: Union[str, Sequence[str], None] = 'aca2c91c2934'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


COLUMNS = [
    ("cheques", "created_at"),
    ("state_transitions", "created_at"),
    ("signatures", "signed_at"),
    ("invites", "sent_at"),
    ("invites", "claimed_at"),
    ("reminders", "sent_at"),
]


def upgrade() -> None:
    for table, column in COLUMNS:
        op.alter_column(
            table, column,
            existing_type=sa.DateTime(), type_=sa.DateTime(timezone=True),
            postgresql_using=f"{column} AT TIME ZONE 'UTC'",
        )


def downgrade() -> None:
    for table, column in COLUMNS:
        op.alter_column(
            table, column,
            existing_type=sa.DateTime(timezone=True), type_=sa.DateTime(),
            postgresql_using=f"{column} AT TIME ZONE 'UTC'",
        )

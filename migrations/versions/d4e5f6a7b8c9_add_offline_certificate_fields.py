"""Add offline certificate metadata fields to certificates table

Revision ID: d4e5f6a7b8c9
Revises: c1d2e3f4a5b6
Create Date: 2026-12-28 22:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, None] = 'c1d2e3f4a5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('certificates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('recipient_name', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('recipient_email', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('course_title', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('signatory_name', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('progress', sa.Integer(), nullable=True, server_default=sa.text('100')))
        batch_op.add_column(sa.Column('notes', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('source', sa.String(), nullable=True, server_default=sa.text("'course'")))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('certificates', schema=None) as batch_op:
        batch_op.drop_column('source')
        batch_op.drop_column('notes')
        batch_op.drop_column('progress')
        batch_op.drop_column('signatory_name')
        batch_op.drop_column('course_title')
        batch_op.drop_column('recipient_email')
        batch_op.drop_column('recipient_name')

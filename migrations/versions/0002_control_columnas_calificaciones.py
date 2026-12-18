"""Control de edición de columnas académicas por año escolar.

Revision: 0002
Revises: 0001
"""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "grade_column_locks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("year_id", sa.Integer(), nullable=False),
        sa.Column("column_code", sa.String(3), nullable=False),
        sa.ForeignKeyConstraint(["year_id"], ["school_years.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("year_id", "column_code", name="uq_grade_column_lock_year_code"),
        sa.CheckConstraint(
            "column_code IN ('P1','RP1','P2','RP2','P3','RP3','P4','RP4','CEC','CEX','ESP')",
            name="valid_grade_column_lock_code",
        ),
    )


def downgrade():
    op.drop_table("grade_column_locks")

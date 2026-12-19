"""employee profile extended fields and family members

Revision ID: 20260320_0016
Revises: 20260320_0015
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260320_0016"
down_revision: Union[str, None] = "20260320_0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "employee_profiles",
        sa.Column("gender", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "employee_profiles",
        sa.Column("blood_type", sa.String(length=8), nullable=True),
    )
    op.add_column(
        "employee_profiles",
        sa.Column("height_cm", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "employee_profiles",
        sa.Column("weight_kg", sa.String(length=16), nullable=True),
    )
    op.add_column("employee_profiles", sa.Column("home_address", sa.Text(), nullable=True))
    op.add_column(
        "employee_profiles",
        sa.Column("hobby", sa.String(length=256), nullable=True),
    )
    op.add_column(
        "employee_profiles",
        sa.Column("disease_relation", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "employee_profile_sensitive",
        sa.Column("phone2_encrypted", sa.LargeBinary(), nullable=True),
    )
    op.add_column(
        "employee_profile_sensitive",
        sa.Column("phone3_encrypted", sa.LargeBinary(), nullable=True),
    )
    op.create_table(
        "employee_family_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("relation", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("job_title", sa.String(length=256), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["employee_profiles.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_employee_family_members_profile_id",
        "employee_family_members",
        ["profile_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_employee_family_members_profile_id", table_name="employee_family_members")
    op.drop_table("employee_family_members")
    op.drop_column("employee_profile_sensitive", "phone3_encrypted")
    op.drop_column("employee_profile_sensitive", "phone2_encrypted")
    op.drop_column("employee_profiles", "disease_relation")
    op.drop_column("employee_profiles", "hobby")
    op.drop_column("employee_profiles", "home_address")
    op.drop_column("employee_profiles", "weight_kg")
    op.drop_column("employee_profiles", "height_cm")
    op.drop_column("employee_profiles", "blood_type")
    op.drop_column("employee_profiles", "gender")

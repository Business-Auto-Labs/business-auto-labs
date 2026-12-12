"""Allow one location to cover multiple OSM administrative areas."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision = "20261128_0007"
down_revision = "20261128_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    for table in ("countries", "regions", "cities"):
        columns = {column["name"] for column in inspect(bind).get_columns(table)}
        if "overpass_area_ids" not in columns:
            with op.batch_alter_table(table) as batch:
                batch.add_column(
                    sa.Column(
                        "overpass_area_ids",
                        sa.JSON(),
                        nullable=False,
                        server_default=sa.text("'[]'"),
                    )
                )


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("cities", "regions", "countries"):
        columns = {column["name"] for column in inspect(bind).get_columns(table)}
        if "overpass_area_ids" in columns:
            with op.batch_alter_table(table) as batch:
                batch.drop_column("overpass_area_ids")

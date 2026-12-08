"""The Steam and PSN imports are gone (user, 2026-11-27; docs/adr/0016): their ids on the users and
items, and the lists of games a user took out so imports would skip them. The imported games stay
in the collections, with their hours, achievements and platinum.

Revision ID: 0022_drop_steam_psn_imports
Revises: 0021_deal_since
Create Date: 2026-11-27
"""
import sqlalchemy as sa
from alembic import op

revision = "0022_drop_steam_psn_imports"
down_revision = "0021_deal_since"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table("psn_skips")
    op.drop_table("steam_skips")
    op.drop_column("collection_items", "psn_id")
    op.drop_column("users", "psn_imported_at")
    op.drop_column("users", "psn_online_id")
    op.drop_column("users", "psn_account_id")
    op.drop_column("users", "steam_imported_at")
    op.drop_column("users", "steam_id")


def downgrade():
    # empty again, as 0005, 0009 and 0010 made them
    op.add_column("users", sa.Column("steam_id", sa.String(20)))
    op.add_column("users", sa.Column("steam_imported_at", sa.DateTime))
    op.add_column("users", sa.Column("psn_account_id", sa.String(20)))
    op.add_column("users", sa.Column("psn_online_id", sa.Unicode(16)))
    op.add_column("users", sa.Column("psn_imported_at", sa.DateTime))
    op.add_column("collection_items", sa.Column("psn_id", sa.String(20)))
    op.create_table(
        "steam_skips",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("app_id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.text("utcnow()")),
    )
    op.create_table(
        "psn_skips",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("psn_id", sa.String(20), primary_key=True),
        sa.Column("edition_id", sa.Integer),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.text("utcnow()")),
    )

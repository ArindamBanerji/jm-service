"""Retain the grace deadline of each rotated credential."""
from alembic import op
import sqlalchemy as sa

revision = "057_account_rotation"
down_revision = "056_merge_heads"


def upgrade() -> None:
    op.add_column("tenants", sa.Column("old_key_hash", sa.String(64)))
    op.add_column("tenants", sa.Column("old_key_expires_at", sa.DateTime(timezone=True)))
    op.add_column("api_keys", sa.Column("rotation_expires_at", sa.DateTime(timezone=True)))
    op.add_column("api_keys", sa.Column("rotation_parent_id", sa.UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")))


def downgrade() -> None:
    # Older binaries have no expiry check. Retire grace credentials first.
    op.execute("UPDATE api_keys SET revoked_at=CURRENT_TIMESTAMP WHERE rotation_expires_at IS NOT NULL AND revoked_at IS NULL")
    op.drop_column("api_keys", "rotation_expires_at")
    op.drop_column("api_keys", "rotation_parent_id")
    op.drop_column("tenants", "old_key_expires_at")
    op.drop_column("tenants", "old_key_hash")

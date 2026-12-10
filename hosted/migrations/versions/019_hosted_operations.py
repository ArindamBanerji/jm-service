"""Index erasure bindings and delivery maintenance, and persist admission state."""
from jm_hosted.db.migrate import downgrade_019 as downgrade, upgrade_019 as upgrade

revision = "019_hosted_operations"
down_revision = "018_tenant_admission"
branch_labels = None
depends_on = None
